"""Delivery gates exercised on small offline scenes, including their public query paths."""

import pytest

from megabuild import mcp_server, views
from megabuild.audit import audit
from megabuild.geometry import VoxelPatch


def publish(site, patch, nodes):
    return mcp_server._store(site).commit_site(
        site / 'site.json', mcp_server._json, name='city', sections=patch, palette=patch.palette,
        terrain=None, features=[], rollback=None, nodes=nodes)['world_revision']


def test_tower_25_over_street_preview_matches_delivery(worksite):
    road = dict(id='street', kind='road', bbox=[0, 0, 0, 5, 0, 1])
    tower = dict(id='tower25', kind='tower', bbox=[2, 6, 0, 3, 6, 1])
    patch = VoxelPatch().paint(road['bbox'], 'stone')
    publish(worksite, patch, [road])
    api = mcp_server.MegaBuild()
    preview = api.scene(worksite.name, 'roadway_airspace', node=tower,
                        voxels={'boxes': [dict(bounds=tower['bbox'], state='bricks')]})
    assert api.probe(worksite.name, 'roadway_airspace')['affected_cells'] == 0
    patch.paint(tower['bbox'], 'bricks')
    publish(worksite, patch, [road, tower])
    report = api.audit(worksite.name, support_y=6, facade_span=None)
    assert report['roadway_airspace'] == preview
    hit, = preview['violations']
    assert (hit['instance_id'], hit['affected_cells'], hit['lowest_intrusion_y']) == ('tower25', 4, 6)
    assert hit['samples'][0] == (2, 6, 0)
    assert hit['sections']['along'] and hit['sections']['across']
    assert not report['passed'] and [e['kind'] for e in report['errors']] == ['roadway_airspace']


def test_west_market_registered_portico():
    road = dict(id='west', kind='road', bbox=[0, 0, 0, 3, 0, 1], land_use='road',
                airspace=dict(sky_policy='portico', allowed_instances=['arcade']))
    canopy = dict(id='arcade', kind='roof', bbox=[1, 6, 0, 2, 6, 1])
    patch = VoxelPatch().paint(road['bbox'], 'stone').paint(canopy['bbox'], 'quartz_block')
    report = audit(patch, (0, 0, 0, 3, 6, 1), nodes=[road, canopy], support_y=6,
                   land_use_masks={}, facade_span=None)
    assert report['passed'] and report['roadway_airspace']['permitted_cover_cells'] == 4
    site = report['land_use_summary']['masks']['site']
    assert site['counts'] == dict(roof=4, road=4, water=0, bare_or_empty=0)
    assert site['registered_counts']['road'] == 8 and site['mismatch_cells'] == 4


def test_open_market_player_eye_and_ranked_render(worksite):
    plaza = dict(id='market', kind='plaza', bbox=[0, 0, 0, 7, 0, 7], airspace={'max_check_height': 64})
    target = dict(id='sign', kind='wall', bbox=[2, 1, -4, 5, 4, -4])
    patch = VoxelPatch().paint(plaza['bbox'], 'stone').paint(target['bbox'], 'bricks')
    rev = publish(worksite, patch, [plaza, target])
    api = mcp_server.MegaBuild()
    sky = api.scene(worksite.name, 'roadway_airspace')
    assert sky['checked_cells'] == 64 and sky['violations'] == []
    camera = views.lock_camera(dict(eye=[3.5, 2.62, 4.5], target=[3.5, 2.62, -3.5]), [25, 17], rev, 'player_eye')
    assert api.probe(worksite.name, 'validate_camera', camera=camera)['valid']
    with pytest.raises(ValueError, match='envelope'):
        api.probe(worksite.name, 'validate_camera', camera=camera, camera_mode='free_camera')
    report, image = api.render(worksite.name, name='market', quality='preview', width=25, height=17,
                               frame_target='sign', candidates=[dict(camera, eye=[3.5, 0.5, 2]), camera])
    assert report['locked_camera'] == camera and report['candidates'][0]['valid']
    assert not report['candidates'][1]['valid'] and image.is_file()


