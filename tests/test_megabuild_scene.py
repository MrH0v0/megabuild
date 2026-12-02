"""Scene locks, revisioned ownership, route joins and diagnostic views."""

import numpy as np
from PIL import Image
import pytest

from megabuild import blockout, mcp_server
from megabuild.geometry import VoxelPatch
from megabuild.scene import SceneNode, resolve_column_owners


def stage(site, layer, patch, nodes=()):
    return mcp_server._store(site).commit_site(
        site / 'site.json',
        mcp_server._json,
        name=layer,
        sections=patch,
        palette=patch.palette,
        terrain=None,
        features=[],
        rollback=None,
        nodes=nodes,
    )


def test_split_node_record_preserves_legacy_keys_and_json_round_trip():
    bounds = [0, 0, 0, 4, 6, 5]
    legacy = dict(id='west', layer='walls', kind='wall', bbox=bounds, parent='old-group')
    assert SceneNode(**legacy).record(bounds) == dict(
        legacy, protection='writable', land_use='', ports={}, meta={}, allowed_carvers=[], clearances=[])
    split = dict(legacy, parent_id='hall', column_owner='west',
                 shared_columns=[[2, 3], [2, 0, 2, 1], [4, 0, 4, 4, 3, 5]])
    recorded = SceneNode(**split).record(bounds)
    assert all(recorded[k] == value for k, value in split.items())
    assert SceneNode(**recorded).record(bounds) == recorded


@pytest.mark.parametrize('params', [
    dict(parent_id='part'), dict(parent_id=' '), dict(parent_id=5), dict(column_owner=False),
    dict(shared_columns='1,2'), dict(shared_columns=[[True, 2]]), dict(shared_columns=[[2, 0, 1]]),
    dict(shared_columns=[[2, 2, 1, 3]]), dict(shared_columns=[[0, 0, 4, 5]]),
    dict(shared_columns=[[1, 1, 2, 1, 0, 3]]), dict(shared_columns=[[0, -1, 0, 2, 3, 3]]),
])
def test_invalid_split_declarations(params):
    bounds = [0, 0, 0, 4, 4, 4]
    with pytest.raises(ValueError):
        SceneNode('part', 'wall', 'test', bounds, **params).record(bounds)


def test_shared_column_resolution_and_writes_ignore_part_order():
    bounds = [0, 0, 0, 4, 4, 3]
    west = dict(id='west', kind='park', bbox=[0, 0, 0, 2, 4, 3], shared_columns=[[2, 0, 2, 2]])
    east = dict(id='east', kind='building', bbox=[2, 0, 0, 4, 4, 3],
                shared_columns=[[2, 0], [2, 1, 1, 2, 3, 2]], column_owner='west')
    owners = resolve_column_owners([west, SceneNode(**east, layer='test')])
    assert owners == {(2, z): 'west' for z in range(3)}
    assert owners.is_read_only('east', 2, 1) and not owners.is_read_only('west', 2, 1)
    assert not owners.is_read_only('east', 2, 3)
    for parts in ([west, east], [east, west]):
        patch, _ = blockout.build(parts, bounds)
        assert patch.state(2, 3, 1) == 'minecraft:lime_concrete'
        assert patch.state(3, 3, 1) == 'minecraft:white_concrete'
    with pytest.raises(ValueError, match='Conflicting column_owner'):
        resolve_column_owners([west, dict(east, column_owner='east')])


def test_column_claims_checked_across_active_layers(worksite):
    patch = VoxelPatch()
    patch.put(0, 0, 0, 'stone')
    record = dict(id='pier', kind='wall', bbox=[0, 0, 0, 0, 2, 0], shared_columns=[[0, 0]])
    stage(worksite, 'west', patch, [record])
    with pytest.raises(ValueError, match='Conflicting column_owner'):
        stage(worksite, 'east', patch, [dict(record, id='other')])
    assert [n['id'] for n in mcp_server.MegaBuild().scene(worksite.name, 'list')['nodes']] == ['pier']


def test_protected_carve_and_overwrite_survive_rejection(worksite):
    wall = VoxelPatch()
    wall.paint((0, 0, 0, 2, 3, 0), 'stone')
    node = dict(
        id='wall',
        kind='wall',
        protection='carve_only_registered',
        layer='a',
        bbox=[0, 0, 0, 2, 3, 0],
        allowed_carvers=['door'],
    )
    original = stage(worksite, 'a', wall, [node])
    api = mcp_server.MegaBuild()
    tool = lambda op, **kw: api.scene(worksite.name, op, **kw)
    cut = VoxelPatch()
    for material, reason in [('air', 'unauthorized_carve'), ('gold_block', 'unauthorized_overwrite')]:
        cut.put(1, 1, 0, material)
        with pytest.raises(ValueError, match=reason):
            stage(worksite, 'z', cut)
    cut.put(1, 1, 0, 'air')
    stage(worksite, 'door', cut)
    assert tool('check_overlaps')['registered_carve'] == 1
    api.layer_commit(worksite.name, layer='a', drop=True)
    assert tool('list')['nodes'] == []
    api.layer_commit(worksite.name, layer='a', rollback=original['layer_version'])
    assert tool('list', kind='wall')['nodes'][0]['id'] == 'wall'


