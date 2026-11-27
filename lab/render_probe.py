"""Measure one real render of the high-world or wide performance fixture."""
import argparse
import ctypes
from ctypes import wintypes
import io
import json
import time

from PIL import Image

import lab
from smoke import has_geometry


class ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD),
                ('peak', ctypes.c_size_t), ('current', ctypes.c_size_t),
                ('other', ctypes.c_size_t * 6)]


def peak_mib():
    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return round(counters.peak / 2**20)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=['wide', 'tall'])
    parser.add_argument('--smoke-report', default='smoke')
    args = parser.parse_args()
    if args.case == 'wide':
        metrics = json.loads((lab.STATE / f'{args.smoke_report}.json').read_text(encoding='utf-8'))
        if len(metrics['dense_tiles']) < 3:
            parser.error('wide requires a smoke report with at least three tiles')
        x, z = metrics['origin']
        bounds = x + 512, 1600, z, x + 1663, 1663, z + 127
    else:
        bounds = 0, lab.MIN_Y, 0, 47, lab.MAX_Y, 47
    with lab.lifecycle_lock():
        started = time.perf_counter()
        data, path = lab.mc.render(*bounds)
        elapsed = time.perf_counter() - started
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        assert has_geometry(im), 'Expected an actual rendered fixture'
        report = dict(case=args.case, bounds=bounds, seconds=round(elapsed, 3),
                      png_size=im.size, png_bytes=len(data), peak_mcp_mib=peak_mib(), path=path)
    lab.json_file(lab.STATE / f'render-{args.case}.json', report)
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
