"""Exercise a wide, tall, sparse fixture through the real MCB stdio tools."""

import argparse
import base64
from hashlib import sha256
from io import BytesIO
import json
from math import prod
import os
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import mkdtemp
from time import perf_counter
from zipfile import ZipFile

from PIL import Image

from job_recovery_probe import Controller, tickets, vanilla, wait_for
from maintainer_probe import EVIDENCE, INSTALL, ROOT, VERSION, available_ports


BOUNDS = (-1600, 80, -288, 1599, 1679, 287)
DETAIL = (-9, 1648, -24, 23, 1679, 7)
PYLONS = (
    (-1600, -288, 480, 'red_concrete'),
    (-816, 176, 880, 'gold_block'),
    (0, -16, 1679, 'quartz_block'),
    (816, -160, 1260, 'lapis_block'),
    (1584, 272, 1440, 'emerald_block'),
)
ORIGINAL_TICKETS = {(-100, -18), (0, 0)}
CUTOFF = 73
UPDATED = 'minecraft:black_concrete'


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def setup(directory, eula, client):
    server = directory / 'server'
    server.mkdir()
    (server / 'jvm-temp').mkdir()
    (server / 'eula.txt').write_bytes(eula.read_bytes())
    game = directory / 'game'
    client_copy = game / 'versions' / VERSION / f'{VERSION}.jar'
    client_copy.parent.mkdir(parents=True)
    copyfile(client, client_copy)
    os.environ.update(MC_SERVER_DIR=str(server), MC_DIR=str(game), MC_VERSION=VERSION)
    jvm_options = os.environ.get('JDK_JAVA_OPTIONS', '')
    os.environ['JDK_JAVA_OPTIONS'] = f'{jvm_options} -Djava.io.tmpdir=jvm-temp -Djna.tmpdir=jvm-temp'
    sys.path.insert(0, str(ROOT / 'mcp_minecraft'))
    import mc

    game_port, rcon_port = available_ports()
    props = mc.ensure_server_dir()
    props.update({'server-port': str(game_port), 'rcon.port': str(rcon_port), 'level-name': 'world',
                  'level-seed': '2031', 'level-type': 'minecraft:flat', 'gamemode': 'creative',
                  'view-distance': '3', 'simulation-distance': '3', 'enable-query': 'false',
                  'enable-management-server': 'false', 'initial-enabled-packs': 'vanilla,file/lab-height',
                  'generator-settings': json.dumps({'biome': 'minecraft:plains',
                                                    'layers': [{'block': 'minecraft:bedrock', 'height': 1}],
                                                    'structure_overrides': []})})
    mc.write_props(props)
    with ZipFile(client_copy) as archive:
        version = json.loads(archive.read('version.json'))['pack_version']
        overworld = json.loads(archive.read('data/minecraft/dimension_type/overworld.json'))
    pack = server / 'world/datapacks/lab-height'
    fmt = [version['data_major'], version['data_minor']]
    write_json(pack / 'pack.mcmeta', {'pack': {'description': 'Sparse probe height', 'min_format': fmt,
                                             'max_format': fmt}})
    overworld.update(min_y=-64, height=2096, logical_height=2096)
    write_json(pack / 'data/minecraft/dimension_type/overworld.json', overworld)
    return mc