def test_routes_and_equal_area_planning(worksite):
    p = VoxelPatch()
    p.paint((0, 0, 0, 3, 0, 0), 'stone')
    p.paint((4, 2, 0, 7, 2, 0), 'stone')
    node = dict(
        id='span',
        layer='roads',
        kind='bridge',
        bbox=[0, 0, 0, 7, 2, 0],
        land_use='roof',
        ports={'end': dict(xyz=[7, 2, 0], facing='east', width=1, kind='walk')},
    )
    stage(worksite, 'roads', p, [node])
    api = mcp_server.MegaBuild()
    report = api.audit(worksite.name, facade_span=None)
    assert {'unregistered_barrier', 'bridge_unlanded'} <= {f['kind'] for f in report['errors']}
    shares = report['land_use_summary']
    api.scene(worksite.name, 'upsert', node=dict(node, land_use='garden'))
    after = api.audit(worksite.name, facade_span=None)['land_use_summary']
    assert after['roof_share'] == 0 < shares['roof_share']
    assert after['public_realm_share'] == shares['roof_share']


def test_stair_end_gap_and_height():
    from megabuild.audit import audit

    for start, level in [(3, 0), (2, 2)]:
        patch = VoxelPatch()
        for x0, y in [(0, 0), (start, level)]:
            cells = [(x0, y, 0), (x0 + 1, y, 0)]
            patch.paint((x0, -1, 0, x0 + 1, y, 0), 'stone')
            patch.features.append(dict(kind='stairs', cells=cells, treads=[(p, p) for p in cells]))
        result = audit(patch, (0, -1, 0, 4, 5, 0), facade_span=None)
        assert any(e['kind'] == 'stair_join_mismatch' for e in result['errors'])


def test_stair_join_mismatch_points_to_nearest_walkable_level():
    from megabuild.audit import audit

    patch = VoxelPatch()
    treads = [(0, 9, 0), (1, 10, 0)]
    landings = [(2, 0, 0), (2, 12, 0), (2, 20, 0)]
    for x, y, z in treads + landings:
        patch.paint((x, y - 1, z, x, y, z), 'stone')
    patch.features.append(dict(kind='stairs', cells=treads, treads=[(p, p) for p in treads]))

    result = audit(patch, (0, -1, 0, 2, 24, 0), walk_mask=landings, facade_span=None)
    mismatches = [f for f in result['errors'] if f['kind'] == 'stair_join_mismatch']
    assert [f['samples'] for f in mismatches] == [[(1, 10, 0), (2, 12, 0)]]


@pytest.mark.parametrize(
    'view,mode',
    [('section_x', 'semantic'), ('section_y', 'material'), ('section_z', 'material'), ('plan', 'diff')],
)
def test_diagnostic_views_show_edits(worksite, view, mode):
    patch = VoxelPatch()
    patch.paint((0, 0, 0, 2, 3, 2), 'stone')
    stage(worksite, 'walls', patch)
    api = mcp_server.MegaBuild()
    _, path = api.render(
        worksite.name,
        name='diagnostic',
        view=view,
        mode=mode,
        slice_at=1,
        width=100,
        height=80,
        quality='preview',
    )
    colors = np.unique(np.asarray(Image.open(path)).reshape(-1, 3), axis=0)
    assert len(colors) >= 2
    if mode == 'diff':
        assert any(g > 1.5 * r and g > 1.5 * b for r, g, b in colors.astype(float))


def test_framing_fits_all_tower_corners_and_rejects_camera_inside_wall(worksite):
    from itertools import product
    from megabuild.views import auto_frame
    from megabuild.renderer import _camera

    box = [-2, 0, -2, 2, 150, 2]
    for width, height in [(240, 120), (90, 160)]:
        camera = auto_frame(box, width, height, 41, 17, 0.12, 43)
        eye, forward, right, up, spread, _ = _camera(camera)
        points = np.array(list(product((-2, 3), (0, 151), (-2, 3)))) - eye
        depth = points @ forward
        assert min(depth) > 0
        assert max(abs(points @ right / depth / spread)) <= 0.76
        assert max(abs(points @ up / depth / spread * width / height)) <= 0.76
    patch = VoxelPatch()
    patch.paint((0, 0, 0, 2, 3, 2), 'stone')
    stage(worksite, 'wall', patch)
    api = mcp_server.MegaBuild()
    with pytest.raises(ValueError, match='blocked at'):
        api.render(
            worksite.name, name='blocked', camera=dict(eye=[1, 1, 1], target=[3, 1, 1]), quality='preview'
        )
    report, _ = api.render(worksite.name, name='tower', frame_target=[0, 0, 0, 2, 3, 2], quality='preview')
    assert report['pixels'] == (480, 270)


