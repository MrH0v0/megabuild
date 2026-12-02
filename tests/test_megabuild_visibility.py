"""Offline camera safety, optical geometry and revision-bound pixel evidence."""

import json

import numpy as np
import pytest

from megabuild import inspect, mcp_server, renderer, views
from megabuild.evidence import normalize_visibility_report
from megabuild.geometry import VoxelPatch


def publish(site, name, patch, nodes=()):
    return mcp_server._store(site).commit_site(
        site / 'site.json', mcp_server._json, name=name, sections=patch, palette=patch.palette,
        terrain=None, features=[], rollback=None, nodes=nodes,
    )['world_revision']


def camera(revision, eye=(.5, 3.5, 10.5), target=(.5, 3.5, .5), viewport=(25, 17)):
    return views.lock_camera(dict(eye=eye, target=target, fov=64), viewport, revision, 'player_eye')


@pytest.fixture
def facade(worksite):
    wall = VoxelPatch()
    wall.paint((-2, 1, 0, 2, 5, 0), 'bricks')
    return publish(worksite, 'facade', wall, [
        dict(id='hall', kind='wall', bbox=[-2, 1, 0, 2, 5, 0]),
        dict(id='arch', kind='bridge', parent='hall', bbox=[0, 2, 0, 0, 4, 0],
             ports={'west': dict(xyz=[0, 3, 0], facing='west')}),
    ])


def test_player_body_support_near_sight_and_default_envelope(worksite):
    patch = VoxelPatch()
    patch.paint((-4, 0, -4, 8, 0, 8), 'stone_bricks')
    patch.put(4, 2, 0, 'stone')
    patch.put(0, 1, 3, 'stone')
    revision = publish(worksite, 'street', patch)
    store = mcp_server._store(worksite)
    with store.reading() as db:
        probe = inspect.Probe(store.world.world, db, [-8, 0, -8, 16, 20, 16])
        street = camera(revision, (.5, 2.62, .5), (.5, 2.62, -8))
        views.validate_camera(probe, street, 25, 17)
        for free in (dict(street, camera_mode='free_camera'), {k: v for k, v in street.items() if k != 'camera_mode'}):
            with pytest.raises(ValueError, match='envelope'):
                views.validate_camera(probe, free, 25, 17)
        for eye in ((4.5, 2.62, .5), (.5, 2.62, 3.5), (3.8, 2.62, .5)):
            with pytest.raises(ValueError, match='envelope'):
                views.validate_camera(probe, dict(street, eye=eye), 25, 17, camera_mode='player_eye')
        with pytest.raises(ValueError, match='sight line'):
            views.validate_camera(probe, dict(street, target=[12, 2.62, .5]), 25, 17)


def test_rank_generated_and_supplied_cameras_by_safety_then_visible_area(worksite, facade):
    near_wall = VoxelPatch()
    near_wall.paint((-4, 1, 7, 4, 6, 7), 'stone')
    revision = publish(worksite, 'near', near_wall)
    blocked = camera(revision)
    clear = camera(revision, (.5, 3.5, -6.5))
    distant = camera(revision, (.5, 3.5, -12.5))
    api = mcp_server.MegaBuild()
    ranked = api.probe(worksite.name, 'rank_camera_candidates', target='hall', candidates=[blocked, distant, clear],
                       viewport=[25, 17], camera_mode='player_eye')
    assert [r['camera'] for r in ranked] == [clear, distant, blocked]
    assert ranked[0]['visible_pixels'] > ranked[1]['visible_pixels'] > ranked[2]['visible_pixels'] == 0
    assert ranked[0]['valid'] and ranked[0]['near_clear']
    assert not ranked[2]['valid'] and not ranked[2]['near_clear']
    auto = api.probe(worksite.name, 'rank_camera_candidates', target=[-2, 1, 0, 2, 5, 0], viewport=[15, 9])
    assert len({tuple(row['camera']['eye']) for row in auto}) > 1
    assert auto[0]['valid'] and auto[0]['visible_pixels'] > 0
    assert all(row['camera']['world_revision'] == revision and row['camera']['viewport'] == [15, 9] for row in auto)


