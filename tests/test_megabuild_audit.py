"""Phase 3 diagnostic fixtures for each defect and a clean negative control."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.audit import audit
from megabuild.geometry import VoxelPatch
from megabuild.grammar import arch_vault, grounded_stairway
from megabuild.prefab import Assembler, Prefab


def by_kind(result, name):
    return [item for item in result['errors'] + result['warnings'] if item['kind'] == name]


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
    assert stairs['voxel_count'] == 3
    assert stairs['first_cells'][-1] == [16, 9, 0]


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
