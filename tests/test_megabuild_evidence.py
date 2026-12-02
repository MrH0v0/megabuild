"""Contracts used by read-only MegaBuild V2.1 consumers."""

from copy import deepcopy
import json

import pytest

from megabuild import evidence as ev
from megabuild.scene import SceneNode


def round_trip(record, normalize):
    payload = record.to_dict()
    decoded = json.loads(json.dumps(payload, allow_nan=False))
    assert decoded == payload
    assert normalize(decoded) == record
    return decoded


def test_observation_binds_snapshot_to_revision_and_replay():
    point = [-2, 4, 3]
    replay = {'op': 'layer_of', 'options': {'xyz': point}}
    measured = {'layers': ['stonework'], 'count': 1}
    obs = ev.normalize_evidence_record(dict(
        version='rev-a', world_xyz=point, bounds=[-2, 4, 3, 0, 7, 5],
        source='layer_of', measured=measured, replay=replay,
    ))
    assert isinstance(obs, ev.EvidenceRecord)
    point[1] = 99
    measured['layers'].clear()
    payload = round_trip(obs, ev.normalize_observation)
    assert payload['replay']['options']['xyz'] == payload['world_xyz'] == [-2, 4, 3]
    assert payload['measured']['layers'] == ['stonework']
    assert payload['world_revision'] == obs.version == 'rev-a'
    assert 'version' not in payload
    with pytest.raises(TypeError):
        obs.replay['options']['xyz'][0] = 100
    payload['replay'].clear()
    assert obs.to_dict()['replay']['op'] == 'layer_of'


@pytest.mark.parametrize('location', [{'world_xyz': [1, 0, 2]}, {'bounds': [-1, 0, 0, 0, 0, 2]}])
def test_observation_point_or_region(location):
    data = dict(world_revision='r', version='r', source='roads', measured=0, replay={}, **location)
    round_trip(ev.normalize_observation(data), ev.normalize_evidence_record)


def test_observation_serializes_native_probe_box_histogram():
    data = dict(world_revision='r', source='box', replay={}, bounds=[0, -2, 0, 0, 0, 0])
    obs = ev.Observation(**data, measured={'per_y': {-2: 1, -1: 0, 0: 1}})
    payload = round_trip(obs, ev.normalize_observation)
    assert payload['measured']['per_y'] == {'-2': 1, '-1': 0, '0': 1}
    with pytest.raises(ValueError, match='colliding'):
        ev.Observation(**data, measured={1: 0, '1': 1})


@pytest.mark.parametrize('change', [
    {'world_revision': ''}, {'version': 'other'}, {'world_xyz': None}, {'world_xyz': [True, 2, 3]},
    {'bounds': [1, 2, 4, 2, 3, 3]}, {'bounds': [4, 4, 4, 5, 5, 5]}, {'source': ' '},
    {'replay': []}, {'measured': {'nested': [float('nan')]}}, {'replay': {'args': {1, 2}}},
])
def test_invalid_observations(change):
    data = dict(world_revision='r', source='box', measured=1, replay={}, world_xyz=[1, 2, 3])
    with pytest.raises(ValueError):
        ev.normalize_observation({**data, **change})


@pytest.mark.parametrize('policy', ['open_sky', 'portico', 'archway'])
def test_declared_airspace(policy):
    spec = ev.AirspacePolicy(policy, 4, 12, ['gate'], [-3, 0, 3], 2)
    data = round_trip(spec, ev.normalize_airspace_policy)
    assert data == dict(sky_policy=policy, min_clearance_y=4, max_check_height=12,
                        allowed_instances=['gate'], cross_section_offsets=[-3, 0, 3], sample_stride=2)


@pytest.mark.parametrize('change', [
    {'sky_policy': 'covered'}, {'min_clearance_y': True}, {'max_check_height': 3}, {'sample_stride': 0},
    {'cross_section_offsets': []}, {'cross_section_offsets': [0, 0]}, {'cross_section_offsets': [False]},
    {'allowed_instances': 'gate'}, {'allowed_instances': ['']},
])
def test_invalid_airspace(change):
    with pytest.raises(ValueError):
        ev.normalize_airspace_spec(change)


def test_old_scene_node_defaults_and_metadata_declarations():
    bounds = [1, 2, 3, 8, 9, 10]
    old = SceneNode('walk', 'road', 'roads', bounds).record(bounds)
    before = deepcopy(old)
    assert ev.node_endpoint_spec(old).to_dict() == {'purpose': '', 'expected_endpoints': []}
    assert ev.node_airspace_spec(old).to_dict() == dict(
        sky_policy='open_sky', min_clearance_y=4, max_check_height=32, allowed_instances=[],
        cross_section_offsets=[-1, 0, 1], sample_stride=1,
    )
    assert old == before
    old['meta'].update(purpose='crossing', expected_endpoints=[{'xyz': [1, 2, 3]}, {'bounds': bounds}],
                       airspace={'sky_policy': 'archway', 'allowed_instances': ['tower']})
    assert ev.node_airspace_spec(old).sky_policy == ev.SkyPolicy.ARCHWAY
    declared = ev.node_endpoint_spec(dict(old, purpose='entry'))
    assert round_trip(declared, ev.normalize_endpoint_spec) == {
        'purpose': 'entry', 'expected_endpoints': [[1, 2, 3], bounds],
    }


