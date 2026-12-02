import json

import pytest

from megabuild.access import check_endpoint_access, check_roadway_airspace
from megabuild.evidence import AirspaceSpec, node_airspace_spec, node_endpoint_spec
from megabuild.geometry import VoxelPatch
from megabuild.scene import SceneNode, resolve_instance_candidates
from megabuild.walk import find_endpoint_path


def node(name, kind, box, **fields):
    return SceneNode(name, kind, 'city', box, **fields).record(box)


def test_scene_preserves_legacy_record_and_explicit_overrides():
    box = [0, 0, 0, 3, 0, 0]
    meta = dict(purpose='old', expected_endpoints=[[3, 0, 0]], airspace={'sky_policy': 'portico'})
    old = node('lane', 'road', box, meta=meta)
    assert old == dict(id='lane', kind='road', layer='city', bbox=box, protection='writable',
                       land_use='', ports={}, meta=meta, allowed_carvers=[], clearances=[], parent=None)
    new = node('lane', 'road', box, meta=meta, purpose='entry', airspace=AirspaceSpec())
    assert 'expected_endpoints' not in new
    assert node_endpoint_spec(new).to_dict() == dict(purpose='entry', expected_endpoints=[[3, 0, 0]])
    assert node_airspace_spec(new).sky_policy == 'open_sky'
    assert node_airspace_spec(old).sky_policy == 'portico'
    assert json.loads(json.dumps(new)) == new
    assert node('lane', 'road', box, meta=meta, expected_endpoints=[])['expected_endpoints'] == []
    for fields in [dict(purpose=' '), dict(expected_endpoints=[[True, 0, 0]]), dict(airspace={'sample_stride': 0})]:
        with pytest.raises(ValueError):
            node('lane', 'road', box, **fields)


def test_open_street_detects_sixth_block_and_profiles_every_lane():
    road = node('lane', 'road', [0, 3, -2, 6, 3, 2], airspace={'sample_stride': 2})
    tower = node('tower', 'tower', [2, 9, 0, 3, 11, 1])
    world = VoxelPatch().paint(road['bbox'], 'stone')
    world.paint(tower['bbox'], 'quartz_block').put(3, 9, 1, 'air')
    report = check_roadway_airspace(world, [road, tower])
    assert (report['checked_cells'], report['affected_cells']) == (35, 4)
    hit, = report['violations']
    assert (hit['instance_id'], hit['affected_cells'], hit['lowest_intrusion_y']) == ('tower', 4, 9)
    assert (3, 10, 1) in hit['samples']
    assert [c['first_solid_y'] for c in hit['sections']['along']] == [None, 9, None]
    assert [c['first_solid_y'] for c in hit['sections']['across']] == [None, 9, 9]


@pytest.mark.parametrize('policy', ['portico', 'archway'])
def test_only_permitted_cover_with_sufficient_clearance_passes(policy):
    road = node('lane', 'road', [0, 1, 0, 0, 1, 4],
                airspace=dict(sky_policy=policy, allowed_instances=['arch'], min_clearance_y=4, max_check_height=6))
    arch = node('arch', 'gate', [0, 5, 0, 0, 7, 2])
    other = node('tower', 'tower', [0, 7, 2, 0, 7, 2])
    world = VoxelPatch().paint(road['bbox'], 'stone')
    world.put(0, 6, 0, 'stone')
    world.put(0, 5, 1, 'stone')
    world.put(0, 7, 2, 'stone')
    world.put(0, 8, 3, 'stone')
    world.put(0, 7, 4, 'stone')
    report = check_roadway_airspace(world, [road, arch, other])
    assert report['permitted_cover_cells'] == 1
    assert [(v['attribution'], v['candidates'], v['reason']) for v in report['violations']] == [
        ('unique', ['arch'], 'insufficient_clearance'),
        ('ambiguous', ['arch', 'tower'], 'unpermitted_cover'),
        ('unknown', [], 'unpermitted_cover'),
    ]
    assert report['violations'][0]['sections']['along_axis'] == 'z'
    assert resolve_instance_candidates([arch, other], (0, 7, 2), ['city']).to_dict() == dict(
        instance_id=None, attribution='ambiguous', candidates=['arch', 'tower'], writing_layers=['city'])


@pytest.mark.parametrize('policy', ['portico', 'archway'])
def test_covered_road_without_allowlist_still_requires_clearance(policy):
    road = node('lane', 'road', [0, 0, 0, 1, 0, 0],
                airspace=dict(sky_policy=policy, min_clearance_y=4))
    world = VoxelPatch().paint(road['bbox'], 'stone')
    world.put(0, 5, 0, 'stone')
    world.put(1, 4, 0, 'stone')
    report = check_roadway_airspace(world, [road])
    assert report['permitted_cover_cells'] == 1
    hit, = report['violations']
    assert (hit['samples'], hit['reason']) == ([(1, 4, 0)], 'insufficient_clearance')


def test_open_sky_allows_only_named_cover():
    road = node('lane', 'road', [0, 0, 0, 1, 0, 0],
                airspace=dict(sky_policy='open_sky', allowed_instances=['gate'], min_clearance_y=4))
    gate = node('gate', 'arch', [0, 5, 0, 0, 5, 0])
    tower = node('tower', 'tower', [1, 5, 0, 1, 5, 0])
    world = VoxelPatch().paint(road['bbox'], 'stone').paint([0, 5, 0, 1, 5, 0], 'stone')
    report = check_roadway_airspace(world, [road, gate, tower])
    assert report['permitted_cover_cells'] == 1
    hit, = report['violations']
    assert (hit['instance_id'], hit['reason']) == ('tower', 'open_sky_obstruction')


