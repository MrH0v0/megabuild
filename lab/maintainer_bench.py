"""Measure maintainer audit fixtures without opening a live server or save."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
import tracemalloc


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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=('log',))
    parser.add_argument('--base', type=Path, default=ROOT, help='checkout containing mcp_minecraft/')
    args = parser.parse_args()
    sys.path.insert(0, str(args.base.resolve() / 'mcp_minecraft'))
    os.environ.update(MC_DIR=str(EVIDENCE / 'game'), MC_SERVER_DIR=str(EVIDENCE / 'offline'))
    import mc

    print(json.dumps(log_tail(mc), indent=2))
