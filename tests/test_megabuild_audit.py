"""Phase 3 diagnostic fixtures for each defect and a clean negative control."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.audit import audit
from megabuild.anvil import AnvilWorld
from megabuild.geometry import VoxelPatch
from megabuild.grammar import arch_vault, grounded_stairway
from megabuild.prefab import Assembler, Prefab
from megabuild.terrain import TerrainField
from megabuild.world_store import LayerStore


def by_kind(result, name):
    return [item for item in result['errors'] + result['warnings'] if item['kind'] == name]


def test_audit_uses_union_of_terrain_masks_and_highest_ground():
    bounds = (0, 0, 0, 47, 30, 15)
    west = TerrainField((0, 0, 0, 15, 12, 15))
    higher = TerrainField((0, 4, 0, 15, 20, 15))
    east = TerrainField((32, 2, 0, 47, 12, 15))
    patch = VoxelPatch()
    patch.put(8, 3, 8, 'stone')
    patch.put(40, 4, 8, 'stone')
    patch.put(8, 25, 8, 'stone')
    for fields in ([east, higher, west], [west, higher, east]):
        errors = audit(patch, bounds, terrain=fields, facade_span=None)['errors']
        assert [(e['kind'], e['gap_to_ground']) for e in errors] == [
            ('floating_component', 24 - higher.ground_at(8, 8))]
    patch = VoxelPatch()
    patch.put(8, 0, 8, 'stone')
    assert audit(patch, bounds, terrain=[], facade_span=None)['passed']


@pytest.mark.parametrize('connectivity', [6, 26])
def test_floating_tower_crosses_chunk_and_section_boundaries(connectivity):
    p = VoxelPatch()
    p.paint((12, 0, 12, 24, 3, 24), 'stone')
    p.paint((14, 13, 14, 18, 21, 18), 'smooth_quartz')
    p.paint((15, 22, 15, 17, 29, 17), 'smooth_quartz')
    p.put(16, 5, 16, 'lantern[hanging=true]')
    result = audit(p, (0, 0, 0, 29, 32, 29), connectivity=connectivity, facade_span=None)
    towers = by_kind(result, 'floating_component')
    assert len(towers) == 1
    assert towers[0]['bbox'] == [14, 13, 14, 18, 29, 18]
    assert towers[0]['voxel_count'] == 225 + 72
    assert towers[0]['gap_to_ground'] == 9
    assert result['closeup_cameras'] == [towers[0]['closeup_camera']]


def test_diagonal_contact_across_three_section_axes():
    p = VoxelPatch()
    p.paint((15, 0, 15, 15, 15, 15), 'stone')
    p.put(16, 16, 16, 'stone')
    p.put(17, 17, 17, 'stone')
    bounds = (0, 0, 0, 31, 31, 31)
    assert len(by_kind(audit(p, bounds, connectivity=6, facade_span=None), 'floating_component')) == 2
    assert audit(p, bounds, connectivity=26, facade_span=None)['passed']


def test_exact_out_of_bounds_union_for_overlapping_spire_edits():
    p = VoxelPatch()
    p.put(0, 0, 0, 'stone')
    result = audit(p, (-20, 0, -20, 20, 2031, 20),
                   site=(-5, 0, -5, 5, 2031, 5), facade_span=None,
                   intents=((0, 2023, 0, 0, 2037, 0), (-1, 2036, 0, 1, 2036, 0),
                            (5, 10, 0, 7, 11, 0), (7, 11, 0, 7, 11, 0)))
    bounds = by_kind(result, 'out_of_bounds')
    assert [(x['bbox'], x['voxel_count']) for x in bounds] == [
        ([-1, 2032, 0, 1, 2037, 0], 8), ([6, 10, 0, 7, 11, 0], 4)]
    assert result['stats']['out_of_bounds'] == 12


def test_stored_outside_cells_form_exact_clusters():
    p = VoxelPatch()
    p.paint((15, 0, 0, 16, 0, 0), 'stone')
    p.put(22, 0, 3, 'stone')
    result = audit(p, (0, 0, 0, 30, 15, 20), site=(0, 0, 0, 14, 15, 20), facade_span=None)
    assert [(x['bbox'], x['voxel_count']) for x in by_kind(result, 'out_of_bounds')] == [
        ([15, 0, 0, 16, 0, 0], 2), ([22, 0, 3, 22, 0, 3], 1)]


def test_stair_reports_gap_blocked_headroom_and_missing_landing():
    p = grounded_stairway((0, 2, 0), (15, 9, 0), 5)
    p.put(2, 2 + round(7 * 2 / 15), 0, 'air')
    p.put(5, 2 + round(7 * 5 / 15) + 2, 0, 'stone')
    p.features[0]['landings'] = [(16, 9, 0)]
    report = audit(p, (-2, 1, -3, 17, 16, 3), facade_span=None, support_y=8)
    stairs, = by_kind(report, 'broken_stairway')
    obstruction, = by_kind(report, 'blocked_stairway')
    assert stairs['voxel_count'] == 2
    assert stairs['first_cells'][-1] == [16, 9, 0]
    assert obstruction['first_cells'] == [[5, 2 + round(7 * 5 / 15) + 2, 0]]


def test_stored_stair_checks_edge_at_fourth_block_and_keeps_rails(tmp_path):
    a = Assembler()
    stairs = grounded_stairway((0, 0, 0), (9, 4, 0), 8)
    a.place(Prefab(stairs), (16, 29, 16), turns=1, mirror='z', strategy='carve_air')
    feature, = a.patch.features
    edge, _ = feature['treads'][5]
    x, y, z = edge
    obstruction = (x, y + 4, z)
    a.patch.put(*obstruction, 'barrier')
    store = LayerStore(AnvilWorld(tmp_path))
    store.replace_layer('fixture', a.patch, a.patch.palette)
    store.commit()

    report = audit(tmp_path, (6, 28, 11, 26, 40, 30), support_y=34, facade_span=None,
                   features=[feature])
    blocked, = by_kind(report, 'blocked_stairway')
    assert blocked['first_cells'] == [list(obstruction)]
    assert blocked['block_counts'] == {'barrier': 1}
    assert not by_kind(report, 'broken_stairway')


def test_stair_checks_explicit_open_cut_above_minimum_headroom():
    p = grounded_stairway((0, 4, 0), (0, 4, 8), 7)
    p.features[0]['clearance_spans'] = [((4, 5, 5), (4, 19, 5))]
    p.put(4, 17, 5, 'grass_block')
    report = audit(p, (-5, 3, 0, 5, 21, 8), support_y=18, facade_span=None)
    hit, = by_kind(report, 'blocked_stairway')
    assert hit['bbox'] == [4, 17, 5, 4, 17, 5]
    assert hit['block_counts'] == {'grass_block': 1}


def test_legacy_centerline_alone_cannot_pass_stair_check():
    p = grounded_stairway((0, 2, 0), (5, 3, 0), 7)
    del p.features[0]['treads']
    report = audit(p, (-1, 1, -4, 6, 9, 4), support_y=3, facade_span=None)
    assert not report['passed']
    assert len(by_kind(report, 'incomplete_stairway_clearance')) == 1


def test_arch_checks_unsampled_aperture_voxel_after_asset_rotation():
    a = Assembler()
    shape = arch_vault(39, 42, 14, 5, gothic=True)
    a.place(Prefab(shape), (0, 0, 0), turns=1, strategy='carve_air')
    p = a.patch
    report = audit(p, (-10, 0, -40, 10, 70, 40), facade_span=None)
    assert report['passed']
    p.put(0, 4, 0, 'stone')
    report = audit(p, (-10, 0, -40, 10, 70, 40), facade_span=None)
    arch, = by_kind(report, 'blocked_arch')
    assert arch['bbox'] == [0, 4, 0, 0, 4, 0]


def test_stored_arch_clearance_and_occupied_bounds_include_section_edges(tmp_path):
    p = VoxelPatch()
    p.put(15, 31, 16, 'stone')
    p.put(15, 32, 16, 'water')
    p.put(15, 34, 16, 'cave_air')
    p.put(16, 32, 16, 'stone')
    world = AnvilWorld(tmp_path)
    store = LayerStore(world)
    store.replace_layer('fixture', p, p.palette)
    store.commit()
    report = audit(tmp_path, (0, 0, 0, 31, 47, 31), facade_span=None, support_y=32, features=[
        {'kind': 'arch', 'cells': [], 'clearance_spans': [((15, 31, 16), (15, 34, 16))]}])
    blocked, = by_kind(report, 'blocked_arch')
    assert blocked['first_cells'] == [[15, 31, 16], [15, 32, 16]]
    assert report['stats']['non_air_voxels'] == 3
    assert report['stats']['occupied_chunks'] == 2
    assert report['stats']['occupied_bounds'] == (15, 31, 16, 16, 32, 16)


def test_arch_includes_outer_portal_at_both_ends_and_full_height(tmp_path):
    p = arch_vault(21, 18, 12, 7, rings=3)
    obstructions = [(0, 29, -6), (9, 15, 6)]
    for point in obstructions:
        p.put(*point, 'coarse_dirt')
    store = LayerStore(AnvilWorld(tmp_path))
    store.replace_layer('fixture', p, p.palette)
    store.commit()

    report = audit(tmp_path, p.bounds(), support_y=31, facade_span=None, features=p.features)
    hit, = by_kind(report, 'blocked_arch')
    assert hit['first_cells'] == [list(point) for point in obstructions]
    assert hit['block_counts'] == {'coarse_dirt': 2}


def test_surface_coverage_counts_occlusion_and_locates_exposed_terrain():
    p = VoxelPatch()
    p.paint((0, 0, 0, 15, 0, 15), 'stone')
    p.paint((8, 0, 8, 11, 0, 15), 'basalt[axis=y]')
    p.paint((12, 0, 8, 15, 0, 15), 'smooth_basalt')
    p.paint((0, 1, 0, 3, 1, 3), 'smooth_sandstone')
    p.put(5, 1, 3, 'spruce_leaves')
    report = audit(p, (0, 0, 0, 15, 2, 15), facade_span=4)
    top = report['coverage']['top']
    assert top['visible_cells'] == 256
    assert top['counts'] == {'building': 16, 'bare_terrain': 239, 'vegetation': 1, 'water': 0, 'other': 0}
    assert top['building_share'] == 16 / 256
    assert top['bare_terrain_share'] == 239 / 256
    assert report['coverage']['south']['counts']['building'] == 4
    exposed = by_kind(report, 'exposed_terrain')
    assert any(item['view'] == 'top' and item['bbox'] == [8, 0, 8, 15, 0, 15] for item in exposed)


def test_rear_blank_facade_and_striped_facade_are_located():
    p = VoxelPatch()
    p.paint((0, 0, -8, 39, 39, -8), 'smooth_quartz')
    for x in range(0, 40, 3):
        p.paint((x, 0, -7, x, 39, -7), 'quartz_bricks')
    report = audit(p, (0, 0, -10, 39, 40, 2), facade_span=12)
    assert {w['view'] for w in by_kind(report, 'blank_facade')} == {'north'}
    assert {w['view'] for w in by_kind(report, 'barcode_facade')} == {'south'}
    assert report['passed']


def test_compliant_structure_has_no_errors_or_warnings():
    p = VoxelPatch()
    p.paint((-2, 0, -2, 24, 0, 2), 'stone')
    for x in range(0, 24, 6):
        p.paint((x, 1, -1, x + 1, 8, 1), 'smooth_quartz')
    p.paint((0, 8, -1, 20, 8, 1), 'smooth_quartz')
    report = audit(p, (-2, 0, -2, 24, 20, 2), facade_span=8)
    assert report['passed'] and report['errors'] == report['warnings'] == []
    assert report['stats']['components'] == 1
