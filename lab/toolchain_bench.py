"""Measure saved-region summaries in the independent audit world."""
import argparse
import json
import re
import time
from unittest.mock import patch

import lab
from lab import mc
from render_probe import peak_mib


BOUNDS = {
    'dense': (-256, 1664, -256, -81, 1919, -81),
    'sparse': (512, 1664, 512, 687, 1919, 687),
}


class RegionMeter:
    def __init__(self):
        self.bytes_read = 0

    def open(self, *args, **kwargs):
        meter = self

        class MeteredFile:
            def __enter__(self):
                self.file = open(*args, **kwargs)
                return self

            def __exit__(self, *exc):
                self.file.close()

            def seek(self, *args):
                return self.file.seek(*args)

            def read(self, *args):
                data = self.file.read(*args)
                meter.bytes_read += len(data)
                return data

        return MeteredFile()


def prepare():
    import mcp_server

    with lab.lifecycle_lock():
        mcp_server.t_fill(*BOUNDS['dense'], block='stone')
        mcp_server.t_fill(513, 1701, 514, 513, 1701, 514, block='gold_block')
    reader = mc.WorldReader()
    assert all(reader.block(*bounds) == 'minecraft:stone'
               for bounds in (BOUNDS['dense'][:3], BOUNDS['dense'][3:]))
    assert reader.block(513, 1701, 514) == 'minecraft:gold_block'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=['prepare', *BOUNDS])
    parser.add_argument('--label', default='local')
    parser.add_argument('--mode', choices=['summary', 'list'], default='summary')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9_-]+', args.label):
        parser.error('label must contain lowercase letters, digits, hyphens or underscores')
    if lab.INSTANCE != 'audit' or not mc.is_running():
        raise RuntimeError('Start the isolated audit instance first')
    if args.case == 'prepare':
        prepare()
        return

    meter = RegionMeter()
    start = time.perf_counter()
    with lab.lifecycle_lock(), patch.object(mc.nbt, 'open', meter.open, create=True):
        result = mc.describe_box(*BOUNDS[args.case], mode=args.mode)
    report = {'label': args.label, 'case': args.case, 'elapsed_seconds': round(time.perf_counter() - start, 3),
              'peak_working_set_mib': peak_mib(), 'region_bytes_read': meter.bytes_read}
    size = 176 * 256 * 176
    if args.mode == 'summary':
        assert result['counts'] == ({'minecraft:stone': size} if args.case == 'dense' else
                                    {'minecraft:air': size - 1, 'minecraft:gold_block': 1}), result
        report['result'] = result
    else:
        assert result['total_non_air'] == (size if args.case == 'dense' else 1), result
        assert result['shown'] == (400 if args.case == 'dense' else 1), result
        report['result'] = {**result, 'blocks': result['blocks'][:1]}
    lab.json_file(lab.STATE / 'audit-evidence' / f'{args.label}-{args.mode}-{args.case}.json', report)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
