"""V3.0 construction workflows through the registered offline MCP tool."""

import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from mcp_minecraft import mcp_server as rpc
from megabuild import blockout, mcp_server, wireframe
from megabuild.anvil import GeometryReader
from megabuild.part_kit import PartKit


@pytest.fixture
def client(worksite, monkeypatch):
    api = mcp_server.MegaBuild()
    monkeypatch.setattr(mcp_server, 'MegaBuild', lambda: api)
    monkeypatch.setattr(rpc, 'TOOLS', {})
    monkeypatch.setattr(rpc, 'SERVER_INFO', {})
    monkeypatch.setattr(rpc, 'INSTRUCTIONS', '')
    monkeypatch.setattr(rpc, 'main', lambda: None)
    mcp_server.main()

    def call(op, **kwargs):
        request = dict(method='tools/call', params=dict(name='mega_scene',
                       arguments=dict(world_id=worksite.name, op=op, **kwargs)))
        answer = rpc.handle(json.loads(json.dumps(request, allow_nan=False)))
        assert not answer['isError'], answer
        return json.loads(answer['content'][0]['text'])

    return api, call


def test_scene_schema_and_calibration(client, worksite):
    api, call = client
    listing = rpc.handle(dict(method='tools/list'))['tools']
    assert len(listing) == 11
    schema = next(tool['inputSchema'] for tool in listing if tool['name'] == 'mega_scene')
    assert set(schema['required']) == {'world_id', 'op'} and not schema['additionalProperties']
    assert {'spec', 'world_anchors', 'holdouts', 'name', 'id', 'halo', 'road_surfaces', 'kit',
            'voxels', 'foundation', 'dry_run'} <= schema['properties'].keys()

    records = [
        dict(id='tower', kind='tower', bbox=[-4, 0, 8, 0, 5, 12],
             shape=dict(type='dome', radius=2, cylinder_height=4, dome_height=2)),
        dict(id='wall', kind='wall', bbox=[-4, 0, -7, 6, 5, -4],
             shape=dict(type='wall_band', points=[[-4, -7], [1, -7], [6, -4]])),
        dict(id='hall', kind='hall', bbox=[-2, 0, 0, 2, 5, 1]),
        dict(id='arch', kind='arch', bbox=[-2, 0, 0, 1, 4, 1],
             shape=dict(type='arch_void', axis='z', span=4, spring_y=2, crown_y=4)),
    ]
    revision = api.layer_commit(worksite.name, blockout=records)['world_revision']
    # 200px wide at 90 degrees gives a focal length of 100px. The arch is 20 blocks away.
    anchors = dict(left=[-2, 3, 0], right=[2, 3, 0], near_top=[-2, 6, 10], near_base=[-2, 0, 10],
                   far_top=[1, 6, -7], far_base=[1, 0, -7])
    marks = dict(left=[89.5, 59.5], right=[109.5, 59.5], near_top=[79.5, 29.5],
                 near_base=[79.5, 89.5], far_top=[103, 48], far_base=[103, 71])
    spec = dict(projection='perspective', camera=dict(eye=[0, 3, 20], target=[0, 3, 0], fov=90),
                viewport=[200, 120], anchors=marks,
                known_spans=dict(arch=dict(anchors=['left', 'right'], world_blocks=4, reference_px=20)))
    side = dict(projection='ortho', camera=dict(eye=[20, 3, 0], target=[0, 3, 0]), ortho_width=40,
                viewport=[200, 120], depth_intervals=dict(near_top=dict(axis='z', min=9, max=11)))
    for world in (None, {'left': anchors['left']}, anchors):
        result = call('calibrate_wireframe', spec=spec, world_anchors=world, holdouts={'side': side})
        main = result['main']
        rows = {r['anchor_id']: r for r in main['anchors']}
        assert list(rows) == list(marks) and main['world_revision'] == revision
        assert main['unprojectable'] == len(marks) - len(world or {})
        assert rows['left']['px_error'] == (None if world is None else 0)
        assert result['within_depth_intervals'] is (True if world is anchors else None)
        path = Path(result['image'])
        with Image.open(path) as image:
            assert image.format == 'PNG' and image.size == (200, 120)
            # Compare the delivered pixels to the persisted shapes' actual curves and the hall box.
            edges = [wireframe.Segment(n['kind'], a, b) for n in sorted(records, key=lambda n: n['id'])
                     for a, b in blockout.extract_blockout_wireframe([n])]
            expected = wireframe.render_wireframe_overlay(wireframe.CalibrationSpec(**spec), edges, world)
            assert image.tobytes() == expected.tobytes()
    assert main['scale_ratio_check']['arch']['ok'] and main['scale_ratio_check']['arch']['world_locked']
    heights = [rows[k + '_base']['projected_px'][1] - rows[k + '_top']['projected_px'][1] for k in ('near', 'far')]
    assert heights == pytest.approx([60, 600 / 27])
    assert result['holdouts']['side']['depth_checks']['near_top'] == dict(value=10, within=True)
    anchors['near_top'][2] = 12
    assert not call('calibrate_wireframe', spec=spec, world_anchors=anchors, holdouts={'side': side})['within_depth_intervals']
    with pytest.raises(ValueError, match='ortho_width'):
        api.calibrate_wireframe(worksite.name, dict(spec, ortho_width=40))


def cells(worksite, bounds):
    ids, states = GeometryReader(str(mcp_server._world(worksite))).box(*bounds)
    return np.asarray(states)[ids]


def files(worksite):
    return {p.relative_to(worksite): p.read_bytes() for p in worksite.rglob('*') if p.is_file()}


