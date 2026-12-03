import json
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest

from megabuild.access import check_endpoint_access, check_roadway_airspace
from megabuild.audit import _Source, _finding
from megabuild.evidence import AirspaceSpec, node_airspace_spec, node_endpoint_spec
from megabuild.geometry import VoxelPatch
from megabuild.inspect import Probe
from megabuild.part_kit import _Preview
from megabuild.scene import SceneNode, resolve_instance_candidates
from megabuild.walk import find_endpoint_path, solid_block, walk_graph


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
    clipped = find_endpoint_path(world, starts, goal, [-2, -1, -2, 4, 3, 2])
    assert (clipped['status'], clipped['reason']) == ('undetermined', 'search_boundary')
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


@pytest.mark.parametrize('limit', [True, False, 0, -1, 2.5, '10', None])
def test_search_and_report_limits_require_positive_integers(limit):
    world = VoxelPatch()
    bounds = [-1, 0, -1, 1, 3, 1]
    with pytest.raises(ValueError, match='max_visited'):
        find_endpoint_path(world, [], (0, 0, 0), bounds, max_visited=limit)
    with pytest.raises(ValueError, match='max_visited'):
        check_endpoint_access(world, [], bounds, max_visited=limit)
    with pytest.raises(ValueError, match='max_errors_per_kind'):
        walk_graph(world, [], [], solid_block, _finding, max_errors_per_kind=limit)


def test_large_inaccessible_goal_stops_at_budget_and_reports_closest_cell():
    world = VoxelPatch().paint([-128, 0, -128, 128, 0, 128], 'stone')
    bounds = [-128, 0, -128, 128, 32, 128]
    road = node('road', 'road', [0, 0, 0, 0, 0, 0])
    goal = [64, 15, 0, 70, 18, 2]
    tower = node('tower', 'tower', goal, expected_endpoints=[goal])
    result = find_endpoint_path(world, [(0, 0, 0)], goal, bounds, max_visited=200)
    assert result == dict(status='undetermined', reason='search_budget', last_reachable=(64, 0, 0),
                          nearest_target=(64, 15, 0), visited=200, max_visited=200)
    report = check_endpoint_access(world, [road, tower], bounds, max_visited=200)
    assert report['coverage']['undetermined'] == 1
    end, = report['instances'][0]['endpoints']
    assert {k: end[k] for k in result} == result
    start = (0, 0, 0)
    assert find_endpoint_path(world, [start], start, bounds, max_visited=1)['path'] == [start]


def test_equal_cost_seeds_are_stable_and_blocked_seeds_do_not_consume_budget():
    world = VoxelPatch().paint([-3, 0, 0, 3, 0, 0], 'stone')
    bounds = [-4, 0, -1, 4, 3, 1]
    goal = (0, 0, 0)
    seeds = [(-3, 0, 0), (3, 0, 0), (1, 0, 1)]
    forward = find_endpoint_path(world, seeds, goal, bounds, max_visited=4)
    assert forward['visited'] == 4 and forward['path'][-1] == goal
    assert find_endpoint_path(world, reversed(seeds), goal, bounds, max_visited=4) == forward
    assert find_endpoint_path(world, [seeds[-1]], goal, bounds, max_visited=1) == dict(
        status='undetermined', reason='no_walkable_road')


