"""Geometric invariants of the Phase 2 masonry vocabulary."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.anvil import AIR, MAX_Y
from megabuild.audit import audit
from megabuild.grammar import (arch_vault, arcade_colonnade, foliage_cluster, grounded_stairway,
                               pitched_roof, recessed_window, rotunda_dome, spire_tower, waterfall)
from megabuild.prefab import Assembler, Prefab
from megabuild.terrain import TerrainField


@pytest.mark.parametrize('gothic', [False, True])
def test_arch_vault_has_clear_span_and_recessed_masonry(gothic):
    arch = arch_vault(23, 15, 12, 9, rings=3, gothic=gothic)
    lo_x, _, lo_z, hi_x, _, hi_z = arch.bounds()
    for z in range(lo_z, hi_z + 1):
        for y in range(1, 26):
            assert arch.state(0, y, z) == AIR
    assert arch.state(-12, 1, 0) != AIR and arch.state(12, 1, 0) != AIR
    assert arch.state(lo_x, 0, 0) is not None and arch.state(hi_x, 0, 0) is not None
    band_faces = []
    for x in (12, 14, 16):
        band_faces.append(max(z for z in range(lo_z, hi_z + 1) if arch.state(x, 3, z) not in (None, AIR)))
    assert band_faces[0] < band_faces[1] < band_faces[2]
    assert any('_stairs[' in state and 'half=top' in state for state in arch.palette.states)
    assert all(arch.state(*cell) == AIR for cell in arch.features[0]['cells'])


def test_window_uses_real_glass_hidden_in_deep_reveal():
    p = recessed_window(7, 19, 7)
    assert all(p.state(0, 6, z) == AIR for z in range(3, 8))
    assert 'glass_pane' in p.state(1, 6, 1)
    assert 'diorite_wall' in p.state(0, 6, 2)
    assert '_slab' in p.state(0, 0, 8)
    assert p.state(0, 6, 0) == AIR
    assert p.state(5, 6, 4) == 'minecraft:smooth_quartz'


def test_curved_and_straight_arcades_have_two_walkable_bays_and_rail():
    line = arcade_colonnade(3, 12, 15, 5, stories=2)
    for y in (4, 19):
        for z in range(-2, 3):
            assert line.state(6, y, z) == AIR
            assert line.state(18, y, z) == AIR
            assert line.state(12, y, z) == 'minecraft:smooth_quartz'
    assert all(line.state(x, 29, 0) not in (None, AIR) for x in range(37))
    curve = arcade_colonnade(4, 12, 15, 5, stories=2, radius=22)
    assert curve.state(0, 6, 22) == 'minecraft:smooth_quartz'
    assert curve.state(0, 8, 22) == 'minecraft:calcite'
    assert curve.state(6, 6, 21) == AIR
    assert curve.state(0, 8, 0) is None
    assert any(state.endswith('_wall') for state in curve.palette.states)


def test_spire_is_tapered_buttressed_and_caps_at_2031():
    tower = spire_tower(36, 107)
    assert tower.state(0, 106, 0) is not None
    assert tower.state(4, 106, 0) is None
    assert tower.state(16, 1, 0) is not None
    assert 'glass_pane' in ''.join(tower.palette.states)
    assert tower.bounds(solid=True)[0] < -18  # bearing buttress outside the main footprint
    a = Assembler()
    a.place(Prefab(tower), (0, MAX_Y - 106, 0), strategy='carve_air')
    assert a.patch.bounds(solid=True)[4] == MAX_Y


def test_rotunda_has_air_between_columns_and_closed_crown():
    d = rotunda_dome(13, 20, columns=12, dome_rise=9)
    assert d.state(12, 10, 0) == 'minecraft:smooth_quartz'
    assert d.state(12, 10, 3) is None
    assert d.state(0, 23, 0) is None
    assert d.state(0, 29, 0) is not None
    assert d.state(13, 22, 0) is None


@pytest.mark.parametrize('hipped', [False, True])
def test_roof_has_opposed_stairs_and_ridge(hipped):
    p = pitched_roof(13, 16, hipped=hipped)
    assert 'facing=east' in p.state(-1, 0, 7)
    assert 'facing=west' in p.state(13, 0, 7)
    assert 'facing=east' in p.state(0, 1, 7)
    if not hipped:
        assert 'slab[type=bottom' in p.state(6, 7, 7)


@pytest.mark.parametrize('reverse', [False, True])
def test_stairs_are_walkable_and_supported(reverse):
    terrain = TerrainField((-40, -2, -40, 40, 24, 40), seed=85)
    endpoints = ((-12, 27, 0), (12, 42, 0))
    p = grounded_stairway(*(endpoints[::-1] if reverse else endpoints), 7, terrain)
    path = p.features[0]['cells']
    assert path[0] == (endpoints[1] if reverse else endpoints[0])
    assert all(abs(a[1] - b[1]) <= 1 for a, b in zip(path, path[1:]))
    for x, y, z in path:
        for h in range(terrain.ground_at(x, z), y + 1):
            assert p.state(x, h, z) not in (None, AIR)
        assert 'facing=east' in p.state(x, y, z) or '_slab' in p.state(x, y, z)
        assert p.state(x, y + 1, z) is None and p.state(x, y + 2, z) is None


def test_foliage_and_falls_have_root_and_drop_geometry():
    grove = foliage_cluster(3, 12)
    assert grove.supports
    assert 'minecraft:spruce_leaves[persistent=true]' in grove.palette.states
    for (x, z), y in grove.supports.items():
        assert 'spruce_log' in grove.state(x, y, z)
    falls = waterfall(((0, 20, 0), (4, 12, 0), (7, 5, 0)), 3)
    assert falls.state(2, 20, 0) == 'minecraft:water[level=0]'
    assert all(falls.state(4, y, 0) == 'minecraft:water[level=8]' for y in range(13, 20))
    assert falls.state(7, 5, 0) == 'minecraft:water[level=8]'


def test_tall_tower_collars_and_curved_arcade_rails_connect_to_footings():
    for patch in (spire_tower(49, 287, stages=4), spire_tower(31, 177), spire_tower(29, 176),
                  arcade_colonnade(5, 14, 18, 8, stories=2, radius=56)):
        report = audit(patch, patch.bounds(solid=True), facade_span=None)
        assert report['passed'], report['errors']
        assert report['stats']['components'] == 1


def test_overlapping_canopies_keep_trunks_attached():
    grove = foliage_cluster(35, 26, radius=8, height=12)
    report = audit(grove, grove.bounds(solid=True), facade_span=None)
    assert report['passed'], report['errors']
