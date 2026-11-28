"""Write a 1024×1024 sparse high world and check 500 blocks with Minecraft 26.3."""
from collections import defaultdict
import json
from pathlib import Path
import sys
import time

import numpy as np

if __package__:
    from .mega_runtime import IsolatedServer, new_run, peak_mib
else:
    from mega_runtime import IsolatedServer, new_run, peak_mib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.anvil import DATA_VERSION, MAX_Y, AnvilWorld, Palette, SparseSection, nbt
from megabuild.world_store import LayerStore

FIRST_CHUNK, CHUNKS = 64, 64
START = FIRST_CHUNK * 16
END = (FIRST_CHUNK + CHUNKS) * 16 - 1
BOUNDS = (START, 0, START, END, MAX_Y, END)
MATERIALS = (
    'tuff',
    'andesite',
    'calcite',
    'smooth_quartz',
    'smooth_quartz_slab[type=top,waterlogged=false]',
    'smooth_quartz_stairs[facing=east,half=top,shape=straight,waterlogged=false]',
    'stone_brick_wall',
    'oak_leaves[distance=7,persistent=true,waterlogged=false]',
)
WALL = 'stone_brick_wall[east=low,north=none,south=none,up=true,waterlogged=false,west=none]'


def fixture_for(cx, cz, ids):
    """Use overlapping wavelength bands, articulated white shelves and sparse high towers."""
    x = cx * 16 + np.arange(16)[:, None]
    z = cz * 16 + np.arange(16)[None, :]
    wave = np.sin((x + 0.35 * z) * 0.041) * 4 + np.cos((z - 0.27 * x) * 0.076) * 3
    wave += 1.5 * np.sin(x * 0.28 + np.cos(z * 0.13))
    tops = np.rint(47 + wave).astype(np.int16)
    grain = (x * 17 + z * 31) % 47
    base = START + ((cx * 313 + cz * 911) % 987)
    if (cx, cz) == (FIRST_CHUNK, FIRST_CHUNK):
        base = MAX_Y - 12
    tuff, andesite, calcite, quartz, slab, stair, wall, leaves = ids
    sections = {}
    for sy in range(int(tops.max()) // 16 + 1):
        y = sy * 16 + np.arange(16)[None, :, None]
        depth = tops[:, None, :] - y
        rock = np.where((grain[:, None, :] + y * 13) % 47 < 7, andesite, tuff)
        sections[sy] = np.where(depth < 0, 0, np.where(depth < 2, calcite, rock)).astype(np.uint16)
    for y in range(base, base + 13):
        block = sections.setdefault(y >> 4, np.zeros((16, 16, 16), np.uint16))
        level = y - base
        inset = 1 if level < 3 else 2 if level < 10 else 3
        block[inset:16 - inset, y & 15, inset:16 - inset] = quartz
        if level == 3:
            block[1, y & 15, 3:13] = stair
        if level in (2, 10):
            block[1, y & 15, 2:14] = slab
            block[14, y & 15, 2:14] = slab
        if level in (5, 7, 8):
            block[2:5, y & 15, 4:7] = 0
        if level == 6:
            block[2:4, y & 15, 4:7] = 0
            block[3, y & 15, 5] = wall
        if level == 12:
            block[6, y & 15, 6] = leaves
    return sections, base


def layout(ids):
    for rz in range(2, 4):
        for rx in range(2, 4):
            for cz in range(rz * 32, rz * 32 + 32):
                for cx in range(rx * 32, rx * 32 + 32):
                    sections, _ = fixture_for(cx, cz, ids)
                    for sy, blocks in sections.items():
                        yield SparseSection(cx, sy, cz, blocks)


def sample_points(ids, palette):
    rng = np.random.default_rng(2615023)
    population = [(cx, cz) for cx in range(FIRST_CHUNK, FIRST_CHUNK + CHUNKS)
                  for cz in range(FIRST_CHUNK, FIRST_CHUNK + CHUNKS)]
    chosen = rng.choice(len(population), size=49, replace=False).tolist()
    if 0 in chosen:
        chosen.remove(0)
    chosen = [0, *chosen]
    if len(chosen) < 50:
        chosen.append(next(index for index in range(len(population)) if index not in chosen))
    samples = defaultdict(dict)
    for index in chosen:
        cx, cz = population[index]
        sections, base = fixture_for(cx, cz, ids)
        required = [(1, base + 3, 4), (1, base + 2, 4), (3, base + 6, 5), (6, base + 12, 6)]
        if index == 0:
            required += [(7, MAX_Y, 7), (3, 0, 3)]
        cells = samples[cx, cz]
        for x, y, z in required:
            cells[cx * 16 + x, y, cz * 16 + z] = (
                WALL if (x, y, z) == (3, base + 6, 5) else palette[sections[y >> 4][x, y & 15, z]])
        while len(cells) < 10:
            sy = int(rng.choice(list(sections)))
            x, ly, z = (int(value) for value in rng.integers(0, 16, 3))
            bid = int(sections[sy][x, ly, z])
            if bid and bid != ids[6]:
                cells[cx * 16 + x, sy * 16 + ly, cz * 16 + z] = palette[bid]
    return samples


def verify(connection, samples):
    outcomes = []
    chunks = list(samples)
    for start in range(0, len(chunks), 5):
        group = chunks[start:start + 5]
        loaded = []
        try:
            for cx, cz in group:
                reply = connection.command(f'forceload add {cx * 16} {cz * 16}')
                if not reply.lower().startswith('marked'):
                    raise RuntimeError(f'Minecraft failed to load sample chunk ({cx}, {cz})')
                loaded.append((cx, cz))
            for cx, cz in group:
                for (x, y, z), expected in samples[cx, cz].items():
                    deadline = time.monotonic() + 30
                    while True:
                        reply = connection.command(f'execute if block {x} {y} {z} {expected}')
                        if 'not loaded' not in reply.lower() or time.monotonic() >= deadline:
                            break
                        time.sleep(0.15)
                    outcomes.append({'xyz': [x, y, z], 'expected': expected,
                                     'matched': reply.startswith('Test passed'), 'response': reply})
        finally:
            for cx, cz in loaded:
                connection.command(f'forceload remove {cx * 16} {cz * 16}')
    return outcomes


def main():
    run = new_run('scale')
    print(f'Run directory {run}', flush=True)
    runtime = IsolatedServer(run)
    runtime.prepare()
    with runtime.running():
        pass
    level = nbt.load_file(runtime.world / 'level.dat')[1]['Data']
    if level['DataVersion'] != DATA_VERSION or 'file/lab-height' not in level['DataPacks']['Enabled']:
        raise RuntimeError('Minecraft did not create an enabled 26.3 high world')

    store = LayerStore(AnvilWorld(runtime.world), run / 'layers.sqlite3')
    palette = Palette(MATERIALS)
    ids = [palette.id(s) for s in MATERIALS]
    start = time.perf_counter()
    store.replace_layer('00_scale_fixture', layout(ids), palette)
    staged = time.perf_counter()
    stats = store.commit()
    written = time.perf_counter()
    stats.update(bounds=BOUNDS, data_version=DATA_VERSION, stage_seconds=round(staged - start, 3),
                 anvil_seconds=round(written - staged, 3), write_seconds=round(written - start, 3),
                 peak_mib=round(peak_mib(), 2))
    runtime.write_report('scale-report.json', stats)
    print(json.dumps(stats), flush=True)
    if stats['non_air_voxels'] < 50_000_000 or written - start >= 90 or stats['peak_mib'] >= 2560:
        raise RuntimeError('Scale write missed a hard gate')

    samples = sample_points(ids, palette)
    start = time.perf_counter()
    with runtime.running() as connection:
        cold_start = time.perf_counter()
        outcomes = verify(connection, samples)
    finished = time.perf_counter()
    correct = sum(point['matched'] for point in outcomes)
    errors, error_lines = runtime.log_errors()
    stats.update(cold_start_seconds=round(cold_start - start, 3), readback_seconds=round(finished - cold_start, 3),
                 samples=len(outcomes), matches=correct, match_percent=correct / len(outcomes) * 100,
                 log_error_count=errors, log_error_first_lines=error_lines, peak_mib=round(peak_mib(), 2))
    runtime.write_report('scale-samples.json', outcomes)
    runtime.write_report('scale-report.json', stats)
    print(json.dumps(stats), flush=True)
    if (correct != 500 or len(outcomes) != 500 or errors or stats['peak_mib'] >= 2560
            or not any(point['xyz'][1] > 1800 for point in outcomes)):
        raise RuntimeError('26.3 cold readback missed a hard gate')


if __name__ == '__main__':
    main()
