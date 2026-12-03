from itertools import product
from time import perf_counter
import tracemalloc

import numpy as np
import pytest

from megabuild.anvil import AIR, UNSET, Palette
from megabuild.audit import audit
from megabuild.geometry import VoxelPatch
from megabuild.terrain import ContourBench, TerrainField


BOUNDS = (0, 0, -2, 31, 39, 2)


def terrain_field(overlap=False):
    low = ContourBench(0, 0, 24, 26, 26, 20, stories=1)
    high = ContourBench(0, 0, 32, 26, 26, 18, stories=1)
    return TerrainField(BOUNDS, benches=[high, low] if overlap else [low])


def generated_terrain(field):
    patch = VoxelPatch(Palette(['granite']))
    for section in field.sections(patch.palette):
        origin = (16 * section.cx, 16 * section.sy, 16 * section.cz)
        patch.write(origin, section.ids, strategy='carve_air')
    return patch


@pytest.mark.parametrize('overlap', [False, True])
def test_support_matches_generated_sections(overlap):
    generated = generated_terrain(terrain_field(overlap))
    field = terrain_field(overlap)
    for origin in product((0, 16), (0, 16, 32), (-16, 0)):
        ids = generated.sections.get(tuple(coord >> 4 for coord in origin))
        expected = np.zeros((16, 16, 16), bool) if ids is None else (ids != UNSET) & (ids != 0)
        np.testing.assert_array_equal(field.solid_section(origin), expected, err_msg=str(origin))

    # The higher bench's bottom trim crosses the lower gallery at this voxel.
    assert generated.state(20, 14, 0) == ('minecraft:polished_andesite' if overlap else AIR)
    assert generated.state(20, 17, 0) == AIR
    assert generated.state(16, 18, 0) == 'minecraft:sandstone'
    assert generated.state(14, 14, 0) not in (None, AIR, 'minecraft:sandstone', 'minecraft:polished_andesite')


def test_audit_distinguishes_gallery_air_from_bearing_rock():
    reference = generated_terrain(terrain_field())
    field = terrain_field()
    floating = VoxelPatch(Palette(['bricks']))
    seated = VoxelPatch(Palette(['cobblestone']))
    floating.paint((18, 14, 0, 22, 14, 0), 'iron_block')
    seated.paint((14, 14, 0, 18, 14, 0), 'iron_block')

    for x in range(18, 23):
        for dx, dy, dz in ((0, 0, 0), (1, 0, 0), (-1, 0, 0), (0, 1, 0),
                           (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            assert reference.state(x + dx, 14 + dy, dz) == AIR
    assert reference.state(14, 14, 0) not in (None, AIR, 'minecraft:sandstone', 'minecraft:polished_andesite')
    assert reference.state(18, 14, 0) == AIR

    report = audit(floating, BOUNDS, terrain=field)
    assert not report['passed']
    assert report['stats']['floating_components'] == 1
    assert [(e['kind'], e['voxel_count']) for e in report['errors']] == [('floating_component', 5)]
    report = audit(seated, BOUNDS, terrain=field)
    assert report['passed']
    assert report['stats']['floating_components'] == 0


def test_sparse_queries_skip_irrelevant_benches(monkeypatch):
    nearby = ContourBench(0, 0, 24, 26, 26, 20, stories=1)
    distant = [ContourBench(1000 * i, 0, 24, 26, 26, 20, stories=1) for i in range(1, 17)]
    upper = ContourBench(0, 0, 160, 26, 26, 20, stories=1)
    calls = []
    facing = ContourBench.facing

    def track_facing(bench, x, y, z):
        calls.append(bench)
        return facing(bench, x, y, z)

    monkeypatch.setattr(ContourBench, 'facing', track_facing)
    tracemalloc.start()
    start = perf_counter()
    try:
        field = TerrainField((-20000, -64, -20000, 20000, 2031, 20000), relief=12,
                             benches=[nearby, *distant, upper])
        gallery = field.solid_section((16, 16, 0))
        assert gallery.shape == (16, 16, 16)
        assert not gallery[4, 1, 0]
        assert not field.solid_section((16, 176, 0)).any()
        assert field.solid_section((16, -64, 0)).any()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert calls == [nearby]
    assert perf_counter() - start < 5
    assert peak < 8 * 1024 * 1024