def test_diff_against_older_revision_cancels_reverted_edits(worksite):
    api = mcp_server.MegaBuild()
    empty = api.layer_commit(worksite.name)['world_revision']
    patch = VoxelPatch()
    patch.put(0, 0, 0, 'stone')
    stage(worksite, 'a', patch)
    api.layer_commit(worksite.name, layer='a', drop=True)
    _, image = api.render(
        worksite.name, name='compare', view='plan', mode='diff', revision=empty, quality='preview'
    )
    assert len(Image.open(image).getcolors()) == 1


def test_bridge_without_ports_and_disconnected_declared_link(worksite):
    patch = VoxelPatch()
    patch.paint((0, 1, 0, 2, 1, 0), 'stone')
    patch.paint((5, 1, 0, 7, 1, 0), 'stone')
    stage(
        worksite,
        'roads',
        patch,
        [
            dict(id='bridge', kind='bridge', bbox=[0, 1, 0, 2, 1, 0]),
            dict(
                id='a',
                kind='plaza',
                bbox=[0, 1, 0, 2, 1, 0],
                ports={'exit': dict(xyz=[0, 1, 0], connects_to='b.entry')},
            ),
            dict(id='b', kind='plaza', bbox=[5, 1, 0, 7, 1, 0], ports={'entry': dict(xyz=[7, 1, 0])}),
        ],
    )
    report = mcp_server.MegaBuild().audit(worksite.name, facade_span=None)
    assert any(f['kind'] == 'bridge_unlanded' for f in report['errors'])
    gap = next(f for f in report['errors'] if f['kind'] == 'disconnected_ports')
    assert gap['bbox'] == [2, 1, 0, 5, 1, 0]


def test_bare_land_excludes_empty_columns_and_assigned_gardens(worksite):
    patch = VoxelPatch()
    patch.paint((0, 0, 0, 3, 0, 0), 'stone')
    stage(
        worksite,
        'land',
        patch,
        [dict(id='garden', kind='garden', bbox=[0, 0, 0, 1, 0, 0], land_use='garden')],
    )
    report = mcp_server.MegaBuild().audit(worksite.name, facade_span=None)['land_use_summary']
    assert report['bare_terrain_share'] == 2 / report['area']
    assert report['functional_coverage_share'] == 2 / report['area']


@pytest.mark.parametrize('exception', [{'allowed_carvers': ['door']}, {'clearances': [[0, 0, 0, 1, 2, 0]]}])
def test_locked_node_rejects_carve_exceptions(worksite, exception):
    wall = VoxelPatch()
    wall.put(1, 1, 0, 'stone')
    node = dict(id='wall', kind='wall', protection='locked', bbox=[0, 0, 0, 1, 2, 0], **exception)
    stage(worksite, 'a', wall, [node])
    api = mcp_server.MegaBuild()
    voxels = {'blocks': [[1, 1, 0, 'air']]}
    preview = api.scene(worksite.name, 'check_overlaps', layer='door', voxels=voxels)
    assert [event['kind'] for event in preview['events']] == ['unauthorized_carve']
    cut = VoxelPatch()
    cut.put(1, 1, 0, 'air')
    with pytest.raises(ValueError, match='unauthorized_carve'):
        stage(worksite, 'door', cut)
    assert api.probe(worksite.name, 'column', x=1, z=0)['top_state'] == 'minecraft:stone'


@pytest.mark.parametrize('prefab_ports', [{}, {'join': [0, 0, 0], 'exit': [1, 0, 0]}])
def test_placement_merges_declared_world_ports(worksite, prefab_ports):
    api = mcp_server.MegaBuild()
    recipe = {'voxels': {'blocks': [[0, 0, 0, 'stone'], [1, 0, 0, 'stone']]}}
    api.save_prefab(worksite.name, 'span', recipe, ports=prefab_ports)
    api.inspect_prefab(worksite.name, 'span', size=160)
    api.inspect_prefab(worksite.name, 'span', accept=True)
    manual = {'xyz': [5, 3, 2], 'facing': 'east', 'width': 2}
    join = {'xyz': [4, 3, 2], 'kind': 'walk'}
    node = dict(id='span', kind='bridge', bbox=[2, 3, 2, 5, 3, 2], ports={'manual': manual, 'join': join})
    placement = dict(name='span', at=[2, 3, 2], grounded=False, node=node)
    api.layer_commit(worksite.name, layer='bridges', placements=[placement])
    ports = api.scene(worksite.name, 'list')['nodes'][0]['ports']
    expected = {'manual': manual, 'join': join}
    if prefab_ports:
        expected.update(join={'xyz': [2, 3, 2], 'kind': 'walk'}, exit={'xyz': [3, 3, 2]})
    assert ports == expected
    assert node['ports'] == {'manual': manual, 'join': {'xyz': [4, 3, 2], 'kind': 'walk'}}


def test_semantic_plan_marks_disconnected_ports(worksite):
    from megabuild.views import diagnostic

    image = diagnostic(worksite / 'server/world', None, (), (0, 0, 0, 7, 2, 7), 'plan', 'semantic',
                       (80, 80), None, 1, None, [dict(kind='disconnected_ports', bbox=[2, 1, 3, 5, 1, 3])])
    assert image.getpixel((25, 35)) == (255, 125, 28)
