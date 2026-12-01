"""Build and verify the 384×384×480 vertical slice through the megabuild stdio endpoint."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import io
import json
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import lab
from lab.mega_runtime import AUDIT, is_audit_path, new_run, peak_mib
from megabuild import grammar as g
from megabuild.anvil import AIR, AnvilWorld, Palette
from megabuild.geometry import VoxelPatch
from megabuild.mcp_server import _json, _terrain
from megabuild.prefab import Assembler, Prefab
from megabuild.world_store import LayerStore

SITE = (512, 0, 512, 895, 479, 895)
X0 = Z0 = 704
ASSETS = ('gate', 'spire', 'rotunda', 'arcade', 'house')
TOOLS = {'mega_world_init', 'mega_prefab_save', 'mega_prefab_inspect', 'mega_prefab_list',
         'mega_layer_commit', 'mega_audit', 'mega_render', 'mega_world_finalize', 'mega_probe', 'mega_scene', 'mega_export_mesh'}
LIGHT = {'azimuth': 223, 'elevation': 42, 'fog_distance': 2400}
STAIR_ROUTE = ((0, 20, 185), (0, 54, 150), (0, 54, 144), (0, 90, 108), (0, 90, 102), (0, 124, 67))


def xyz(x, y, z):
    return x + X0, y, z + Z0


def bbox(x0, y0, z0, x1, y1, z1):
    return (*xyz(x0, y0, z0), *xyz(x1, y1, z1))


class StdioClient:
    def __init__(self, process):
        self.process = process
        self.next_id = 1
        self.sent = []

    def _send(self, message):
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', **message}).encode() + b'\n')
        self.process.stdin.flush()

    def request(self, method, params=None):
        ident = self.next_id
        self.next_id += 1
        self._send({'method': method, 'id': ident, 'params': params or {}})
        raw = self.process.stdout.readline()
        if not raw:
            raise RuntimeError('Megabuild stdio closed during ' + method)
        answer = json.loads(raw)
        if answer.get('id') != ident or 'error' in answer:
            raise RuntimeError(f'MCP {method} failed: {answer.get("error")}')
        return answer['result']

    def connect(self, expected='megabuild'):
        response = self.request('initialize', {
            'protocolVersion': '2025-11-25', 'capabilities': {},
            'clientInfo': {'name': 'megabuild-slice-probe', 'version': '1'}})
        if response['serverInfo']['name'] != expected or response['protocolVersion'] != '2025-11-25':
            raise RuntimeError('Unexpected MCP negotiation ' + expected)
        self._send({'method': 'notifications/initialized'})
        return {item['name'] for item in self.request('tools/list')['tools']}

    def tool(self, name, /, **args):
        response = self.request('tools/call', {'name': name, 'arguments': args})
        if response.get('isError'):
            raise RuntimeError(f'{name} failed: {response["content"][0]["text"]}')
        self.sent.append(name)
        report = json.loads(response['content'][0]['text'])
        images = [item for item in response['content'] if item['type'] == 'image']
        if name in ('mega_render', 'mega_prefab_inspect'):
            if len(images) != 1 or images[0]['mimeType'] != 'image/png':
                raise RuntimeError(f'{name} did not return a PNG')
            raw = base64.b64decode(images[0]['data'], validate=True)
            with Image.open(io.BytesIO(raw)) as png:
                if png.format != 'PNG':
                    raise RuntimeError('MCP returned non-PNG image content')
                png.verify()
            if raw != Path(report['image']).read_bytes():
                raise RuntimeError(f'{name} saved PNG differs from its MCP payload')
        return report


@contextmanager
def client(log, endpoint='mega-mcp'):
    with log.open('wb') as stderr, subprocess.Popen(
            [sys.executable, str(lab.ROOT / 'lab' / 'lab.py'), endpoint], cwd=lab.ROOT,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr) as process:
        try:
            yield StdioClient(process)
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if process.returncode:
            raise RuntimeError(f'{endpoint} terminated with code {process.returncode}. See {log}')


def _merge(destination, patch, at, *, turns=0, mirror=None, strategy='carve_air'):
    a = Assembler(palette=destination.palette)
    a.patch = destination
    return a.place(Prefab(patch), at, turns=turns, mirror=mirror, strategy=strategy, grounded=False)


def house():
    p = VoxelPatch()
    p.paint((-8, 0, -7, 8, 1, 7), 'quartz_bricks')
    p.paint((-8, 2, -7, 8, 13, 7), 'smooth_quartz',
            lambda x, y, z: (abs(x) >= 7) | (abs(z) >= 6) | (y == 7))
    for level in (2, 8, 13):
        p.paint((-9, level, -8, 9, level, 8), 'calcite',
                lambda x, y, z: (abs(x) >= 7) | (abs(z) >= 6))
    p.paint((-2, 1, 5, 2, 6, 8), AIR,
            lambda x, y, _: (abs(x) <= 1) | (y <= 4))
    for turn in range(4):
        for u in (-4, 4):
            x, z = ((u, 3), (-3, u), (-u, -3), (3, -u))[turn]
            window = g.recessed_window(5, 7, 4)
            _merge(p, window, (x, 4, z), turns=turn)
    roof = g.pitched_roof(17, 15)
    _merge(p, roof, (-8, 14, -7))
    return p


def asset_stage():
    driver = new_run('slice-driver')
    with client(driver / 'mega-mcp.log') as mcp:
        discovered = mcp.connect()
        if discovered != TOOLS:
            raise RuntimeError('Megabuild stdio advertised an unexpected tool surface')
        made = mcp.tool('mega_world_init', name='wish-slice', bounds=SITE)
        world_id, run = made['world_id'], Path(made['run'])
        print(f'World ID {world_id} in {run}', flush=True)
        definitions = {
            'gate': ('arch_vault', dict(span=113, rise=70, spring=88, depth=31, rings=4, ring_width=3)),
            'spire': ('spire_tower', dict(width=49, height=287, stages=4)),
            'rotunda': ('rotunda_dome', dict(radius=19, height=63, columns=14, dome_rise=17)),
            'arcade': ('arcade_colonnade', dict(bays=5, span=14, story_height=18, depth=8, stories=2, radius=56)),
        }
        for name, (primitive, params) in definitions.items():
            mcp.tool('mega_prefab_save', world_id=world_id, name=name,
                     recipe={'primitive': primitive, 'params': params})
        Prefab(house()).save(run / 'prefabs', 'house')
        result = {}
        for name in ASSETS:
            look = mcp.tool('mega_prefab_inspect', world_id=world_id, name=name, size=305)
            result[name] = {'image': look['image'], 'audit_passed': look['audit']['passed'],
                            'errors': len(look['audit']['errors'])}
            print(json.dumps({name: result[name]}, ensure_ascii=False), flush=True)
            _json(run / 'assets-report.json', result)
        if not all(r['audit_passed'] for r in result.values()):
            raise RuntimeError('One or more prefabs need geometry repair before review')
        _json(run / 'assets-wire.json', {'protocol': '2025-11-25', 'requests': mcp.sent})
        print(json.dumps({'world_id': world_id, 'run': str(run), 'assets': result}, ensure_ascii=False), flush=True)


def _land():
    path = [xyz(x, y - 1, z) for x, y, z in STAIR_ROUTE] + [xyz(0, 124, 66)]
    falls = [xyz(128, 119, 56), xyz(140, 103, 56), xyz(152, 62, 56), xyz(174, 23, 56)]
    terraces = []
    for x, z, y, rx, rz in (
            (0, -49, 191, 126, 38), (0, 61, 124, 63, 25), (-112, 39, 141, 31, 30),
            (111, 28, 151, 34, 28), (-65, 99, 99, 38, 26), (59, 103, 96, 34, 25),
            (-41, 141, 56, 28, 22), (43, 137, 58, 30, 21), (0, 171, 19, 31, 18),
            (-51, -91, 167, 26, 23), (57, -93, 167, 28, 22),
            (-127, -55, 169, 30, 26), (126, -65, 165, 30, 27),
            (-148, 14, 72, 23, 22), (140, -29, 74, 25, 24),
            (-52, 48, 138, 25, 25), (51, 49, 143, 27, 26),
            (-28, 116, 83, 17, 20), (27, 117, 84, 18, 20)):
        terraces.append(dict(x=x + X0, z=z + Z0, y=y, radius_x=rx, radius_z=rz, shoulder=.21))
    return {'bounds': bbox(-192, 0, -192, 191, 205, 191), 'seed': 17489, 'relief': 199, 'talus': .18,
            'terraces': terraces, 'channels': [
                {'path': path, 'half_width': 11, 'depth': 22, 'wall_slope': .18},
                {'path': falls, 'half_width': 4, 'depth': 21, 'wall_slope': .28},
            ]}


def _elevated(assembler, asset, x, z, y=None, **options):
    # Extend from the highest foot on the terrain, thus keeping windows above rock.
    if y is None:
        turn, mirror = options.get('turns', 0), options.get('mirror')
        turned = asset.transformed(turn, mirror) if turn or mirror is not None else asset
        ax, _, az = turned.anchor
        contact = [assembler.terrain.ground_at(x + X0 + xx - ax, z + Z0 + zz - az)
                   for xx, zz in turned.patch.inferred_supports()]
        if not contact or any(value is None for value in contact):
            raise ValueError(f'Missing terrain under asset at {(x, z)}')
        y = max(contact) + 1
    assembler.place(asset, xyz(x, y, z), strategy='carve_air', **options)
    return y


def _historic_frame(patch):
    """The loaded tympanum and crown gallery between the two main towers."""
    k, radius, spring, rise = 192, 56, 88, 70
    # Spandrels touch the actual arch outer courses and keep the opening clear.
    def spandrel(x, y, _):
        r = np.abs(x - X0) / (radius + 10)
        contour = k + spring + (rise + 10) * np.sqrt(np.maximum(0, 1 - r * r))
        return (y > contour) & (y <= k + spring + rise + 20)
    patch.paint(bbox(-96, k + spring + 1, -53, 96, k + spring + rise + 20, -41),
                'quartz_bricks', spandrel)
    for x in range(-85, 86, 5):
        u = abs(x) / (radius + 10)
        top = int(k + spring + (rise + 10) * (max(0, 1 - u * u) ** .5))
        if top < 361:
            patch.paint(bbox(x, top + 1, -42, x + 1, 365, -39), 'calcite')
            if top + 6 < 363:
                patch.paint(bbox(x + 2, top + 5, -43, x + 3, 361, -40), AIR)
    patch.paint(bbox(-96, 369, -56, 96, 374, -37), 'smooth_quartz')
    _merge(patch, g.arcade_colonnade(10, 17, 18, 7), xyz(-85, 374, -43))
    patch.paint(bbox(-86, 392, -50, 86, 394, -39), 'calcite')
    for x in range(-84, 85, 12):
        patch.paint(bbox(x - 1, 394, -47, x + 1, 400 + (4 if x % 24 == 0 else 0), -45), 'quartz_pillar')


def _stage(run, layout):
    start = time.perf_counter()
    land_spec = _land()
    terrain = _terrain(land_spec)
    palette = Palette()
    solids = Assembler(terrain, palette)
    assets = {name: Prefab.load(run / 'prefabs', name) for name in ASSETS}
    stage = LayerStore(AnvilWorld(run / 'server' / 'world'), run / 'layers.sqlite3')
    for x in (-96, 96):
        _elevated(solids, assets['spire'], x, -48, 193)
    _elevated(solids, assets['gate'], 0, -48, 192)
    _historic_frame(solids.patch)
    for x, z, size, height in (
            (-128, -55, 31, 177), (126, -65, 33, 192), (0, -116, 39, 189),
            (-47, -112, 29, 176), (56, -108, 31, 169), (-52, 48, 35, 141), (51, 49, 37, 146),
            (-147, 14, 27, 101), (140, -29, 31, 115), (-28, 116, 21, 74), (27, 117, 23, 80)):
        _elevated(solids, Prefab(g.spire_tower(size, height), (0, 0, 0)), x, z)
    for x, z in ((-107, 35), (108, 29)):
        _elevated(solids, assets['rotunda'], x, z)
    for x, z in ((-72, 85), (78, 85), (-48, 119), (55, 115)):
        _elevated(solids, Prefab(g.rotunda_dome(11, 35, columns=10)), x, z)
    _elevated(solids, Prefab(g.arch_vault(51, 29, 32, 21, rings=3, ring_width=2, gothic=True)), 0, 63, 125)
    _elevated(solids, assets['arcade'], 38, 39, 110, grounded=True)
    _elevated(solids, assets['arcade'], -38, 39, 110, mirror='x', grounded=True)
    for x, z, y in ((-98, 89, 106), (32, 88, 106), (-82, 126, 69), (18, 126, 69),
                    (-74, 149, 44), (18, 149, 44)):
        _elevated(solids, Prefab(g.arcade_colonnade(4, 13, 18, 6, stories=1)), x, z, y)
    # Open the two joints where a straight bay meets a curved gallery.
    for point in ((-65, 119, 93), (64, 119, 84)):
        solids.patch.put(*xyz(*point), AIR)

    for x, z, turn in (
            (-28, 139, 0), (-48, 142, 1), (34, 145, 0), (56, 145, 0), (77, 127, 1),
            (-63, 114, 0), (-82, 108, 3), (62, 110, 0), (-109, 105, 2), (110, 98, 1),
            (-93, 80, 2), (88, 80, 0), (-66, -95, 1), (75, -103, 2), (-104, -107, 3), (107, -95, 3),
            (-28, -126, 0), (29, -122, 2), (-28, 97, 0), (25, 94, 0), (-37, 1, 0), (41, -2, 2)):
        _elevated(solids, assets['house'], x, z, turns=turn)

    # The grade follows the terrain channel up to the entrance.
    stairs = VoxelPatch(palette)
    steps, treads = [], []
    for a, b in zip(STAIR_ROUTE, STAIR_ROUTE[1:]):
        flight = g.grounded_stairway(xyz(*a), xyz(*b), 17, terrain=terrain, palette=palette)
        feature = flight.features[0]
        start = 1 if steps else 0
        steps.extend(feature['cells'][start:])
        treads.extend(feature['treads'][start:])
        flight.features.clear()
        _merge(stairs, flight, (0, 0, 0))
    for point in steps:
        x, y, z = point
        solids.patch.paint((x - 7, y + 1, z, x + 7, y + 5, z), AIR)
    solids.patch.paint(bbox(-10, 124, 49, 10, 124, 66), 'quartz_bricks')
    solids.patch.paint(bbox(-16, 19, 186, 16, 19, 191), 'quartz_bricks')
    stairs.features.append({'kind': 'stairs', 'cells': steps, 'treads': treads,
                            'landings': [xyz(0, 19, 186), xyz(0, 124, 66)]})
    _merge(solids.patch, stairs, (0, 0, 0))
    # Plant only on known feet and keep the ramp and both framed portals open.
    dressing = Assembler(terrain, palette)
    for seed, x, z in ((17, -75, 139), (21, 83, 130), (33, -116, 98), (35, 122, 82),
                       (39, -123, -20), (66, 117, -9), (79, -75, 11), (83, 71, 18), (96, -48, -111)):
        rng = np.random.default_rng(seed)
        planted = []
        for i, (dx, dz) in enumerate(rng.integers(-8, 9, size=(10, 2))):
            tx, tz = x + int(dx), z + int(dz)
            if any((a - tx) ** 2 + (b - tz) ** 2 < 16 for a, b in planted):
                continue
            px, _, pz = xyz(tx, 0, tz)
            base = terrain.ground_at(px, pz)
            if base is None or any(solids.patch.state(px, yy, pz) not in (None, AIR)
                                   for yy in range(base + 1, base + 14)):
                continue
            tree = Prefab(g.foliage_cluster(seed + i, 1, radius=0, height=10 + i % 3))
            _elevated(dressing, tree, tx, tz, base + 1, base_materials=('moss_block', 'andesite'))
            planted.append((tx, tz))
    cascade = []
    previous = terrain.bounds[4] + 1
    for x in range(118, 176):
        px, _, pz = xyz(x, 0, 56)
        bed = terrain.ground_at(px, pz)
        if bed is not None and bed + 1 < previous:
            previous = bed + 1
            cascade.append((px, previous, pz))
    falls = g.waterfall(cascade, 9)
    _merge(dressing.patch, falls, (0, 0, 0))
    stage.replace_layer('00_terrain', terrain.sections(palette), palette)
    stage.replace_layer('10_foundations', solids.foundations, palette)
    stage.replace_layer('20_landmarks', solids.patch, palette)
    stage.replace_layer('40_planters', dressing.foundations, palette)
    stage.replace_layer('50_foliage_and_water', dressing.patch, palette)
    site = json.loads((run / 'site.json').read_text(encoding='utf8'))
    site.update(terrain=land_spec, features={'20_landmarks': solids.patch.features})
    _json(run / 'site.json', site)
    layout.update(staged_seconds=round(time.perf_counter() - start, 3), driver_peak_mib=round(peak_mib(), 2))


def slice_stage(world_id, *, accept=False, stage_only=False, render_only=False, finish_only=False):
    run = (AUDIT / world_id).resolve()
    if not is_audit_path(run, direct=True) or not (run / 'assets-report.json').is_file():
        raise ValueError('Use an isolated world ID from the assets stage')
    driver = new_run('slice-driver')
    layout_path = run / 'slice-report.json'
    layout = json.loads(layout_path.read_text(encoding='utf8')) if layout_path.is_file() else {}
    with client(driver / 'mega-mcp.log') as mcp:
        if mcp.connect() != TOOLS:
            raise RuntimeError('Megabuild tool discovery changed')
        if not (render_only or finish_only):
            if accept:
                for name in ASSETS:
                    result = mcp.tool('mega_prefab_inspect', world_id=world_id, name=name, accept=True)
                    if not result['verified']:
                        raise RuntimeError(f'Asset {name} was not verified')
            library = mcp.tool('mega_prefab_list', world_id=world_id)
            assert {asset['name'] for asset in library if asset['verified']} == set(ASSETS)
            print(f'Staging terrain and assets in {run}', flush=True)
            _stage(run, layout)
            commit = mcp.tool('mega_layer_commit', world_id=world_id)
            layout.update(commit=commit, assets=library)
            layout.pop('renders', None)
            layout.pop('renders_revision', None)
            print(json.dumps({'commit': commit}, ensure_ascii=False), flush=True)
            report = mcp.tool('mega_audit', world_id=world_id, facade_span=26)
            layout['audit'] = {key: report[key] for key in ('passed', 'stats', 'report', 'seconds', 'peak_mib')}
            _json(layout_path, layout)
            print(json.dumps({'audit': layout['audit']}, ensure_ascii=False), flush=True)
            if not report['passed']:
                raise RuntimeError('The vertical slice failed geometry. See audit.json.')
        if stage_only:
            layout.setdefault('mcp', {})['stage_requests'] = mcp.sent
            _json(layout_path, layout)
            return
        if not layout.get('audit', {}).get('passed'):
            raise RuntimeError('Saved slice must pass mega_audit before rendering or export')
        if not finish_only:
            jobs = [
                ('hero', dict(camera={'eye': xyz(294, 270, 681), 'target': xyz(0, 216, 17), 'fov': 66})),
                ('south', dict(view='south')), ('east', dict(view='east')), ('north', dict(view='north')),
                ('arch-detail', dict(bounds=bbox(-112, 184, -90, 111, 418, 14),
                                     camera={'eye': xyz(89, 286, 153), 'target': xyz(0, 305, -42), 'fov': 65})),
                ('stair-detail', dict(bounds=bbox(-72, 14, 43, 69, 186, 191),
                                      camera={'eye': xyz(38, 88, 286), 'target': xyz(0, 58, 118), 'fov': 78})),
                ('hero-final', dict(camera={'eye': xyz(294, 270, 681), 'target': xyz(0, 216, 17), 'fov': 66},
                                    quality='final', use_chunky=True, spp=24)),
            ]
            layout['renders'] = {}
            for name, options in jobs:
                result = mcp.tool('mega_render', world_id=world_id, name=name, sun=LIGHT,
                                  width=1200 if options.get('view') else 1440, height=900, **options)
                layout['renders'][name] = result
                _json(layout_path, layout)
                print(json.dumps({name: {k: result[k] for k in ('seconds', 'peak_mib', 'engine', 'image')}},
                                 ensure_ascii=False), flush=True)
            layout.setdefault('mcp', {})['render_requests'] = mcp.sent
            layout['renders_revision'] = layout['commit']['world_revision']
            _json(layout_path, layout)
            return
        required = {'hero', 'south', 'east', 'north', 'arch-detail', 'stair-detail', 'hero-final'}
        if (layout.get('renders', {}).keys() != required
                or layout.get('renders_revision') != layout['commit']['world_revision']):
            raise RuntimeError('Complete all seven renders and inspect them before export')
        checks = [
            {'xyz': xyz(x, y, z), 'state': state} for x, y, z, state in (
                (-96, 479, -48, 'polished_diorite'), (96, 479, -48, 'polished_diorite'),
                (0, 249, -48, AIR), (0, 200, -54, AIR), (0, 151, 63, AIR),
                (0, 124, 67, 'smooth_quartz_stairs[facing=north,half=bottom,shape=straight,waterlogged=false]'),
                (0, 124, 66, 'quartz_bricks'), (0, 19, 186, 'quartz_bricks'),
            )]
        result = mcp.tool('mega_world_finalize', world_id=world_id, export_name='White-Mountain-Slice',
                          spawn=xyz(0, 20, 188), checks=checks)
        layout['finalize'] = result
        layout.setdefault('mcp', {}).update(protocol='2025-11-25', megabuild_tools=sorted(TOOLS),
                                          finalize_requests=mcp.sent)
        _json(layout_path, layout)
        print(json.dumps({'finalize': result}, ensure_ascii=False), flush=True)
    with client(driver / 'legacy-mcp.log', 'mcp') as legacy:
        old = legacy.connect('minecraft')
        if not {'server_status', 'fill', 'render', 'world_export'} <= old or TOOLS & old:
            raise RuntimeError('Legacy MCP surface regressed')
        legacy.tool('server_status')
    layout['mcp']['legacy_tools'] = len(old)
    _json(layout_path, layout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step', choices=('assets', 'stage', 'render', 'finish'))
    parser.add_argument('--world-id')
    parser.add_argument('--accept-assets', action='store_true')
    args = parser.parse_args()
    if args.step == 'assets':
        asset_stage()
    else:
        if not args.world_id:
            parser.error('--world-id is required after the assets step')
        slice_stage(args.world_id, accept=args.accept_assets, stage_only=args.step == 'stage',
                    render_only=args.step == 'render', finish_only=args.step == 'finish')


if __name__ == '__main__':
    main()