def test_open_market_only_scans_registered_deck_cells():
    road = node('market', 'plaza', [0, 0, 0, 2, 0, 2], meta={'airspace': {}})
    world = VoxelPatch().paint(road['bbox'], 'stone')
    world.put(1, 6, 1, 'red_wool')
    mask = {'market': [(0, 0, 0), (0, 0, 0), (0, 0, 1)]}
    report = check_roadway_airspace(world, [road], road_surfaces=mask)
    assert report['checked_cells'] == 2
    assert report['violations'] == []


@pytest.mark.parametrize('bottom_y', [-2, 0], ids=['interior-road', 'road-on-box-floor'])
def test_tower_without_port_and_then_with_ladder(bottom_y):
    road = node('lane', 'road', [-2, 0, 0, -1, 0, 0])
    tower = node('tower', 'tower', [0, 0, 0, 1, 5, 0], purpose='lookout',
                 expected_endpoints=[{'bounds': [0, 5, 0, 1, 5, 0]}])
    world = VoxelPatch().paint(road['bbox'], 'stone').paint(tower['bbox'], 'stone')
    bounds = [-4, bottom_y, -2, 3, 8, 2]
    report = check_endpoint_access(world, [road, tower], bounds)
    assert report['coverage'] == dict(expected_instances=1, tested_instances=1, missing_ports=1,
                                      reachable=0, unreachable=1, undetermined=0)
    end, = report['instances'][0]['endpoints']
    assert (end['last_reachable'], end['nearest_target'], end['blocking_xyz']) == (
        (-1, 0, 0), (0, 5, 0), (0, 1, 0))
    world.paint([-1, 1, 0, -1, 5, 0], 'ladder[facing=west]')
    after = check_endpoint_access(world, [road, tower], bounds)
    assert (after['coverage']['reachable'], after['coverage']['missing_ports']) == (1, 1)
    path = after['instances'][0]['endpoints'][0]['path']
    assert path[0] in {(-2, 0, 0), (-1, 0, 0)} and path[-1] == (0, 5, 0)
    assert (-1, 3, 0) in path


def test_search_box_edge_keeps_disconnected_endpoint_undetermined():
    world = VoxelPatch().paint([-3, 0, 0, 0, 0, 0], 'stone')
    world.put(2, 0, 0, 'stone')
    starts, goal = [(0, 0, 0)], [2, 0, 0]
    assert find_endpoint_path(world, starts, goal, [-2, -1, -2, 4, 3, 2])['status'] == 'undetermined'
    result = find_endpoint_path(world, starts, goal, [-4, -1, -2, 4, 3, 2])
    assert (result['status'], result['blocking_xyz']) == ('unreachable', (1, 0, 0))


def test_step_needs_two_clear_blocks_and_room_to_rise():
    world = VoxelPatch()
    world.put(0, 0, 0, 'stone')
    world.put(1, 1, 0, 'stone_stairs[facing=east]')
    world.put(2, 1, 0, 'stone')
    starts, goal, bounds = [(0, 0, 0)], [2, 1, 0], [-2, -2, -2, 4, 5, 2]
    world.put(0, 3, 0, 'stone')
    assert find_endpoint_path(world, starts, goal, bounds)['status'] == 'unreachable'
    world.put(0, 3, 0, 'air')
    world.put(1, 3, 0, 'oak_trapdoor[open=false]')
    assert find_endpoint_path(world, starts, goal, bounds)['status'] == 'unreachable'
    world.put(1, 3, 0, 'oak_trapdoor[open=true]')
    assert find_endpoint_path(world, starts, goal, bounds)['path'] == [(0, 0, 0), (1, 1, 0), (2, 1, 0)]


def test_coverage_distinguishes_untested_and_counts_each_instance_once():
    road = node('lane', 'road', [0, 0, 0, 1, 0, 0])
    hall = node('hall', 'room', [1, 0, 0, 4, 0, 0], expected_endpoints=[[1, 0, 0], [4, 0, 0]])
    blank = node('blank', 'room', [0, 0, 1, 1, 0, 1], meta={'purpose': 'garden'})
    world = VoxelPatch().paint(road['bbox'], 'stone')
    result = check_endpoint_access(world, [road, hall, blank], [-2, -2, -2, 6, 5, 2])
    assert result['coverage'] == dict(expected_instances=2, tested_instances=1, missing_ports=2,
                                      reachable=0, unreachable=1, undetermined=0)
    assert [r['status'] for r in result['instances'][0]['endpoints']] == ['reachable', 'unreachable']
    assert result['instances'][1]['reason'] == 'no_endpoints'


def test_purpose_only_uses_walk_port_and_needs_a_road_seed():
    road = node('lane', 'road', [0, 0, 0, 2, 0, 0])
    hall = node('hall', 'room', [2, 0, 0, 4, 0, 0], purpose='entry', ports={'entry': {'xyz': [3, 0, 0]}})
    world = VoxelPatch().paint([0, 0, 0, 4, 0, 0], 'stone')
    bounds = [-2, -2, -2, 6, 5, 2]
    result = check_endpoint_access(world, [hall], bounds)
    assert result['coverage']['tested_instances'] == 0
    assert result['instances'][0]['reason'] == 'no_registered_road'
    result = check_endpoint_access(world, [hall, road], bounds)
    assert result['coverage']['missing_ports'] == 0
    assert result['instances'][0]['endpoints'][0]['path'] == [(2, 0, 0), (3, 0, 0)]