def test_pixel_provenance_sections_replay_and_instance_colors(worksite, facade):
    finish = VoxelPatch()
    finish.put(0, 3, 0, 'gold_block')
    revision = publish(worksite, 'finish', finish)
    lens = camera(revision)
    options = dict(include_instance_map=True)
    center = inspect.inspect_pixel(worksite.name, lens, [12, 8], **options)
    surface = center['first_hit']
    assert surface == center['solid_hit'] and surface['world_xyz'] == [0, 3, 0]
    assert surface['depth'] == pytest.approx(9.5) and surface['state'] == 'minecraft:gold_block'
    assert surface['writing_layers'] == ['facade', 'finish']
    assert [w['state'] for w in surface['writes']] == ['minecraft:bricks', 'minecraft:gold_block']
    assert surface['instance'] == dict(attribution='ambiguous', instance_id=None, candidates=['arch', 'hall'],
                                       writing_layers=['facade', 'finish'])
    sections = surface['sections']
    assert sections['origin'] == [0, 3, 0] and sections['direction_source'] == 'arch'
    assert [p['x'] for p in sections['along']['columns']] == [2, 1, 0, -1, -2]
    assert [p['z'] for p in sections['across']['columns']] == [2, 1, 0, -1, -2]
    assert sections['across']['columns'][2]['runs'][1] == [3, 3, 'minecraft:gold_block']
    labels = center['instance_map']
    assert labels['palette'][labels['indices'][8][12]]['candidates'] == ['arch', 'hall']
    assert labels['palette'][labels['indices'][0][0]]['attribution'] == 'sky'
    side = inspect.inspect_pixel(worksite.name, lens, [15, 8])['first_hit']
    assert side['instance']['attribution'] == 'unique' and side['instance']['instance_id'] == 'hall'
    replay = json.loads(json.dumps(center['replay']))
    assert mcp_server.MegaBuild().probe(worksite.name, replay['op'], **replay['options']) == center
    assert inspect.inspect_pixel(worksite.name, lens, [0, 0])['first_hit'] is None
    with pytest.raises(ValueError, match='pixel'):
        inspect.inspect_pixel(worksite.name, lens, [-1, 8])
    with pytest.raises(ValueError, match='world_revision'):
        inspect.inspect_pixel(worksite.name, camera(facade), [12, 8])


def test_unpublished_site_cannot_replay_another_worlds_camera(worksite):
    with pytest.raises(ValueError, match='world_revision'):
        inspect.inspect_pixel(worksite.name, camera('other-world'), [12, 8])


