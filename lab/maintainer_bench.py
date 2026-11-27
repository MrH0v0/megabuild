"""Measure maintainer audit fixtures without opening a live server or save."""
import argparse
from contextlib import nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time
import tracemalloc
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'mcserver/maintainer-audit'


def log_tail(mc):
    directory = EVIDENCE / 'log-bench/logs'
    directory.mkdir(parents=True, exist_ok=True)
    log = directory / 'latest.log'
    terminal = b'[INFO] MAINTAINER_MARKER: last line'
    batch = b'[INFO] Ordinary entry for a deterministic maintenance fixture.\n' * 1024
    expected_bytes = len(batch) * 512 + len(terminal) + 1
    if not log.exists() or log.stat().st_size != expected_bytes:
        with log.open('wb') as out:
            for _ in range(512):
                out.write(batch)
            out.write(terminal + b'\n')
    mc.SERVER_DIR = str(directory.parent)
    data = {'file_bytes': expected_bytes}
    for name, args in (('tail', (60,)), ('filter', (1, 'maintainer_marker'))):
        tracemalloc.start()
        start = time.perf_counter()
        lines = mc.log_tail(*args)
        elapsed = time.perf_counter() - start
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert len(lines) == args[0] and lines[-1] == terminal.decode()
        data[name] = {'seconds': round(elapsed, 4), 'peak_mib': round(peak / 2**20, 3), 'lines': len(lines)}
    return data


def array_planning(mc):
    import numpy as np

    class DryRun:
        def command(self, command):
            return 'Changed the block' if command.startswith('setblock') else 'Successfully filled 2 block(s)'

        def close(self):
            pass

    mc.loaded_area = lambda *boxes: nullcontext()
    mc.rcon = DryRun
    cases = {'dense': (np.zeros((128, 64, 64), dtype=np.uint8), 4096),
             'alternating': (np.indices((64, 32, 64), sparse=True)[0] % 2, 131_072)}
    cases['alternating'] = (np.broadcast_to(cases['alternating'][0], (64, 32, 64)), 131_072)
    data = {}
    for name, (ids, expected_commands) in cases.items():
        tracemalloc.start()
        start = time.perf_counter()
        result = mc.place_array(0, 0, 0, ids, ['stone', 'gold_block'], fix=False)
        elapsed = time.perf_counter() - start
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert result['commands'] == expected_commands and result['error_count'] == 0
        data[name] = {'seconds': round(elapsed, 4), 'peak_mib': round(peak / 2**20, 3),
                      'voxels': ids.size, 'commands': expected_commands}
    return data


def top_render(mc):
    saved = EVIDENCE / 'render-bench/sky-gardens'
    if not (saved / 'level.dat').is_file():
        with ZipFile(ROOT / 'maps/sky-gardens.zip') as bundle:
            bundle.extractall(saved.parent)
    mc.SERVER_DIR = str(saved.parent)
    mc.world_dir = lambda: str(saved)
    mc.is_running = lambda: False
    bounds = (-64, -64, -64, 63, 1983, 63)
    tracemalloc.start()
    start = time.perf_counter()
    png, path, info = mc.render_view(*bounds, view='top', max_px=384)
    seconds = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {'seconds': round(seconds, 4), 'peak_mib': round(peak / 2**20, 3), 'bounds': bounds,
            'pixels': info['pixels'], 'sha256': sha256(png).hexdigest(), 'image': path}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    benchmarks = {'log': log_tail, 'array': array_planning, 'render-top': top_render}
    parser.add_argument('case', choices=benchmarks)
    parser.add_argument('--base', type=Path, default=ROOT, help='checkout containing mcp_minecraft/')
    args = parser.parse_args()
    sys.path.insert(0, str(args.base.resolve() / 'mcp_minecraft'))
    os.environ.update(MC_DIR=str(EVIDENCE / 'game'), MC_SERVER_DIR=str(EVIDENCE / 'offline'))
    import mc

    print(json.dumps(benchmarks[args.case](mc), indent=2))