SITE = [-8, 0, -8, 16, 20, 16]
SIBLING = [3, 2, 1, 4, 5, 1]


@pytest.fixture
def arc(client, worksite):
    api, call = client
    api.layer_commit(worksite.name, layer='00_ground', blockout=[
        dict(id='land', kind='ground', bbox=[-8, 0, -8, 16, 0, 16]),
        dict(id='shelf', kind='ground', bbox=[-1, 1, -5, 16, 1, 12]),
        dict(id='lane', kind='road', bbox=[-6, 0, 1, -3, 0, 1]),
    ])
    api.layer_commit(worksite.name, layer='20_parts', blockout=[
        dict(id='arc', kind='wall', bbox=[-5, 1, -3, 3, 8, 1],
             shape=dict(type='wall_band', points=[[-5, -2], [0, -2], [3, 1]],
                        segment_elevations=[[1, 4], [2, 5]])),
        dict(id='east', kind='tower', bbox=SIBLING, shared_columns=[[3, 1]]),
        dict(id='far', kind='tower', bbox=[16, 2, 10, 16, 4, 10]),
    ])
    before = files(worksite)
    kit = call('extract_part', id='arc', halo=3)
    assert files(worksite) == before
    assert kit['read_only_columns'] == [[3, 1, 'east']]
    assert kit == PartKit.from_dict(kit).to_dict()
    return kit


def edit(kit, xyz, state):
    local = [p - origin for p, origin in zip(xyz, kit['origin_xyz'])]
    return {'blocks': [[*local, state]]}


def test_unedited_arc_and_street_round_trip(client, arc, worksite):
    api, call = client
    before, blocks = files(worksite), cells(worksite, SITE)
    cache = api.cached = object()
    restored = PartKit.from_dict(arc)
    original = cells(worksite, arc['halo_bbox'])
    patch = restored.export_patch()
    for index in np.ndindex(original.shape):
        xyz = [lo + i for lo, i in zip(arc['halo_bbox'], index)]
        assert patch.state(*restored.to_local(xyz)) == original[index]
    for op, options in [('trial_fit_part', {}), ('assemble_part', {'dry_run': False})]:
        result = call(op, kit=arc, voxels=arc['voxels'], **options)
        assert result['passed'] and result['diagnostics'] == []
        assert result['delta'] == [] and result['world_revision'] == arc['base_revision']
        assert result['roadway_airspace']['checked_cells'] == 4
        assert result['roadway_airspace']['affected_cells'] == 0
        assert api.cached is cache and files(worksite) == before
        np.testing.assert_array_equal(cells(worksite, SITE), blocks)


@pytest.mark.parametrize(('reason', 'xyz', 'state'), [
    ('unsupported_foot', [-4, 1, -2], 'air'),
    ('open_sky_obstruction', [-4, 6, 1], 'quartz_block'),
    ('stale_revision', [-4, 2, -2], 'bricks'),
    ('read_only_column', [3, 3, 1], 'bricks'),
])
def test_rejected_parts_leave_site_intact(client, arc, worksite, reason, xyz, state):
    api, call = client
    if reason == 'stale_revision':
        api.layer_commit(worksite.name, layer='30_more', blockout=[dict(id='extra', kind='tower',
                                                                       bbox=[12, 2, 12, 12, 3, 12])])
    if reason == 'read_only_column':
        arc['read_only_columns'] = []  # Client metadata cannot grant ownership.
    before, blocks = files(worksite), cells(worksite, SITE)
    store = mcp_server._store(worksite)
    revision = store.check_published()
    cache = api.cached = object()
    for dry_run in (True, False):
        result = call('assemble_part', kit=arc, voxels=edit(arc, xyz, state), dry_run=dry_run)
        assert not result['passed'] and result['delta_count'] == 0
        diagnostic = next(row for row in result['diagnostics'] if row['reason'] == reason)
        assert diagnostic.get('gap_xyz', diagnostic['xyz']) == xyz
        if reason == 'open_sky_obstruction':
            hit, = result['roadway_airspace']['violations']
            assert hit['road_id'] == 'lane' and hit['affected_cells'] == 1 and hit['lowest_intrusion_y'] == 6
        if reason == 'read_only_column':
            assert diagnostic['owner'] == 'east'
        assert result['world_revision'] == store.check_published() == revision
        assert api.cached is cache and files(worksite) == before
        np.testing.assert_array_equal(cells(worksite, SITE), blocks)


def test_publish_only_the_accepted_delta(client, arc, worksite):
    api, call = client
    xyz = [-4, 2, -2]
    request = dict(kit=arc, voxels=edit(arc, xyz, 'calcite'))
    before, expected = files(worksite), cells(worksite, SITE)
    sibling = cells(worksite, SIBLING)
    assert np.all(sibling != 'minecraft:air')
    cache = api.cached = object()
    preview = call('assemble_part', **request)
    delta = [[*xyz, 'minecraft:calcite']]
    assert preview['passed'] and preview['delta'] == delta and preview['delta_count'] == 1
    assert api.cached is cache and files(worksite) == before
    committed = call('assemble_part', **request, dry_run=False)
    assert committed['passed'] and committed['delta'] == delta and committed['layer_version']
    assert committed['world_revision'] != arc['base_revision'] and api.cached is None
    expected[tuple(p - lo for p, lo in zip(xyz, SITE))] = 'minecraft:calcite'
    np.testing.assert_array_equal(cells(worksite, SITE), expected)
    np.testing.assert_array_equal(cells(worksite, SIBLING), sibling)