def test_glass_in_front_of_target_and_first_opaque_occluder(worksite, facade, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('Texture or shading work in an optical query')

    for name in ('_Textures', '_paint', '_sunlit', 'ambient_occlusion'):
        monkeypatch.setattr(renderer, name, forbidden)

    def measure(revision):
        result = inspect.inspect_view_target(worksite.name, camera(revision), 'hall')
        assert normalize_visibility_report(result['visibility']).to_dict() == result['visibility']
        return result

    clear = measure(facade)
    base = clear['visibility']
    assert base['absolute_scale'] == dict(width=5, depth=1, height=5)
    assert base['component_ratios']['arch.height_to_target_height'] == pytest.approx(.6)
    assert base['target_visible_ratio'] == 1 and base['largest_contiguous_pixels'] == clear['visible_pixels'] > 1
    x0, y0, x1, y1 = base['frame_bbox']
    assert clear['frame_bbox_normalized'] == [x0 / 25, y0 / 17, (x1 + 1) / 25, (y1 + 1) / 17]
    for z in (2, 5):
        front = VoxelPatch()
        front.paint((-3, 0, z, 3, 7, z + 1), 'glass')
        revision = publish(worksite, 'screen', front)
        through = measure(revision)
        assert through['visible_pixels'] == clear['visible_pixels']
        assert through['visibility']['translucent_passes'] == [
            dict(state='minecraft:glass', pixels=clear['visible_pixels'])
        ]
        assert through['visibility']['first_solid_occluder'] is None
        sample = through['sample']
        assert sample['first_hit']['world_xyz'] == [0, 3, z + 1]
        assert sample['first_hit']['instance']['attribution'] == 'unknown'
        assert [h['world_xyz'][2] for h in sample['translucent_hits']] == [z + 1, z]
        assert sample['target_hit'] == sample['solid_hit'] and sample['target_hit']['world_xyz'] == [0, 3, 0]
    wall = VoxelPatch()
    wall.paint((0, 0, 5, 0, 7, 5), 'stone')
    revision = publish(worksite, 'screen', wall, [dict(id='pier', kind='wall', bbox=[0, 0, 5, 0, 7, 5])])
    partial = measure(revision)
    report = partial['visibility']
    assert 0 < report['target_visible_ratio'] == partial['visible_pixels'] / clear['visible_pixels'] < 1
    assert 0 < report['largest_contiguous_pixels'] < partial['visible_pixels']
    occ = report['first_solid_occluder']
    assert occ['world_xyz'][0::2] == [0, 5] and occ['state'] == 'minecraft:stone' and occ['pixels'] > 0
    assert occ['writing_layers'] == ['screen'] and occ['instance']['candidates'] == ['pier']
    wall.paint((-3, 0, 5, 3, 7, 5), 'stone')
    blocked = measure(publish(worksite, 'screen', wall))
    assert blocked['visibility']['target_visible_ratio'] == blocked['visible_pixels'] == 0
    assert blocked['visibility']['frame_bbox'] is blocked['frame_bbox_normalized'] is None
    assert blocked['sample']['target_hit'] is None and blocked['sample']['solid_hit']['state'] == 'minecraft:stone'
    replay = json.loads(json.dumps(blocked['replay']))
    assert mcp_server.MegaBuild().probe(worksite.name, replay['op'], **replay['options']) == blocked


def test_projection_uses_actual_shape_for_target_and_ignores_solids_behind_empty_cells(worksite):
    patch = VoxelPatch()
    patch.put(0, 3, 0, 'stone_slab[type=bottom]')
    patch.put(1, 3, 4, 'stone')
    revision = publish(worksite, 'solid', patch)
    bounds = [0, 3, 0, 4, 3, 0]
    for eye_y, expected in ((3.25, 1), (3.75, 0)):
        lens = camera(revision, (.5, eye_y, 10.5), (.5, eye_y, .5), (1, 1))
        result = inspect.inspect_view_target(worksite.name, lens, bounds)
        assert result['projected_pixels'] == result['visible_pixels'] == expected
        assert result['visibility']['first_solid_occluder'] is None
        if expected:
            assert result['visibility']['frame_bbox'] == [0, 0, 0, 0]
            assert result['frame_bbox_normalized'] == [0., 0., 1., 1.]
    lens = camera(revision, (1.5, 3.25, 10.5), (1.5, 3.25, .5), (1, 1))
    result = inspect.inspect_view_target(worksite.name, lens, bounds)
    assert result['projected_pixels'] == 0 and result['visibility']['first_solid_occluder'] is None


def test_transparent_target_through_long_chain_excludes_materials_behind_it(worksite):
    patch = VoxelPatch()
    patch.paint((0, 3, 1, 0, 3, 7), 'glass')
    patch.put(0, 3, 0, 'ice')
    patch.put(0, 3, -1, 'gold_block')
    revision = publish(worksite, 'window', patch)
    result = inspect.inspect_view_target(worksite.name, camera(revision, viewport=(1, 1)), [0, 3, 0, 0, 3, 0],
                                         include_instance_map=True)
    sample = result['sample']
    assert len(sample['translucent_hits']) == 8 and sample['target_hit']['state'] == 'minecraft:ice'
    assert sample['solid_hit']['world_xyz'] == [0, 3, -1]
    assert result['visibility']['translucent_passes'] == [dict(state='minecraft:glass', pixels=1)]
    assert result['visible_pixels'] == 1 and result['visibility']['first_solid_occluder'] is None
    assert result['instance_map']['palette'][result['instance_map']['indices'][0][0]]['attribution'] == 'unknown'


def test_oblique_transmitted_rays_leave_boundary_voxel_exactly_once():
    patch = VoxelPatch()
    patch.put(0, 0, 0, 'glass')
    scene = renderer.Scene(patch, (0, 0, 0, 0, 0, 0))
    eye, rays = renderer.perspective_rays(dict(eye=[-1.3, .2, 3.7], target=[.5, .5, .5], fov=25), 47, 19)
    packets = renderer._optical_packets(scene, renderer.OpticalGeometry(scene.palette), eye, rays, np.inf)
    indices, _, cells, _ = next(packets)
    assert len(indices) > 1 and (cells == 0).all()
    assert next(packets, None) is None


@pytest.mark.parametrize('front', ['ice', 'water[level=0]', 'blue_stained_glass_pane', 'oak_leaves'])
def test_optical_packet_keeps_exact_geometry_and_stops_at_range(front):
    patch = VoxelPatch()
    patch.put(-2, 0, 0, front)
    patch.put(-3, 0, 0, 'stone')
    scene = renderer.Scene(patch, (-3, 0, 0, -2, 0, 0))
    geometry = renderer.OpticalGeometry(scene.palette)
    origin, ray = np.array([.5, .5, .5]), np.array([[-1., 0., 0.]])
    hit, = renderer.trace_rays(scene, geometry, origin, ray)
    assert hit['first_hit']['world_xyz'] == [-2, 0, 0] and hit['translucent_hits'] == [hit['first_hit']]
    assert hit['solid_hit'] == dict(world_xyz=[-3, 0, 0], state='minecraft:stone', depth=2.5)
    clipped, = renderer.trace_rays(scene, geometry, origin, ray, max_distance=2.49)
    assert clipped['first_hit'] == hit['first_hit'] and clipped['solid_hit'] is None
