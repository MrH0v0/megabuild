from copy import deepcopy
import math
from types import SimpleNamespace

import numpy as np
import pytest

from megabuild import blockout, mcp_server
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


SITE = [-8, 0, -8, 16, 20, 16]


@pytest.mark.parametrize('kind', ['wall_band', 'polyline_wall'])
def test_bent_wall_changes_direction_and_elevation(kind):
    shape = dict(type=kind, points=[[0, 1], [5, 1], [5, 6]], thickness=2,
                 segment_elevations=[[1, 3], [2, 5]])
    record = dict(id='wall', kind='building', bbox=[-1, 0, 0, 7, 7, 7], shape=shape)
    patch, _ = blockout.build([record], SITE)
    for x in range(6):
        assert patch.state(x, 2, 1) == 'minecraft:white_concrete'
    for z in range(1, 7):
        assert patch.state(5, 2, z) == 'minecraft:white_concrete'
    assert sum(patch.state(2, 1, z) is not None for z in range(8)) == 2
    assert patch.state(2, 4, 1) is None and patch.state(5, 1, 4) is None
    assert patch.state(5, 5, 4) and patch.state(2, 2, 4) is None


@pytest.mark.parametrize('end', [(-5, 5), (6, 6), (1, -7)])
def test_single_block_oblique_wall_is_face_connected(end):
    box = [-8, 0, -8, 8, 3, 8]
    shape = dict(type='polyline_wall', control_points=[[0, 0], end], bottom_y=1, top_y=2)
    patch, _ = blockout.build([dict(id='wall', kind='wall', bbox=box, shape=shape)], SITE)
    remaining = [(0, 0)]
    visited = set()
    while remaining:
        x, z = remaining.pop()
        if (x, z) not in visited and patch.state(x, 1, z):
            visited.add((x, z))
            remaining.extend([(x - 1, z), (x + 1, z), (x, z - 1), (x, z + 1)])
    assert end in visited
    assert patch.state(0, 0, 0) is None and patch.state(0, 2, 0)


@pytest.mark.parametrize('kind,dome', [('dome', 3), ('cylinder', 0)])
def test_round_white_mass(kind, dome):
    shape = dict(type=kind, center=[1, -1], radius=3, base_y=2, cylinder_height=4, dome_height=dome)
    record = dict(id='tower', kind='building', bbox=[-2, 2, -4, 4, 10, 2], meta={'blockout_shape': shape})
    patch, _ = blockout.build([record], SITE)
    assert patch.state(4, 2, -1) and patch.state(4, 5, -1)
    assert patch.state(4, 5, 2) is None and patch.state(1, 1, -1) is None
    assert patch.state(1, 5 + dome, -1) and patch.state(1, 6 + dome, -1) is None
    assert patch.state(4, 6, -1) is None


@pytest.mark.parametrize('kind,axis', [('arch_void', 'z'), ('negative_space', 'x')])
def test_arch_carves_air_through_solid_mass(kind, axis):
    wall = dict(id='hall', kind='building', bbox=[-3, 0, -3, 3, 6, 3])
    door = dict(wall, id='door', shape=dict(type=kind, axis=axis, span=5, spring_y=2, crown_y=5))
    patch, _ = blockout.build([wall, door], SITE)
    def state(across, y, depth):
        return patch.state(across, y, depth) if axis == 'z' else patch.state(depth, y, across)
    for depth in range(-3, 4):
        assert state(0, 5, depth) == state(2, 2, depth) == 'minecraft:air'
        assert state(2, 5, depth) == state(3, 1, depth) == state(0, 6, depth) == 'minecraft:white_concrete'


def test_parametric_shapes_persist_and_project_the_same_edges(worksite):
    records = [
        dict(id='hall', kind='building', bbox=[-3, 0, -1, 3, 6, 1]),
        dict(id='door', kind='building', bbox=[-2, 0, -1, 2, 4, 1], meta={'label': 'entry'},
             shape=dict(type='arch_void', axis='z', span=5, spring_y=1, crown_y=4)),
        dict(id='turret', kind='roof', bbox=[5, 1, 1, 11, 6, 7],
             meta={'blockout_shape': dict(type='dome', center=[8, 4], radius=3, cylinder_height=3, dome_height=3)}),
        dict(id='wall', kind='building', bbox=[-5, 0, 7, 3, 3, 12],
             shape=dict(type='wall_band', points=[[-4, 8], [1, 9], [2, 11]], thickness=1)),
    ]
    original = deepcopy(records)
    api = mcp_server.MegaBuild()
    api.layer_commit(worksite.name, blockout=records)
    saved = api.scene(worksite.name, 'list')['nodes']
    assert records == original
    assert all('shape' not in n for n in saved)
    door = next(n for n in saved if n['id'] == 'door')
    assert door['meta'] == {'label': 'entry', 'blockout_shape': records[1]['shape']}
    def column(x, z):
        return api.probe(worksite.name, 'column', x=x, z=z)
    assert column(0, 0)['runs'][:2] == [[0, 4, 'minecraft:air'], [5, 6, 'minecraft:white_concrete']]
    assert column(8, 4)['top_y'] == 6 and column(11, 7)['top_y'] is None
    assert column(1, 9)['top_y'] == 3 and column(-4, 11)['top_y'] is None
    edges = blockout.extract_blockout_wireframe(records)
    assert edges == blockout.extract_blockout_wireframe(saved + saved)
    assert len(edges) == len(set(edges)) and all(a < b for a, b in edges)
    box, arch, dome, wall = (blockout.extract_blockout_wireframe([r]) for r in records)
    assert len(box) == 12 and ((-3, 0, -1), (-3, 7, -1)) in box
    assert ((0.5, 5, -1), (0.5, 5, 2)) in arch
    assert (8.5, 7, 4.5) in {p for edge in dome for p in edge}
    assert any(a[0] != b[0] and a[2] != b[2] for a, b in wall)
    assert all(len(outline) < 80 for outline in (arch, dome, wall))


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