@pytest.mark.parametrize('graded', [False, True], ids=['flat', 'stairs'])
@pytest.mark.parametrize('source_kind', ['patch', 'audit_patch', 'state_only'])
def test_astar_crosses_wide_corridor_without_flooding_side_lanes(graded, source_kind, monkeypatch):
    patch = VoxelPatch()
    path = []
    for x in range(-20, 61):
        y = 14 + ((x + 20) // 16 if graded else 0)
        patch.paint([x, y, -12, x, y, 4], 'stone')
        path.append((x, y, -4))
    if source_kind == 'state_only':
        source = SimpleNamespace(state=patch.state)
    else:
        source = patch if source_kind == 'patch' else _Source(patch)
        monkeypatch.setattr(patch, 'state', lambda *p: pytest.fail('expected a patch section read'))
    bounds = [-21, 12, -13, 61, 22, 5]
    result = find_endpoint_path(source, [path[0]], path[-1], bounds, max_visited=len(path))
    assert result['status'] == 'reachable'
    assert result['path'] == path
    # Every floor strictly closer in horizontal steps must be expanded by BFS.
    flood_minimum = sum(x + abs(z) < 80 for x in range(81) for z in range(-8, 9))
    assert result['visited'] == len(path) < flood_minimum // 10


@pytest.mark.parametrize('source_kind', ['audit_world', 'probe', 'preview'])
def test_endpoints_reuse_anvil_sections_and_apply_preview_changes(source_kind, tmp_path, monkeypatch):
    # A one-block-wide deck crosses more chunks than the audit reader retains.
    last_x, y, z = 560, 15, -3
    bounds = [0, 14, -4, last_x, 18, -2]
    if source_kind == 'audit_world':
        source = _Source(tmp_path)
        reader = source.world
    elif source_kind == 'probe':
        source = Probe(tmp_path, None, bounds)
        reader = source.reader
    else:
        source = _Preview(tmp_path)
        reader = source.reader
        source.changes = {(50, y, z): 'stone', (51, y + 1, z): 'air'}

    reads = Counter()

    def chunk(cx, cz):
        reads[cx, cz] += 1
        if not (0 <= cx <= last_x >> 4 and cz == z >> 4):
            return None
        ids = np.zeros((16, 16, 16), np.uint16)
        ids[y, z & 15, :] = 1  # Anvil order is YZX.
        headroom = np.zeros_like(ids)
        if source_kind == 'preview' and cx == 3:
            ids[y, z & 15, 50 & 15] = 0
            headroom[0, z & 15, 51 & 15] = 1
        return 0, {0: (ids, ['air', 'stone']), 1: (headroom, ['air', 'stone'])}

    monkeypatch.setattr(reader, 'chunk', chunk)
    monkeypatch.setattr(source, 'state', lambda *p: pytest.fail('expected a chunk read'))
    road = node('road', 'road', [0, y, z, 0, y, z])
    goals = [[x, y, z] for x in (last_x - 1, last_x)]
    hall = node('hall', 'room', bounds, expected_endpoints=goals)
    report = check_endpoint_access(source, [road, hall], bounds)
    for result, goal in zip(report['instances'][0]['endpoints'], goals, strict=True):
        assert result['path'] == [(x, y, z) for x in range(goal[0] + 1)]
    assert len(reads) > 32 and max(reads.values()) == 1


def test_walk_graph_clusters_cliff_edges_and_keeps_largest_under_each_limit():
    world = VoxelPatch()
    world.paint([0, 0, 0, 139, 0, 0], 'stone').paint([0, 4, 1, 139, 4, 1], 'stone')
    # Register isolated missing floors first so insertion order cannot favor the cliff.
    mask = [(3 * i, 0, 10) for i in range(60)]
    mask.extend((x, y, z) for x in range(140) for y, z in [(0, 0), (4, 1)])
    bridges = []
    for x in (0, 5):
        box = [x, 0, 30, x, 0, 30]
        world.paint(box, 'stone')
        bridges.append(node(f'bridge{x}', 'bridge', box))
    callbacks = Counter()

    def finding(kind, box, **details):
        callbacks[kind] += 1
        return _finding(kind, box, **details)

    for limit, expected_per_kind in [(50, (50, 2)), (1, (1, 1))]:
        callbacks.clear()
        options = {} if limit == 50 else dict(max_errors_per_kind=limit)
        stats, errors = walk_graph(world, bridges, [], solid_block, finding, mask=mask, **options)
        barriers = [e for e in errors if e['kind'] == 'unregistered_barrier']
        assert callbacks == dict(unregistered_barrier=expected_per_kind[0], bridge_unlanded=expected_per_kind[1])
        assert stats['error_counts'] == dict(unregistered_barrier=200, bridge_unlanded=4)
        assert stats['total_barriers'] == 200
        assert stats['cluster_counts'] == dict(unregistered_barrier=61, bridge_unlanded=2)
        assert stats['truncated_count'] == 63 - len(errors)
        cliff = barriers[0]
        assert cliff['cluster_size'] == 140
        assert cliff['bbox'] == [0, 0, 0, 139, 4, 1]
        assert 2 <= len(cliff['samples']) <= 6
        assert cliff['closeup_camera']['target'] == [70, 2.5, 1]
        for isolated in barriers[1:]:
            assert isolated['cluster_size'] == 1
            a, b = isolated['samples']
            assert a == b
