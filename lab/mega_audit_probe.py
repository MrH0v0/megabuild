"""Calibrate the deterministic geometry audit against the preserved V7 site."""
import argparse
import json
from pathlib import Path
import re
import sys
import time

from mega_runtime import AUDIT, new_run, peak_mib
import lab

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.audit import audit
from megabuild.anvil import DATA_VERSION, nbt, worldfiles
from megabuild.geometry import VoxelPatch

V7_BOUNDS = (-1350, 59, -6950, 1350, 2031, -4850)


def rejected_intents(path):
    boxes = []
    raw = path.read_bytes()
    encoding = 'utf-16' if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig'
    for line in raw.decode(encoding).splitlines():
        pattern = r'That position is out of this world!\s*\|\s*fill\s+((?:-?\d+\s+){6})'
        if match := re.search(pattern, line):
            coords = tuple(map(int, match[1].split()))
            boxes.append(tuple(map(min, zip(coords[:3], coords[3:])))
                         + tuple(map(max, zip(coords[:3], coords[3:]))))
    return boxes


def fingerprint(paths):
    return {str(path): (stamp.st_size, stamp.st_mtime_ns) for path in paths for stamp in (path.stat(),)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse-geometry', type=Path, help='Reuse an unchanged V7 geometry scan under the audit root')
    args = parser.parse_args()
    run = new_run('audit-v7')
    print(f'Run directory {run}', flush=True)
    world = lab.INSTALL / 'server' / 'world'
    log = lab.ROOT / 'build' / 'v7' / 'write8.log'
    _, folder = lab.mc.dimension_region(world, 'minecraft:overworld')
    regions = Path(folder)
    candidates = [world / 'level.dat', log, *regions.glob('*.mca')]
    before = fingerprint(candidates)
    start = time.perf_counter()
    with worldfiles.offline_world(world):
        metadata = nbt.load_file(world / 'level.dat')[1]['Data']
        if metadata['DataVersion'] != DATA_VERSION:
            raise RuntimeError('V7 is not a Minecraft 26.3 world')
        if not (intents := rejected_intents(log)):
            raise RuntimeError('The V7 write log contained no recognized bounds rejection')
        if args.reuse_geometry is None:
            # V7 laid its continuous ground layer at Y61 through Y63.
            result = audit(world, V7_BOUNDS, support_y=63, intents=intents, facade_span=38)
            geometry = None
        else:
            saved = args.reuse_geometry.resolve()
            if not saved.is_relative_to(AUDIT.resolve()):
                raise ValueError('The saved geometry scan must be under the megabuild audit root')
            result = json.loads(saved.read_text(encoding='utf-8'))
            geometry = result['calibration']
            if (not geometry['unchanged'] or geometry['bounds'] != list(V7_BOUNDS)
                    or geometry['data_version'] != DATA_VERSION
                    or any(stamp >= saved.parent.stat().st_ctime_ns for _, stamp in before.values())):
                raise ValueError('The saved V7 scan does not match the unchanged inputs')
            checks = audit(VoxelPatch(), V7_BOUNDS, intents=intents, facade_span=None)
            result['errors'] = sorted(
                [item for item in result['errors'] if item.get('source') != 'intent'] + checks['errors'],
                key=lambda item: (item['kind'], item['bbox']))
            result['stats']['out_of_bounds'] = sum(item['voxel_count'] for item in result['errors']
                                                   if item['kind'] == 'out_of_bounds')
            result['passed'] = not result['errors']
            result['closeup_cameras'] = [item['closeup_camera'] for item in (*result['errors'], *result['warnings'])]
    unchanged = before == fingerprint([world / 'level.dat', log, *regions.glob('*.mca')])
    result['calibration'] = {'bounds': V7_BOUNDS, 'rejected_intents': len(intents),
                             'unchanged': unchanged, 'data_version': DATA_VERSION,
                             'seconds': round(time.perf_counter() - start, 3), 'peak_mib': round(peak_mib(), 2)}
    if geometry is not None:
        result['calibration'].update(geometry_report=str(saved), geometry_seconds=geometry['seconds'],
                                     peak_mib=max(result['calibration']['peak_mib'], geometry['peak_mib']))
    path = run / 'v7-audit.json'
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({**result['stats'], **result['calibration'], 'report': str(path)}, ensure_ascii=False), flush=True)
    if (not unchanged or not intents or not result['stats']['floating_components']
            or not result['stats']['out_of_bounds'] or result['calibration']['peak_mib'] >= 2560):
        raise RuntimeError('V7 audit calibration missed a hard gate')


if __name__ == '__main__':
    main()