@pytest.mark.parametrize('endpoint', [[1, True, 3], [0, 1, 2, 3, 4], [0, 1, 2, 0, 0, 3],
                                      {'xyz': [1, 2, 3], 'bounds': [0] * 6}, {'bounds': [1, 2, 3]}])
def test_invalid_endpoints(endpoint):
    with pytest.raises(ValueError):
        ev.EndpointSpec(expected_endpoints=[endpoint])


@pytest.mark.parametrize('reached,boundary,status', [
    (True, True, 'reachable'), (True, False, 'reachable'),
    (False, True, 'undetermined'), (False, False, 'unreachable'),
])
def test_search_boundary_is_inconclusive_until_target_is_found(reached, boundary, status):
    outcome = ev.ReachabilityStatus.from_search(reached=reached, touched_boundary=boundary)
    assert outcome is ev.normalize_reachability_status(status)
    assert json.loads(json.dumps(outcome)) == status


def test_coverage_keeps_untested_and_undetermined_separate():
    summary = ev.CoverageSummary(expected_instances=5, tested_instances=3, missing_ports=2,
                                 reachable=1, unreachable=1, undetermined=1)
    assert round_trip(summary, ev.normalize_coverage_summary)['undetermined'] == 1
    with pytest.raises(ValueError):
        ev.normalize_reachability_status('unknown')
    with pytest.raises(ValueError):
        ev.ReachabilityStatus.from_search(reached=1, touched_boundary=False)


@pytest.mark.parametrize('change', [
    {'expected_instances': True}, {'missing_ports': -1}, {'tested_instances': 1, 'reachable': 1},
    {'expected_instances': 1, 'tested_instances': 1, 'unreachable': 1, 'undetermined': 1},
])
def test_invalid_coverage(change):
    with pytest.raises(ValueError):
        ev.normalize_coverage_summary(change)


def test_spatial_attribution_keeps_all_boundary_hits_and_observed_write_order():
    nodes = [
        dict(id='walk', layer='stone', bbox=[0, 1, 2, 4, 4, 4]),
        dict(id='arch', layer='stone', bbox=[4, 1, 2, 6, 6, 6]),
    ]
    for point, state, owner, ids in [
        ((4, 4, 4), 'ambiguous', None, ['arch', 'walk']),
        ((6, 6, 6), 'unique', 'arch', ['arch']),
        ((6, 7, 6), 'unknown', None, []),
    ]:
        attribution = ev.attribute_instance(point, nodes, ['stone', 'finish'])
        assert round_trip(attribution, ev.normalize_instance_attribution) == dict(
            attribution=state, instance_id=owner, candidates=ids, writing_layers=['stone', 'finish'],
        )


@pytest.mark.parametrize('state,instance,ids', [
    ('unique', None, ['a']), ('unique', 'b', ['a']), ('unique', 'a', ['a', 'b']),
    ('ambiguous', 'a', ['a', 'b']), ('ambiguous', None, ['a']), ('ambiguous', None, ['a', 'a']),
    ('unknown', 'a', []), ('unknown', None, ['a']), ('other', None, []),
])
def test_contradictory_attribution(state, instance, ids):
    with pytest.raises(ValueError):
        ev.InstanceAttribution(state, instance, ids)


@pytest.fixture
def metrics():
    return dict(absolute_scale={'width': 8, 'depth': 12, 'height': 20},
                component_ratios={'tower_to_arch_height': 2.5}, target_visible_ratio=0.5,
                largest_contiguous_pixels=60, frame_bbox=[2, 3, 15, 18],
                first_solid_occluder={'world_xyz': [-1, 4, 2], 'state': 'stone', 'pixels': 5},
                translucent_passes=[{'state': 'glass', 'pixels': 10}])


def test_independent_visual_measurements(metrics):
    result = ev.DecomposedMetrics(**metrics)
    assert round_trip(result, ev.normalize_visibility_report) == metrics
    clear = ev.normalize_decomposed_metrics(dict(metrics, first_solid_occluder=None))
    assert clear.first_solid_occluder is None and clear.translucent_passes[0]['pixels'] == 10


@pytest.mark.parametrize('change', [
    {'absolute_scale': {'width': False, 'depth': 12, 'height': 20}}, {'absolute_scale': {'height': 1}},
    {'component_ratios': {'a/b': float('inf')}}, {'target_visible_ratio': -0.1}, {'target_visible_ratio': 1.1},
    {'target_visible_ratio': True}, {'largest_contiguous_pixels': -1}, {'largest_contiguous_pixels': False},
    {'frame_bbox': [5, 0, 4, 3]}, {'first_solid_occluder': {'state': 'stone', 'world_xyz': [1, 2]}},
    {'translucent_passes': [{'state': 'glass', 'pixels': True}]},
])
def test_invalid_visual_measurements(metrics, change):
    with pytest.raises(ValueError):
        ev.normalize_visibility_report({**metrics, **change})


@pytest.mark.parametrize('field', ['reference_score', 'weighted_visual_score', 'score'])
def test_visual_contract_rejects_aggregate_scores(metrics, field):
    with pytest.raises(TypeError):
        ev.normalize_decomposed_metrics({**metrics, field: 0.99})
