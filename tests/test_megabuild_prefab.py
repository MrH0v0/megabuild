"""Phase 2 prefab tests, including block-state and voxel-space transforms."""
from itertools import product
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.anvil import AIR, MAX_Y, UNSET, canonical_state
from megabuild.geometry import VoxelPatch
from megabuild.prefab import Assembler, Prefab, transform_state
from megabuild.terrain import Channel, TerrainField, Terrace, ground_skirt


def test_tall_foundation_batters_under_a_wide_foot_but_not_a_buttress_tip():
    class Cliff:
        def ground_at(self, x, z):
            return 4 if z < 8 else 0

    patch = VoxelPatch()
    patch.paint((0, 135, 0, 8, 138, 8), 'smooth_quartz')
    patch.paint((4, 135, 9, 5, 135, 18), 'smooth_quartz')
    patch.paint((4, 136, 8, 5, 137, 18), 'smooth_quartz')
    land = Cliff()
    foundation = ground_skirt(patch, land, batter_step=6, batter_limit=4)
    assert foundation.state(4, 134, 4) is not None
    assert foundation.state(4, 3, 4) is not None
    assert foundation.state(4, 134, -1) is None
    assert foundation.state(4, 128, -1) is not None
    assert foundation.state(4, 123, -2) is None
    assert foundation.state(4, 122, -2) is not None
    assert foundation.state(4, 4, -5) is None
    assert foundation.state(4, 80, 18) is None
    assert len({foundation.state(x, y, -2) for x in range(1, 8) for y in range(5, 120)}) >= 3
    assembler = Assembler(land)
    assembler.place(Prefab(patch), (16, 0, 32), turns=2)
    assert assembler.foundations.state(12, 130, 14) is None
    assert assembler.foundations.state(12, 134, 28) is not None


def test_foundation_keeps_explicit_bearing_piers_and_short_thin_gaps():
    class Level:
        def ground_at(self, x, z):
            return None if x == 3 else 0

    patch = VoxelPatch()
    patch.paint((0, 3, 0, 3, 3, 0), 'smooth_quartz')
    land = Level()
    assert ground_skirt(patch, land).state(1, 2, 0) is not None
    assert ground_skirt(patch, land).state(3, 2, 0) is None
    patch.support(2, 60, 0)
    assert ground_skirt(patch, land).state(2, 59, 0) is not None
    patch.support(3, 60, 0)
    with pytest.raises(ValueError, match='no terrain contact'):
        ground_skirt(patch, land)


def test_deep_uniform_terrain_sections_match_the_solid_mask():
    terrain = TerrainField((-96, 0, -96, 95, 225, 95), seed=81, relief=210)
    parts = {(p.cx, p.sy, p.cz): p for p in terrain.sections(VoxelPatch().palette)}
    deep = parts[0, 1, 0]
    assert np.unique(deep.ids).size == 1 and not deep.ids.flags.writeable
    for key in ((0, 1, 0), (0, 5, 0), (0, max(sy for cx, sy, cz in parts if (cx, cz) == (0, 0)), 0)):
        part = parts[key]
        assert np.array_equal(part.ids != UNSET, terrain.solid_section(tuple(k * 16 for k in key)))

CARDINALS = ('north', 'east', 'south', 'west')
STAIRS = ('straight', 'inner_left', 'inner_right', 'outer_left', 'outer_right')
RAILS = ('north_south', 'east_west', 'ascending_north', 'ascending_east', 'ascending_south', 'ascending_west',
         'north_east', 'north_west', 'south_east', 'south_west')


def states():
    for facing, half, shape, wet in product(CARDINALS, ('top', 'bottom'), STAIRS, ('true', 'false')):
        yield f'quartz_stairs[facing={facing},half={half},shape={shape},waterlogged={wet}]'
    for fam, levels in [('diorite_wall', ('none', 'low', 'tall')), ('oak_fence', ('true', 'false')),
                        ('glass_pane', ('true', 'false')), ('iron_bars', ('true', 'false')),
                        ('redstone_wire', ('none', 'side', 'up'))]:
        for connections in product(levels, repeat=4):
            yield fam + '[' + ','.join(f'{d}={v}' for d, v in zip(CARDINALS, connections)) + ']'
    for facing, hinge, half in product(CARDINALS, ('left', 'right'), ('lower', 'upper')):
        yield f'iron_door[facing={facing},hinge={hinge},half={half},open=false,powered=false]'
        yield f'chest[facing={facing},type={hinge},waterlogged=false]'
        yield f'iron_trapdoor[facing={facing},half=top,open=true,powered=true,waterlogged=false]'
    for facing, side in product(CARDINALS, ('left', 'right', 'center', 'unconnected')):
        yield f'acacia_shelf[facing={facing},side_chain={side},powered=true]'
    for d in CARDINALS:
        for first, second in (('up', d), ('down', d), (d, 'up')):
            yield f'jigsaw[orientation={first}_{second}]'
    yield from (f'minecraft:rail[shape={shape},waterlogged=false]' for shape in RAILS)
    yield from (f'minecraft:oak_log[axis={axis}]' for axis in ('x', 'y', 'z'))
    yield from (f'minecraft:oak_sign[rotation={k}]' for k in range(16))
    yield from (f'minecraft:piston[facing={d},extended=false]' for d in (*CARDINALS, 'up', 'down'))
    yield from ('water[level=8]', 'air', 'oak_leaves[persistent=false]', 'lantern[hanging=true]')


