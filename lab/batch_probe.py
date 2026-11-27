"""Measure a reproducible mixed-material job against the live lab."""
import argparse
import json
from pathlib import Path
import random
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import numpy as np

import lab

SHAPE = (32, 32, 64)
PALETTE = ['stone', 'quartz_block', 'red_concrete', 'amethyst_block',
           'orange_concrete', 'cyan_concrete', 'gold_block', 'deepslate']


def run(report, tiles):
    if not lab.mc.is_running():
        raise RuntimeError('Start the lab first')
    x, y, z = random.SystemRandom().randrange(32768, 56000) * 512, 2000, -1024
    width, height, depth = SHAPE
    reader = lab.mc.WorldReader()
    for dx in range(0, tiles * width, 16):
        for dz in range(0, depth, 16):
            if reader.chunk((x + dx) >> 4, (z + dz) >> 4) is not None:
                raise RuntimeError('Probe region already exists. Rerun to choose an unused region.')
    report.update(origin=[x, y, z], tile_shape=list(SHAPE), seed=2031, tiles=[])
    with TemporaryDirectory(prefix='batch-probe-', dir=lab.STATE) as directory:
        measure(report, tiles, Path(directory))


def measure(report, tiles, path):
    x, y, z = report['origin']
    width, height, depth = SHAPE
    lab.json_file(path / 'palette.json', PALETTE)
    rng = np.random.default_rng(report['seed'])
    initial_tickets = lab.mc.cmd('forceload query')
    started = time.perf_counter()
    for index in range(tiles):
        array = rng.integers(len(PALETTE), size=SHAPE, dtype=np.uint8)
        tile = path / 'tile.npy'
        np.save(tile, array)
        tx = x + width * index
        tick = time.perf_counter()
        result = subprocess.run(
            [sys.executable, '-X', 'utf8', str(lab.ROOT / 'lab/batch.py'), str(tile),
             str(path / 'palette.json'), str(tx), str(y), str(z)],
            capture_output=True, text=True, encoding='utf-8', timeout=120, check=True,
        )
        stats = json.loads(result.stdout)
        elapsed = round(time.perf_counter() - tick, 3)
        got, names = lab.mc.WorldReader().box(tx, y, z, tx + width - 1, y + height - 1, z + depth - 1)
        indexes = {f'minecraft:{block}': i for i, block in enumerate(PALETTE)}
        actual = np.array([indexes.get(name, -1) for name in names], dtype=np.int16)[got]
        if not np.array_equal(actual, array):
            raise RuntimeError(f'Tile {index} differs from the expected array after the write')
        report['tiles'].append(dict(tile=index, voxels=array.size, commands=stats['commands'], seconds=elapsed))
        print(json.dumps(report['tiles'][-1]), flush=True)
    report['elapsed_seconds'] = round(time.perf_counter() - started, 3)
    report['tickets_restored'] = lab.mc.cmd('forceload query') == initial_tickets
    report['players_online'] = len(lab.mc.players())
    if not report['tickets_restored']:
        raise RuntimeError('Force-load tickets changed during the batch job')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tiles', type=int, choices=range(1, 33), default=8, metavar='1..32')
    parser.add_argument('--report', default='batch-probe')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_-]+', args.report):
        parser.error('--report must be a simple file stem')
    report = {'passed': False}
    try:
        run(report, args.tiles)
        report['passed'] = True
    except subprocess.CalledProcessError as exc:
        report['error'] = (exc.stderr.strip() or exc.stdout.strip())[-2000:]
        raise
    except Exception as exc:
        report['error'] = str(exc)
        raise
    finally:
        lab.json_file(lab.STATE / f'{args.report}.json', report)
        print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
