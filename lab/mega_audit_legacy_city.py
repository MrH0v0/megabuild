"""Audit the preserved November white-stone city using its original construction dimensions."""
from hashlib import file_digest
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.mega_runtime import AUDIT, new_run, peak_mib
from megabuild.audit import _Source, _clearance, audit
from megabuild.mcp_server import _json, _terrain
from megabuild.anvil import worldfiles

LEGACY_CITY = 'white-stone-city-20261129-021808-87c2bee6'


def stair_clearance(feature, terrain=None):
    cells = feature['cells']
    cut = []
    half_tread = 13 if terrain is not None else 8
    feature['treads'] = [((x - half_tread, y, z), (x + half_tread, y, z)) for x, y, z in cells]
    if terrain is not None:
        # The original 29-wide masonry stair used a 35-wide open cut.
        # Keep the designed one-block rail at x +/-14.
        for x, y, z in cells:
            for xx in range(x - 17, x + 18):
                ground = terrain.ground_at(xx, z)
                bottom = y + (2 if abs(xx - x) == 14 else 1)
                top = max(y + 4, ground if ground is not None else y)
                cut.append(((xx, bottom, z), (xx, top, z)))
        feature['clearance_spans'] = cut


def arch_clearance(feature, prefab_bounds):
    spans = feature['clearance_spans']
    front = min(a[2] for a, _ in spans)
    back = max(a[2] for a, _ in spans)
    center = front + (back - front + 1) // 2
    # Legacy manifests recorded only the barrel. Use the original prefab's
    # actual north and south extents to cover its added entrance masonry.
    for depth, start, end in ((front, center + prefab_bounds[2], front),
                              (back, back + 1, center + prefab_bounds[5] + 1)):
        edge = [(a, b) for a, b in spans if a[2] == depth]
        spans.extend(((a[0], a[1], z), (b[0], b[1], z)) for a, b in edge for z in range(start, end))


def fingerprint(paths):
    digests = {}
    for path in paths:
        with path.open('rb') as stream:
            digests[str(path)] = file_digest(stream, 'sha256').hexdigest()
    return digests


def main():
    legacy = AUDIT / LEGACY_CITY
    world = legacy / 'server' / 'world'
    source = _Source(world)
    paths = [legacy / 'site.json', legacy / 'audit.json', *sorted(Path(source.world.rdir).glob('*.mca'))]
    if len(paths) <= 2:
        raise RuntimeError('The historical .mca fixture is missing')
    target = new_run('legacy-city-negative-audit')
    print(target, flush=True)
    with worldfiles.offline_world(world):
        before = fingerprint(paths)
        site = json.loads(paths[0].read_text(encoding='utf-8'))
        old_audit = json.loads(paths[1].read_text(encoding='utf-8'))
        if not old_audit['passed'] or old_audit['errors']:
            raise RuntimeError('Expected the historical audit to have passed')
        terrain = _terrain(site['terrain'])
        road = site['features']['25_processional-way']
        for index, feature in enumerate(road, start=1):
            feature['name'] = f'processional-way/{index}'
            stair_clearance(feature, terrain)
        for feature, name in zip(site['features']['20_monuments'],
                                 ('royal-arch', 'terrace-arch', 'lower-gate', 'gate-bridge'), strict=True):
            feature['name'] = name
            if feature['kind'] == 'arch':
                manifest = json.loads((legacy / 'prefabs' / f'{name}.json').read_text(encoding='utf-8'))
                arch_clearance(feature, manifest['bounds'])
            else:
                stair_clearance(feature)
        started = perf_counter()
        report = audit(world, site['bounds'], site=site['bounds'], terrain=terrain, facade_span=28,
                       features=[feature for layer in site['features'].values() for feature in layer])
        checks = [
            ('buried west stair shoulder', road[6], (4079, 257, 4395), 'minecraft:tuff', 'blocked_stairway'),
            ('blocked north portal of the terrace arch', site['features']['20_monuments'][1],
             (4062, 311, 4182), 'minecraft:stone', 'blocked_arch'),
        ]
        evidence = []
        for description, feature, point, expected, kind in checks:
            state = source.state(*point)
            hit = any(e['kind'] == kind and e['feature'] == feature['name'] for e in report['errors'])
            if not hit or state != expected or point not in set(_clearance(source, feature['clearance_spans'])):
                raise RuntimeError(f'Historical obstruction was not verified at {point}: {state}')
            evidence.append({'description': description, 'state': state, 'xyz': point, 'finding': kind})
        if before != fingerprint(paths):
            raise RuntimeError('The historical fixture changed while being audited')
    report.update(seconds=round(perf_counter() - started, 3), peak_mib=round(peak_mib(), 2),
                  historical_report_passed=True, verified_obstructions=evidence, source_sha256=before)
    _json(target / 'audit.json', report)
    print(json.dumps({'passed': report['passed'], 'stats': report['stats'], 'evidence': evidence}, ensure_ascii=False))


if __name__ == '__main__':
    main()