def plans():
    def box(first, last, block):
        return {'from': first, 'to': last, 'block': 'minecraft:' + block}

    build, edits = [], []
    for x, z, top, material in PYLONS:
        build.extend([
            box([x, 80, z], [x + 15, 87, z + 15], material),
            box([x + 4, 88, z + 4], [x + 11, top - 8, z + 11], 'deepslate_tiles'),
            box([x, top - 7, z], [x + 15, top, z + 15], material),
        ])
        edits.extend({'from': [x + 2 + i % 12, top, z + 4 + i // 12], 'block': UPDATED}
                     for i in range(48))
    build.extend([
        box([4, 1654, -15], [11, 1661, -15], 'red_concrete'),
        box([4, 1654, -13], [11, 1661, -13], 'light_blue_stained_glass'),
        box([1, 1653, -14], [3, 1653, -12], 'oak_stairs[facing=east,half=bottom,shape=straight]'),
        box([12, 1653, -14], [14, 1653, -12], 'quartz_slab[type=top]'),
    ])
    return build, edits


def call(agent, name, **arguments):
    response = agent.request('tools/call', {'name': name, 'arguments': arguments})
    return response['result']


def coordinates(bounds):
    return dict(zip(('x1', 'y1', 'z1', 'x2', 'y2', 'z2'), bounds))


def capture(agent, directory, label, bounds, *, view, style='textured', max_px=2048, **kwargs):
    started = perf_counter()
    result = call(agent, 'render', **coordinates(bounds), view=view, style=style, max_px=max_px, **kwargs)
    seconds = perf_counter() - started
    assert not result['isError'], result
    image, saved, meta = result['content']
    assert image['type'] == 'image' and image['mimeType'] == 'image/png', image.keys()
    raw = base64.b64decode(image['data'], validate=True)
    info = json.loads(meta['text'])
    assert info['bounds'] == list(bounds) and len(info['world_revision']) == 64, info
    path = Path(saved['text'].removeprefix('saved: '))
    assert path.parent.resolve() == (directory / 'server/renders').resolve()
    assert path.read_bytes() == raw
    with Image.open(BytesIO(raw)) as im:
        assert im.format == 'PNG' and list(im.size) == info['pixels'] and max(im.size) <= max_px, info
        assert min(im.size) > 16 and any(lo < hi for lo, hi in im.convert('RGB').getextrema()), info
    (directory / f'{label}.png').write_bytes(raw)
    return {'seconds': round(seconds, 6), 'bytes': len(raw), 'sha256': sha256(raw).hexdigest(), 'info': info}


def check_geometry(mc, edits, confirmed):
    reader = mc.WorldReader()
    for x, z, top, material in PYLONS:
        assert reader.block(x, 80, z) == f'minecraft:{material}', (x, z)
        assert reader.block(x + 5, top - 10, z + 5) == 'minecraft:deepslate_tiles', (x, z)
        assert reader.block(x + 15, top, z + 15) == f'minecraft:{material}', (x, z, top)
    assert reader.block(5, 1657, -13) == 'minecraft:light_blue_stained_glass'
    assert reader.block(2, 1653, -13).startswith('minecraft:oak_stairs[')
    assert 'type=top' in reader.block(13, 1653, -13)
    for i, operation in enumerate(edits):
        expected = UPDATED if i < confirmed else 'minecraft:' + PYLONS[i // 48][3]
        at = operation['from']
        actual = reader.block(*at)
        assert actual == expected, (i, at, actual, expected)


def hard_stop(server):
    server.kill()
    assert server.wait(timeout=30) != 0


def run(directory, java, jar, client, eula):
    mc = setup(directory, eula, client)
    build, edits = plans()
    renders, seconds = {}, {}
    started = perf_counter()
    with vanilla(mc, java, jar, directory, 'vanilla-before', allow_forced_exit=True) as server:
        for cx, cz in sorted(ORIGINAL_TICKETS):
            assert mc.cmd(f'forceload add {cx * 16} {cz * 16}').startswith('Marked')
        assert 'file/lab-height' in mc.cmd('datapack list enabled')
        with Controller(directory, 'observe') as agent:
            tools = agent.request('tools/list', {})['result']['tools']
            assert {'render', 'get_blocks', 'job_start', 'job_resume'} <= {item['name'] for item in tools}
            phase = perf_counter()
            seed = agent.call('job_start', operations=build)['job_id']
            seeded = agent.state(seed, 'completed')
            seconds['seed_job'] = round(perf_counter() - phase, 6)
            assert tickets(mc) == ORIGINAL_TICKETS
            check_geometry(mc, edits, 0)
            renders['full-iso'] = capture(agent, directory, 'full-iso', BOUNDS, view='iso')
            renders['full-top'] = capture(agent, directory, 'full-top', BOUNDS, view='top')
            renders['full-east'] = capture(agent, directory, 'full-east', BOUNDS, view='east')
            renders['detail-iso'] = capture(agent, directory, 'detail-iso', DETAIL, view='iso')
            renders['detail-perspective'] = capture(
                agent, directory, 'detail-perspective', DETAIL, view='perspective', max_px=1024,
                camera={'position': [12, 1667, 20], 'target': [8, 1658, -13], 'max_distance': 96})
            assert all(renders[key]['info']['style'] == 'textured'
                       for key in ('full-iso', 'full-east', 'detail-iso')), renders
            blocked = call(agent, 'render', **coordinates(BOUNDS), view='south')
            assert blocked['isError'] and 'elevation canvas too large' in blocked['content'][0]['text'], blocked
            oversized_read = call(agent, 'get_blocks', **coordinates(BOUNDS))
            assert oversized_read['isError'] and 'max 8M blocks' in oversized_read['content'][0]['text'], oversized_read
        print('Full and local MCP renders verified. Starting the interrupted cross-region edit.', flush=True)
        with Controller(directory, 'interrupted-edit', cutoff=CUTOFF) as agent:
            phase = perf_counter()
            job_id = agent.call('job_start', operations=edits)['job_id']
            wait_for(lambda: len(agent.trace_rows()) == CUTOFF, 60, 'edit responses before hard stop')
            before = agent.call('job_status', job_id=job_id)
            assert before['state'] == 'running' and before['checkpoint'] == 64 and before['pending_until'] == 128, before
            held = tickets(mc)
            pending = {(item['from'][0] >> 4, item['from'][2] >> 4) for item in edits[64:128]}
            assert held == ORIGINAL_TICKETS | pending, (held, pending)
            hard_stop(server)
            agent.crash()
            seconds['submit_through_hard_stop'] = round(perf_counter() - phase, 6)
    check_geometry(mc, edits, 64)

    with vanilla(mc, java, jar, directory, 'vanilla-resume'):
        restored = tickets(mc)
        x, _, z = edits[64]['from']
        carried_ticket = (x >> 4, z >> 4)
        assert restored == ORIGINAL_TICKETS | {carried_ticket}, (restored, held, carried_ticket)
        with Controller(directory, 'resumed-edit') as agent:
            interrupted = agent.call('job_status', job_id=job_id)
            assert interrupted['state'] == 'interrupted' and interrupted['checkpoint'] == 64, interrupted
            assert interrupted['ticket_cleanup_pending'] and interrupted['pending_until'] == 128, interrupted
            phase = perf_counter()
            agent.call('job_resume', job_id=job_id)
            final = agent.state(job_id, 'completed')
            seconds['resume_job'] = round(perf_counter() - phase, 6)
            assert final['checkpoint'] == final['total_commands'] == len(edits), final
            assert final['pending_until'] is None and not final['ticket_cleanup_pending'], final
            with (directory / 'interrupted-edit.jsonl').open(encoding='utf-8') as previous:
                unconfirmed = [json.loads(line)['line'] for line in previous][64:]
            resumed = agent.trace_rows()
            assert len(resumed) == len(edits) - 64
            assert [row['line'] for row in resumed[:len(unconfirmed)]] == unconfirmed
            assert tickets(mc) == ORIGINAL_TICKETS
            check_geometry(mc, edits, len(edits))
            renders['detail-after'] = capture(agent, directory, 'detail-after', DETAIL, view='iso')
            assert renders['detail-after']['info']['world_revision'] != renders['detail-iso']['info']['world_revision']
            assert renders['detail-after']['sha256'] != renders['detail-iso']['sha256']

    with vanilla(mc, java, jar, directory, 'vanilla-final'):
        after_restart = tickets(mc)
        assert after_restart == ORIGINAL_TICKETS
        check_geometry(mc, edits, len(edits))
    reader = mc.WorldReader()
    counts = reader.summary(*BOUNDS)
    assert counts['non_air_bounds'] == list(BOUNDS) and counts['counts'][UPDATED] == len(edits), counts
    solid = sum(count for state, count in counts['counts'].items() if state != 'minecraft:air')
    assert solid == sum(prod(b - a + 1 for a, b in zip(item['from'], item['to'])) for item in build), counts
    seconds['total'] = round(perf_counter() - started, 6)
    return {'version': VERSION, 'bounds': BOUNDS, 'dimensions': [3200, 1600, 576], 'block_counts': counts,
            'seed_commands': seeded['checkpoint'], 'renders': renders, 'seconds': seconds,
            'full_south_error': blocked['content'][0]['text'],
            'full_get_blocks_error': oversized_read['content'][0]['text'],
            'edits': {'acknowledged_before_stop': CUTOFF, 'status_after_restart': interrupted,
                      'confirmed_cells_after_stop': 64, 'replayed_commands': len(unconfirmed),
                      'commands_on_resume': len(resumed), 'verified_edit_cells': len(edits), 'final': final,
                      'original_tickets': sorted(ORIGINAL_TICKETS), 'live_tickets_before_crash': sorted(held),
                      'tickets_after_crash': sorted(restored), 'unflushed_tickets_lost': sorted(held - restored),
                      'final_restart_tickets': sorted(after_restart)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--java', type=Path, default=next(iter(INSTALL.glob('java25/*/bin/java.exe')), None))
    parser.add_argument('--jar', type=Path, default=INSTALL / f'server-{VERSION}.jar')
    parser.add_argument('--client', type=Path, default=INSTALL / 'minecraft/versions' / VERSION / f'{VERSION}.jar')
    parser.add_argument('--eula', type=Path, default=INSTALL / 'toolchain-audit/instance/server/eula.txt')
    parser.add_argument('--evidence', type=Path, default=EVIDENCE)
    args = parser.parse_args()
    if args.java is None or b'eula=true' not in args.eula.read_bytes().splitlines():
        parser.error('Supply Java and an accepted local EULA')
    args.evidence.mkdir(parents=True, exist_ok=True)
    directory = Path(mkdtemp(prefix='large-sparse-', dir=args.evidence.resolve()))
    print(f'Evidence in {directory}', flush=True)
    report = run(directory, *(path.resolve() for path in (args.java, args.jar, args.client, args.eula)))
    write_json(directory / 'report.json', report)
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