def test_state_transform_group_and_inverse():
    for state in states():
        orig = canonical_state(state)
        current = orig
        for _ in range(4):
            current = transform_state(current, 1)
        assert current == orig, state
        for axis in ('x', 'z'):
            assert transform_state(transform_state(state, mirror=axis), mirror=axis) == orig
            assert transform_state(transform_state(state, 1, axis), 1, axis) == orig
        assert transform_state(transform_state(orig, 1), 2) == transform_state(orig, 3)


@pytest.mark.parametrize(('state', 'turn', 'mirror', 'expected'), [
    ('quartz_stairs[facing=north,half=top,shape=inner_left]', 1, None,
     'quartz_stairs[facing=east,half=top,shape=inner_left]'),
    ('quartz_stairs[facing=north,shape=outer_right]', 0, 'x', 'quartz_stairs[facing=north,shape=outer_left]'),
    ('diorite_wall[north=tall,east=low,south=none,west=none,up=false]', 1, None,
     'diorite_wall[north=none,east=tall,south=low,west=none,up=false]'),
    ('diorite_wall[north=tall,east=low,south=none,west=none]', 0, 'z',
     'diorite_wall[north=none,east=low,south=tall,west=none]'),
    ('oak_door[facing=north,hinge=left]', 1, 'x', 'oak_door[facing=west,hinge=right]'),
    ('acacia_shelf[facing=east,side_chain=left]', 0, 'x', 'acacia_shelf[facing=west,side_chain=right]'),
    ('jigsaw[orientation=down_north]', 3, None, 'jigsaw[orientation=down_west]'),
    ('rail[shape=north_east]', 1, 'x', 'rail[shape=south_west]'),
    ('oak_sign[rotation=1]', 1, None, 'oak_sign[rotation=5]'),
    ('oak_sign[rotation=1]', 0, 'z', 'oak_sign[rotation=7]'),
    ('oak_log[axis=x]', 1, 'x', 'oak_log[axis=z]'),
])
def test_expected_state_transforms(state, turn, mirror, expected):
    assert transform_state(state, turn, mirror) == canonical_state(expected)


def test_archive_round_trip_anchor_ports_and_air(tmp_path):
    p = VoxelPatch()
    p.put(17, 3, -2, 'quartz_stairs[facing=north,half=bottom,shape=outer_left]')
    p.put(18, 3, -3, 'air')
    p.support(17, 3, -2)
    p.features.append({'kind': 'arch', 'cells': [(18, 3, -3)]})
    original = Prefab(p, (17, 3, -2), {'hall': (19, 4, -3)}, True, ('facade.png',))
    archive, manifest = original.save(tmp_path, 'gate')
    assert archive.name == 'gate.mbprefab.npz' and manifest.name == 'gate.json'
    restored = Prefab.load(tmp_path, 'gate')
    assert restored.anchor == original.anchor and restored.ports == original.ports
    assert restored.verified and restored.renders == ('facade.png',)
    assert restored.patch.supports == p.supports
    moved = restored.transformed(1, 'x')
    assert moved.patch.state(*moved.anchor) == canonical_state(
        'quartz_stairs[facing=west,half=bottom,shape=outer_right]')
    assert moved.ports['hall'] == (-3, 4, 19)
    assert moved.patch.state(*moved.patch.features[0]['cells'][0]) == AIR
    for _ in range(2):
        moved = moved.transformed(1, 'x')
    assert moved.anchor == restored.transformed(1, 'x').anchor
    with pytest.raises(FileExistsError):
        restored.save(tmp_path, 'gate')


