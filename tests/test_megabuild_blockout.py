import math
from types import SimpleNamespace

import numpy as np
import pytest

from megabuild import mcp_server
from megabuild.audit import audit
from megabuild.geometry import VoxelPatch
from megabuild.prefab import Assembler
from megabuild.terrain import ContourBench, ground_skirt
from megabuild.urban import PolarPlan


def test_blockout_drop_removes_nodes_and_preview(worksite):
    api = mcp_server.MegaBuild()
    blocks = [
        dict(id='court', kind='water_court', bbox=[0, 0, 0, 4, 0, 4]),
        dict(id='hall', kind='building', bbox=[6, 0, 0, 9, 5, 3]),
    ]
    api.layer_commit(worksite.name, blockout=blocks)
    assert api.probe(worksite.name, 'column', x=0, z=0)['top_state'] == 'minecraft:light_blue_concrete'
    assert len(api.scene(worksite.name, 'list')['nodes']) == 2
    api.layer_commit(worksite.name, layer='05_blockout', drop=True)
    assert api.scene(worksite.name, 'list')['nodes'] == []
    assert api.probe(worksite.name, 'column', x=6, z=0)['top_y'] is None


def test_shared_contour_and_public_zones():
    plan = PolarPlan(
        (0, 0),
        (10, 40),
        (0, math.pi),
        scale=(1, 0.75),
        ring_width=2,
        radial_width=2,
        taper=0.2,
        shoulder=0.15,
        zoning={(0, 0): 'park', (0, 1): 'water_court'},
    )
    bench = ContourBench(0, 0, 20, 40, 30, 16, taper=0.2, shoulder=0.15)
    for radians in np.linspace(0, 2 * math.pi, 90):
        x, z = plan.point(40, radians)
        assert abs(bench.inset(round(x), round(z))) <= 1
    raster = plan.raster(*np.ogrid[-40:41, -30:31])
    assert not raster.perimeter_wings(3).building.any()
    assert raster.zone_areas()['park'] and raster.zone_areas()['water_court']


def test_strict_foundations_and_stacked_stair_cuts():
    patch = VoxelPatch()
    patch.put(0, 12, 0, 'oak_log')
    ground = SimpleNamespace(ground_at=lambda x, z: 0)
    assert ground_skirt(patch, ground).skirt_report['skipped_columns'] == 1
    skirt = ground_skirt(patch, ground, strict=True)
    assert all(skirt.state(0, y, 0) for y in range(12))
    assembly = Assembler(SimpleNamespace(ground_at=lambda x, z: 35))
    assembly.cut_stairway((0, 22, 0), (8, 24, 0), 5)
    assembly.cut_stairway((0, 10, 0), (8, 12, 0), 5)
    assert assembly.patch.state(4, 23, 0) not in (None, 'minecraft:air')
    assert assembly.patch.features[-1]['capped_columns'] > 0
    report = audit(assembly.patch, assembly.patch.bounds(), facade_span=None)
    assert report['stats']['blocked_stairway'] == report['stats']['broken_stairway'] == 0


@pytest.mark.parametrize(
    'name,params',
    [
        ('water_court', dict(radius_x=7, radius_z=6, rim_height=2, fountain_height=4)),
        ('garden_pergola', dict(width=11, depth=9, height=7)),
        ('arcade_hall', dict(width=17, depth=13, stories=2)),
    ],
)
def test_new_public_primitives(name, params):
    patch = mcp_server.PRIMITIVES[name](**params)
    assert patch.supports and audit(patch, patch.bounds(solid=True), facade_span=None)['passed']


@pytest.mark.parametrize('upper_first', [True, False])
@pytest.mark.parametrize('grade', [0, 35])
def test_stacked_walkable_decks_built_in_either_order(upper_first, grade):
    assembly = Assembler(SimpleNamespace(ground_at=lambda x, z: grade))
    flights = [((0, 10, 0), (8, 12, 0)), ((0, 22, 0), (8, 24, 0))]
    for start, end in reversed(flights) if upper_first else flights:
        assembly.cut_stairway(start, end, 5)
    report = audit(assembly.patch, assembly.patch.bounds(), facade_span=None)
    assert report['stats']['blocked_stairway'] == report['stats']['broken_stairway'] == 0
    assert assembly.patch.state(4, 11, 0).split('[')[0] in (
        'minecraft:smooth_quartz_slab',
        'minecraft:smooth_quartz_stairs',
    )


@pytest.mark.parametrize('params', [
    {'shoulder': -0.1}, {'taper': 0.2, 'shoulder': -0.51}, {'taper': 0.2, 'shoulder': 0.51},
    {'blend_width': 0.2, 'shoulder': -0.51}, {'blend_width': 0.2, 'shoulder': 0.51},
])
def test_terrace_rejects_invalid_shoulders(params):
    from megabuild.terrain import Terrace

    with pytest.raises(ValueError, match='shoulder'):
        Terrace(0, 0, 10, 8, 8, **params)


def test_terrace_preserves_legacy_blend_and_signed_contour_edges():
    from megabuild.terrain import Terrace

    assert Terrace(0, 0, 10, 8, 8, shoulder=0.75).blend == 0.75
    for shoulder in (-0.5, 0.5):
        assert Terrace(0, 0, 10, 8, 8, shoulder=shoulder, blend_width=0.25).blend == 0.25


@pytest.mark.parametrize('limit,grade,expected_top', [(19, 22, 19), (25, 17, 17)])
def test_stair_explicit_ceiling_respects_limit_and_grade(limit, grade, expected_top):
    from megabuild.terrain import cut_stair_clearance

    patch = VoxelPatch()
    terrain = SimpleNamespace(ground_at=lambda x, z: grade)
    cells = [(0, 10, 0), (1, 10, 0)]
    feature = dict(cells=cells, treads=[(p, p) for p in cells])
    cut_stair_clearance(patch, terrain, feature, ceiling_clamp=limit)
    assert patch.state(0, expected_top, 0) == 'minecraft:air'
    assert patch.state(0, expected_top + 1, 0) is None


def test_stair_preserves_one_local_roof_in_multi_terrace_site():
    from megabuild.terrain import Terrace, cut_stair_clearance

    patch = VoxelPatch()
    terraces = [Terrace(0, 0, 13, 8, 8), Terrace(100, 100, 6, 8, 8)]
    terrain = SimpleNamespace(ground_at=lambda x, z: 25, terraces=terraces)
    cells = [(0, 10, 0), (1, 10, 0)]
    feature = dict(cells=cells, treads=[(p, p) for p in cells])
    cut_stair_clearance(patch, terrain, feature, ceiling_clamp=20)
    assert patch.state(0, 11, 0) == 'minecraft:air'
    assert patch.state(0, 12, 0) is None
    assert feature['capped_columns'] > 0
