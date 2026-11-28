"""Cold-load a terrain-and-asset gallery in the native Minecraft 26.3 server."""
from collections import defaultdict
import json
from pathlib import Path
import sys
import time

from mega_scale_probe import verify
from mega_runtime import IsolatedServer, new_run, peak_mib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.anvil import AIR, AnvilWorld, Palette, canonical_state
from megabuild.geometry import VoxelPatch
from megabuild.grammar import (arch_vault, arcade_colonnade, foliage_cluster, grounded_stairway,
                               pitched_roof, recessed_window, rotunda_dome, spire_tower, waterfall)
from megabuild.prefab import Assembler, Prefab
from megabuild.terrain import Channel, TerrainField, Terrace
from megabuild.world_store import LayerStore


def archive_placement(directory, assembler, name, patch, x, z, samples, *, turns=0, mirror=None,
                      y=None, grounded=True, points=()):
    prefab = Prefab(patch)
    prefab.save(directory, name)
    loaded = Prefab.load(directory, name)
    oriented = loaded.transformed(turns, mirror)
    dx, dz = x - oriented.anchor[0], z - oriented.anchor[2]
    if y is None:
        y = max(assembler.terrain.ground_at(px + dx, pz + dz)
                for px, pz in oriented.patch.inferred_supports()) + 1
    assembler.place(loaded, (x, y, z), turns=turns, mirror=mirror,
                    strategy='carve_air', grounded=grounded)
    for rx, ry, rz, state in points:
        point = (x + rx, y + ry, z + rz)
        expected = canonical_state(state)
        samples[point[0] >> 4, point[2] >> 4][point] = expected
    return y


def gallery(run):
    palette = Palette()
    lo, hi = 128, 319
    terrain = TerrainField(
        (lo, 0, lo, hi, 64, hi), seed=991,
        terraces=(Terrace(215, 217, 52, 23, 17), Terrace(177, 225, 44, 12, 14)),
        channels=(Channel(((268, 55, 182), (279, 30, 225), (303, 12, 263)), 4, 14),))
    assembler = Assembler(terrain, palette)
    samples = defaultdict(dict)
    library = run / 'prefabs'

    def place(name, patch, x, z, **options):
        return archive_placement(library, assembler, name, patch, x, z, samples, **options)

    place('arch', arch_vault(25, 17, 11, 9, rings=3, gothic=True), 221, 236,
          points=((0, 6, 0, AIR), (0, 21, 2, AIR), (-14, 3, 0, 'calcite')))
    place('tower', spire_tower(25, 75), 176, 189,
          points=((0, 74, 0, 'polished_diorite'), (0, 76, 0, AIR)))
    place('rotunda', rotunda_dome(12, 22, columns=12, dome_rise=9), 255, 185,
          points=((11, 10, 0, 'smooth_quartz'), (11, 10, 3, AIR)))
    place('arcade', arcade_colonnade(3, 12, 15, 5, stories=2, radius=21), 236, 247,
          points=((0, 6, 21, 'smooth_quartz'), (6, 6, 20, AIR)))
    place('window', recessed_window(7, 20, 7), 194, 240,
          points=((1, 5, 4, AIR), (5, 5, 4, 'smooth_quartz')))
    cottage = VoxelPatch()
    cottage.paint((0, 0, 0, 8, 5, 12), 'smooth_quartz')
    house_y = place('house', cottage, 196, 277)
    place('roof', pitched_roof(13, 9), 204, 277, turns=1, y=house_y + 6, grounded=False,
          points=((-4, 0, -1, 'polished_diorite_stairs[facing=south,half=bottom,shape=straight,waterlogged=false]'),))
    place('grove', foliage_cluster(3, 18, radius=8), 248, 221)
    foot = max(terrain.ground_at(x, z) for x in range(218, 225) for z in range(248, 277)) + 2
    steps = grounded_stairway((0, 0, 0), (0, 13, -28), 7)
    place('stairs', steps, 221, 276, y=foot,
          points=((0, 0, 0, 'smooth_quartz_slab[type=top,waterlogged=false]'),))
    falls = waterfall(((0, 0, 0), (0, -10, 3), (0, -19, 9)), 5)
    place('falls', falls, 272, 220, y=48, grounded=False)
    return palette, terrain, assembler, samples


def main():
    run = new_run('asset')
    print(f'Run directory {run}', flush=True)
    runtime = IsolatedServer(run)
    runtime.prepare()
    with runtime.running():
        pass
    start = time.perf_counter()
    palette, terrain, assembler, samples = gallery(run)
    store = LayerStore(AnvilWorld(runtime.world), run / 'layers.sqlite3')
    store.replace_layer('00_terrain', terrain.sections(palette), palette)
    store.replace_layer('10_foundations', assembler.foundations, palette)
    store.replace_layer('20_assets', assembler.patch, palette)
    stats = store.commit()
    stats.update(write_seconds=round(time.perf_counter() - start, 3))
    # Save audit evidence before the native server adds derived lighting data.
    import isorender
    from mcp_minecraft import mc

    reader = mc.WorldReader(str(runtime.world))
    bounds = (128, 0, 128, 319, 142, 319)
    image, style = isorender.render_sparse(reader, bounds, 1280, 0, 'textured')
    path = run / 'gallery.png'
    image.save(path)
    cold = time.perf_counter()
    with runtime.running() as connection:
        started = time.perf_counter()
        outcomes = verify(connection, samples)
    errors, lines = runtime.log_errors()
    matches = sum(outcome['matched'] for outcome in outcomes)
    stats.update(cold_start_seconds=round(started - cold, 3), samples=len(outcomes), matches=matches,
                 log_error_count=errors, log_error_first_lines=lines, peak_mib=round(peak_mib(), 2),
                 render=str(path), render_style=style)
    runtime.write_report('asset-samples.json', outcomes)
    runtime.write_report('asset-report.json', stats)
    print(json.dumps(stats, ensure_ascii=False), flush=True)
    if not outcomes or matches != len(outcomes) or errors or stats['peak_mib'] >= 2560:
        raise RuntimeError('Asset preview or native cold readback missed a Phase 2 gate')


if __name__ == '__main__':
    main()