def test_roofed_lookout_ladder_and_port_close_both_defects():
    road = dict(id='lane', kind='road', bbox=[-2, 0, 0, -2, 0, 0])
    tower = dict(id='lookout', kind='tower', bbox=[0, 0, 0, 1, 5, 0], purpose='watch',
                 expected_endpoints=[[0, 5, 0]])
    patch = VoxelPatch().paint([-2, 0, 0, -1, 0, 0], 'stone').paint(tower['bbox'], 'bricks')
    bounds = [-4, 0, -2, 3, 8, 2]

    def check():
        return audit(patch, bounds, nodes=[road, tower], facade_span=None)

    first = check()
    assert not first['passed'] and {e['reason'] for e in first['errors']} == {'unreachable', 'missing_ports'}
    assert first['endpoint_reachability']['instances'][0]['endpoints'][0]['blocking_xyz'] == (0, 1, 0)
    patch.paint([-1, 1, 0, -1, 5, 0], 'ladder[facing=west]')
    assert {e['reason'] for e in check()['errors']} == {'missing_ports'}
    tower['ports'] = {'deck': dict(xyz=[0, 5, 0])}
    fixed = check()
    assert fixed['passed']
    access = fixed['endpoint_reachability']
    assert access['coverage'] == dict(expected_instances=1, tested_instances=1, missing_ports=0,
                                      reachable=1, unreachable=0, undetermined=0)
    assert (-1, 3, 0) in access['instances'][0]['endpoints'][0]['path']


def test_local_search_truncation_only_is_undetermined(worksite):
    road = dict(id='lane', kind='road', bbox=[-3, 0, 0, 0, 0, 0])
    hall = dict(id='hall', kind='room', bbox=[2, 0, 0, 2, 0, 0], purpose='entry',
                ports={'door': dict(xyz=[2, 0, 0])})
    patch = VoxelPatch().paint(road['bbox'], 'stone').paint(hall['bbox'], 'stone')
    publish(worksite, patch, [road, hall])
    api = mcp_server.MegaBuild()
    box = [-2, 0, -2, 4, 3, 2]
    local = api.audit(worksite.name, search_bounds=box, facade_span=None)
    assert local['passed'] and local['endpoint_reachability']['coverage']['undetermined'] == 1
    assert api.scene(worksite.name, 'endpoint_reachability', bbox=box) == local['endpoint_reachability']
    full = api.audit(worksite.name, facade_span=None)
    assert not full['passed'] and full['endpoint_reachability']['coverage']['unreachable'] == 1


def test_glass_wall_and_mask_denominators(worksite):
    api = mcp_server.MegaBuild()
    hall = dict(id='hall', kind='building', bbox=[0, 0, 0, 1, 4, 0], land_use='building')
    patch = VoxelPatch().paint(hall['bbox'], 'bricks')
    patch.put(2, 0, 0, 'quartz_block')
    patch.put(2, 16, 0, 'water')
    patch.put(3, 0, 0, 'dirt_path')
    masks = dict(site=[0, 0, 4, 0], walled={'cells': [[0, 0], [2, 0], [0, 0]]},
                 wards={'east': [3, 0, 4, 0]})
    for material, ratio in [('glass', 1), ('bricks', 0)]:
        patch.paint([-2, 0, 4, 3, 6, 4], material)
        rev = publish(worksite, patch, [hall])
        camera = views.lock_camera(dict(eye=[.5, 2.5, 10.5], target=[.5, 2.5, .5]), [19, 15], rev)
        report = api.audit(worksite.name, land_use_masks=masks, facade_span=None,
                           visibility_targets=[dict(camera=camera, target='hall')])
        metrics = report['decomposed_metrics']
        assert metrics['world_cells']['non_air'] > metrics['world_cells']['structural'] > 0
        assert metrics['absolute_scale']['hall'] == dict(width=2, height=5, depth=1)
        measured, = metrics['target_visible_area']
        assert measured['projected_pixels'] > 0 and measured['target_visible_ratio'] == ratio
        assert bool(measured['translucent_passes']) == bool(ratio)
        hit = api.probe(worksite.name, 'inspect_pixel', camera=camera, pixel=[9, 7])['solid_hit']
        assert hit['world_xyz'][2] == (0 if ratio else 4) and hit['sections']['along']['columns']
        assert hit['instance']['candidates'] == (['hall'] if ratio else [])
        areas = report['land_use_summary']['masks']
        assert areas['site']['counts'] == dict(roof=2, road=1, water=1, bare_or_empty=1)
        assert areas['site']['shares']['water'] == 1/5
        assert areas['walled']['shares']['water'] == 1/2
        assert areas['wards']['east']['shares']['road'] == 1/2
        assert areas['walled']['mismatch_samples'] == [dict(xz=[2, 0], actual='water', registered='unregistered')]