def test_ground_attachment_uses_exact_terrain_and_preserves_opening():
    hill = TerrainField((-60, -10, -60, 60, 63, 60), seed=7,
                        terraces=(Terrace(6, -6, 44, 5, 8),),
                        channels=(Channel(((-45, 0, 30), (40, 12, 30)), 4, 9),))
    asset = VoxelPatch()
    asset.paint((-5, 0, -3, -3, 7, 3), 'smooth_quartz')
    asset.paint((3, 0, -3, 5, 7, 3), 'smooth_quartz')
    asset.paint((-5, 7, -3, 5, 8, 3), 'smooth_quartz')
    assembler = Assembler(hill)
    assembler.place(Prefab(asset), (4, 59, -3), turns=1)
    footprints = [(4 - z, -3 + x) for x, z in asset.inferred_supports()]
    heights = {hill.ground_at(x, z) for x, z in footprints}
    assert len(heights) > 1
    for x, z in footprints:
        ground = hill.ground_at(x, z)
        for y in range(ground, 59):
            assert assembler.foundations.state(x, y, z) is not None
    assert assembler.foundations.state(4, 57, -3) is None
    assert assembler.patch.state(4, 59, -3) is None
    palette = assembler.patch.palette
    for part in hill.sections(palette):
        for lx, lz in [(4 & 15, -3 & 15), (0, 0), (15, 15)]:
            x, z = part.cx * 16 + lx, part.cz * 16 + lz
            top = hill.ground_at(x, z)
            if top is not None and top >> 4 == part.sy:
                assert int(part.ids[lx, top & 15, lz]) != 65535


def test_strategies_swaps_and_placement_at_ceiling():
    p = VoxelPatch()
    p.put(0, 0, 0, 'stone')
    p.put(0, 1, 0, 'air')
    q = VoxelPatch()
    q.put(0, 1, 0, 'andesite')
    a = Assembler()
    altitude = MAX_Y - 1
    a.place(Prefab(q), (12, altitude, -1))
    a.place(Prefab(p), (12, altitude, -1), palette_swap={'stone': 'calcite'})
    assert a.patch.state(12, altitude, -1) == canonical_state('calcite')
    assert a.patch.state(12, MAX_Y, -1) == canonical_state('andesite')
    a.place(Prefab(p), (12, altitude, -1), strategy='keep_solid')
    assert a.patch.state(12, altitude, -1) == canonical_state('calcite')
    a.place(Prefab(p), (12, altitude, -1), strategy='carve_air')
    assert a.patch.state(12, MAX_Y, -1) == AIR
    with pytest.raises(ValueError, match='Block Y'):
        a.place(Prefab(p), (12, MAX_Y, -1))


def test_place_with_report_preserves_masked_blocks_and_counts_each_placement():
    blocks = VoxelPatch()
    blocks.paint((0, 0, 0, 1, 0, 0), 'stone')
    blocks.paint((0, 0, 1, 1, 0, 1), 'air')
    prefab = Prefab(blocks, ports={'entry': (1, 0, 0)})
    assembly = Assembler(protect_mask=lambda x, y, z: x == 16)
    assembly.patch.paint((16, 8, 1, 17, 8, 2), 'bricks')

    first = assembly.place_with_report(prefab, (16, 8, 1), strategy='carve_air')
    assert first == {'ports': {'entry': (17, 8, 1)}, 'avoided_voxels': 2}
    assert assembly.patch.state(16, 8, 1) == 'minecraft:bricks'
    assert assembly.patch.state(16, 8, 2) == 'minecraft:bricks'
    assert assembly.patch.state(17, 8, 1) == 'minecraft:stone'
    assert assembly.patch.state(17, 8, 2) == AIR

    second = assembly.place_with_report(prefab, (20, 8, 1), strategy='carve_air')
    assert second == {'ports': {'entry': (21, 8, 1)}, 'avoided_voxels': 0}
    assert assembly.avoided_voxels == 2


def test_coordinates_and_palette_round_trip_through_four_turns():
    p = VoxelPatch()
    p.put(-17, 6, 32, 'diorite_wall[north=tall,east=low]')
    p.put(131, 5, -3, 'jigsaw[orientation=down_east]')
    original = Prefab(p, (40, 4, 21))
    transformed = original
    for _ in range(4):
        transformed = transformed.transformed(1)
    assert transformed.anchor == original.anchor
    assert transformed.patch.sections.keys() == p.sections.keys()
    for key, ids in p.sections.items():
        np.testing.assert_array_equal(ids, transformed.patch.sections[key])
