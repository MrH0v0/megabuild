"""V3.1 diagnostics on temporary worksites, including the walk and Chunky paths."""

import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

from PIL import Image
import numpy as np
import pytest

from megabuild import chunky, mcp_server, views
from megabuild.audit import audit
from megabuild.geometry import VoxelPatch
from megabuild.terrain import TerrainField
from megabuild.walk import find_endpoint_path


def overhangs(report):
    return [w for w in report['warnings'] if w['kind'] == 'unsupported_overhang']


def test_grounded_cantilever_cross_palette_and_walk_diagnostics(worksite):
    # Stone is ID 1 in the base palette; the imported deck uses ID 1 for quartz.
    base = VoxelPatch().paint([0, 0, 0, 10, 0, 9], 'stone').paint([0, 1, 0, 0, 11, 9], 'stone')
    deck = VoxelPatch().paint([0, 0, 0, 10, 0, 9], 'smooth_quartz')
    base.merge(deck, offset=(0, 11, 0))
    mcp_server._store(worksite).commit_site(
        worksite / 'site.json', mcp_server._json, name='terrace', sections=base, palette=base.palette,
        terrain=None, features=[], rollback=None, nodes=[])
    api = mcp_server.MegaBuild()
    report = api.audit(worksite.name)
    assert report['passed'] and report['errors'] == []
    warning, = overhangs(report)
    assert (warning['bbox'], warning['area'], warning['max_cavity_depth']) == ([1, 11, 0, 10, 11, 9], 100, 10)
    assert warning['closeup_camera'] in report['closeup_cameras']
    assert api.probe(worksite.name, 'box', bounds=[1, 11, 0, 10, 11, 9])['counts']['minecraft:smooth_quartz'] == 100
    assert not overhangs(api.audit(worksite.name, min_cavity_depth=11))

    path = find_endpoint_path(base, [(1, 0, 0)], (9, 11, 0), [0, 0, 0, 10, 14, 9], max_visited=3)
    assert (path['status'], path['reason'], path['visited']) == ('undetermined', 'search_budget', 3)
    missing_floor = [(x, 0, -2) for x in range(5)]
    broken = api.audit(worksite.name, walk_mask=missing_floor)
    assert not broken['passed'] and overhangs(broken) == [warning]
    barrier, = broken['errors']
    assert (barrier['kind'], barrier['cluster_size']) == ('unregistered_barrier', 5)
    assert api.audit(worksite.name, walk_mask=missing_floor, max_overhang_warnings=0)['errors'] == broken['errors']


@pytest.mark.parametrize('registration', ['bridge', 'arch', 'clearance_below', 'clearance_at',
                                          'arch_void', 'negative_space', 'spans', 'cells'])
def test_registered_crossings_exempt_only_the_declared_area(registration):
    deck = [0, 10, 0, 19, 10, 9]
    patch = VoxelPatch().paint(deck, 'stone')
    nodes, features = [], []
    box = [0, 10, 0, 9, 10, 9]
    below = [0, 1, 0, 9, 9, 9]
    if registration in ('bridge', 'arch'):
        nodes.append(dict(id='crossing', kind=registration, bbox=box))
    elif registration.startswith('clearance'):
        nodes.append(dict(id='opening', kind='wall', bbox=deck,
                          clearances=[below if registration == 'clearance_below' else box]))
    elif registration in ('arch_void', 'negative_space'):
        nodes.append(dict(id='portal', kind='wall', bbox=below, meta=dict(blockout_shape=dict(type=registration))))
    else:
        cells = [[x, 9, z] for x in range(10) for z in range(10)]
        spans = [[[x, 2, z], [x, 9, z]] for x, _, z in cells]
        features.append(dict(kind='arch', cells=cells if registration == 'cells' else [],
                             clearance_spans=spans if registration == 'spans' else []))
    result = audit(patch, [0, 0, 0, 19, 12, 9], nodes=nodes, features=features, facade_span=None)
    warning, = overhangs(result)
    assert (warning['bbox'], warning['area']) == ([10, 10, 0, 19, 10, 9], 100)


def test_stepped_undersides_small_eaves_and_scan_floor():
    patch = VoxelPatch().paint([12, 15, 12, 15, 15, 21], 'stone')
    patch.paint([16, 16, 12, 21, 16, 21], 'stone')
    # A diagonal contact and a two-block rise do not extend the main cluster.
    patch.paint([22, 16, 22, 24, 16, 24], 'stone').paint([22, 18, 12, 24, 18, 21], 'stone')
    patch.paint([12, 12, 12, 15, 12, 21], 'water')
    bounds = [12, 9, 12, 24, 22, 24]
    warning, = overhangs(audit(patch, bounds, facade_span=None))
    assert (warning['bbox'], warning['area'], warning['max_cavity_depth']) == ([12, 15, 12, 21, 16, 21], 100, 7)
    assert not overhangs(audit(patch, bounds, min_overhang_area=101, facade_span=None))
    # A lower structural layer stops the cavity before the scan floor.
    patch.paint([12, 11, 12, 21, 11, 21], 'stone')
    assert not overhangs(audit(patch, bounds, facade_span=None))


def test_cavity_stops_at_terrain_and_keeps_largest_then_deepest():
    terrain = TerrainField((-16, 0, -16, 16, 20, 16))
    y = terrain.ground_at(0, 0) + 11
    patch = VoxelPatch().paint([0, y, 0, 0, y, 0], 'stone')
    warning, = overhangs(audit(patch, [0, 0, 0, 0, y, 0], min_overhang_area=1, terrain=terrain))
    assert warning['max_cavity_depth'] == 10
    patch = VoxelPatch()
    for x in reversed(range(0, 66, 2)):
        patch.put(x, 7, 0, 'stone')
    patch.put(68, 10, 0, 'stone')
    patch.paint([70, 6, 0, 71, 6, 0], 'stone')
    warnings = overhangs(audit(patch, [0, 0, 0, 71, 10, 0], min_overhang_area=1, facade_span=None))
    assert len(warnings) == 30
    assert [w['bbox'][0] for w in warnings] == [70, 68, *range(0, 56, 2)]


def test_half_open_projection_of_outer_corners_and_camera_plane():
    camera = dict(eye=[0, 0, 0], target=[0, 0, -1], fov=90)
    viewport = [100, 50]
    assert views.check_framing(camera, viewport, [-10, 4, -11, -10, 4, -11]) is None
    hit = views.check_framing(camera, viewport, [9, -5, -11, 9, -5, -11])
    assert hit['clipped_sides'] == ['bottom', 'right']
    assert any(c['pixel'] == [100, 50] for c in hit['out_of_frame_corners'])
    hit = views.check_framing(camera, viewport, [-12, -6, -11, 11, 5, -11], 'facade')
    assert hit['clipped_sides'] == ['top', 'bottom', 'left', 'right']
    assert len(hit['out_of_frame_corners']) == 8 and hit['target_label'] == 'facade'
    hit = views.check_framing(camera, viewport, [0, 0, 0, 0, 0, 1])
    assert hit['clipped_sides'] == ['behind']
    assert all(c['pixel'] is None for c in hit['out_of_frame_corners'])


TOWER = [0, 0, 0, 2, 18, 2]
LOW_CAMERA = dict(eye=[1.5, 3, 12], target=[1.5, 4.5, 1.5], fov=60)


def test_tower_render_probe_and_replay_agree_on_framing(worksite):
    api = mcp_server.MegaBuild()
    api.layer_commit(worksite.name, blockout=[dict(id='tower', kind='tower', bbox=TOWER)])
    options = dict(quality='preview', width=40, height=30)
    clipped, png = api.render(worksite.name, name='low', camera=LOW_CAMERA, **options)
    warning = clipped['framing_warning']
    assert 'top' in warning['clipped_sides'] and warning['target_bounds'] == TOWER
    assert warning['out_of_frame_corners'] and warning['hint'] == '建议使用 frame_target 或后撤机位避免主体被裁切'
    assert json.loads(png.with_suffix('.json').read_text(encoding='utf-8'))['framing_warning'] == warning
    camera = clipped['locked_camera']
    for target in ('tower', TOWER):
        expected = dict(warning, target_label='tower') if isinstance(target, str) else warning
        assert api.probe(worksite.name, 'validate_camera', camera=camera, target=target)['framing_warning'] == expected
        view = api.probe(worksite.name, 'inspect_view_target', camera=camera, target=target)
        assert view['framing_warning'] == expected and view['visible_pixels'] > 0
        assert api.probe(worksite.name, view['replay']['op'], **view['replay']['options']) == view
    assert api.probe(worksite.name, 'validate_camera', camera=camera)['framing_warning'] == warning
    for framing in (dict(auto_frame=True), dict(frame_target='tower'), dict(frame_target=TOWER)):
        framed, _ = api.render(worksite.name, name='whole', **framing, **options)
        assert framed['framing_warning'] is None
        for op in ('validate_camera', 'inspect_view_target'):
            assert api.probe(worksite.name, op, camera=framed['locked_camera'], target='tower')['framing_warning'] is None
    # An explicit target takes priority over the full tower even with a fixed candidate.
    base, _ = api.render(worksite.name, name='base', candidates=[camera], frame_target=[1, 4, 1, 1, 4, 1], **options)
    assert base['framing_warning'] is None and base['locked_camera'] == camera
    empty, _ = api.render(worksite.name, name='empty', camera=camera, bounds=[8, 0, 8, 16, 20, 16], **options)
    assert empty['framing_warning'] is None
    api.layer_commit(worksite.name, layer='05_blockout', drop=True)
    empty, _ = api.render(worksite.name, name='cleared', camera=LOW_CAMERA, **options)
    for op in ('validate_camera', 'inspect_view_target'):
        assert api.probe(worksite.name, op, camera=empty['locked_camera'], target=TOWER)['framing_warning'] is None


def test_chunky_final_reuses_snapshot_and_reports_same_crop(worksite, monkeypatch):
    api = mcp_server.MegaBuild()
    api.layer_commit(worksite.name, blockout=[dict(id='tower', kind='tower', bbox=TOWER)])
    core = worksite / 'chunky-core.jar'
    with ZipFile(core, 'w') as jar:
        jar.writestr('META-INF/MANIFEST.MF', 'Main-Class: se.llbit.chunky.main.Chunky\nImplementation-Version: 2.5.0\n')
    monkeypatch.setenv('CHUNKY_JAR', str(core))
    monkeypatch.setattr(mcp_server, 'lab_config', lambda: SimpleNamespace(java=lambda: 'java', CLIENT_JAR=core))
    calls = []

    def render_cli(args, *, cwd, **kwargs):
        calls.append(args)
        assert '-render' in args and '-snapshot' not in args
        path = Path(cwd) / 'snapshots' / 'scene-8.png'
        path.parent.mkdir()
        image = Image.new('RGB', (40, 30), 'skyblue')
        image.paste('gray', (12, 4, 25, 18))
        image.save(path)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(chunky.subprocess, 'run', render_cli)
    report, png = api.render(worksite.name, name='final', quality='final', use_chunky=True, spp=8,
                             width=40, height=30, camera=LOW_CAMERA)
    assert report['engine'] == 'chunky' and 'scene-8.png' in report['chunky']['reason']
    assert len(calls) == 1 and png.is_file()
    expected = api.probe(worksite.name, 'validate_camera', camera=report['locked_camera'], target=TOWER)
    assert 'top' in expected['framing_warning']['clipped_sides']
    assert report['framing_warning'] == expected['framing_warning']


def test_plan_material_uses_shaded_elevation_and_blockcolors_cover_lapis_diorite(worksite):
    from mcp_minecraft import blockcolors

    for name in ('lapis_block', 'polished_diorite', 'diorite_wall', 'granite', 'bone_block'):
        assert blockcolors.color(name) != (200, 0, 200)
    api = mcp_server.MegaBuild()
    patch = VoxelPatch().paint((0, 0, 0, 7, 0, 7), 'polished_diorite').paint((2, 1, 2, 5, 4, 5), 'lapis_block')
    mcp_server._store(worksite).commit_site(
        worksite / 'site.json', mcp_server._json, name='plan_test', sections=patch, palette=patch.palette,
        terrain=None, features=[], rollback=None, nodes=[])
    report, png = api.render(worksite.name, name='plan-mat', view='plan', mode='material', quality='final',
                             width=64, height=64)
    assert report['ssaa'] == 2 and png.is_file()
    pixels = np.asarray(Image.open(png).convert('RGB'))
    # Material plan renders through the sky-lit elevation renderer, not the dark diagnostic background (32, 39, 48).
    assert tuple(int(c) for c in pixels[0, 0]) != (32, 39, 48)
    assert not ((pixels[:, :, 0] == 200) & (pixels[:, :, 1] == 0) & (pixels[:, :, 2] == 200)).any()


def test_conical_auto_frame_pulls_closer_than_aabb_and_agrees_with_probes(worksite):
    api = mcp_server.MegaBuild()
    full_box = [-8, 0, -8, 16, 20, 16]
    patch = (VoxelPatch()
             .paint((-8, 0, -8, 16, 2, 16), 'stone')
             .paint((2, 3, 2, 6, 20, 6), 'smooth_quartz'))
    mcp_server._store(worksite).commit_site(
        worksite / 'site.json', mcp_server._json, name='cone_test', sections=patch, palette=patch.palette,
        terrain=None, features=[], rollback=None,
        nodes=[dict(id='citadel', kind='landmark', bbox=full_box)])
    aabb_cam = views.auto_frame(full_box, 120, 60, 90, 24, 0.12, 50)
    report, _ = api.render(worksite.name, name='cone', quality='preview', width=120, height=60,
                           frame_target='citadel', azimuth=90, elevation=24, margin=0.12)
    assert report['framing_warning'] is None
    center = np.array([4.5, 10.5, 4.5])
    assert np.linalg.norm(np.array(report['camera']['eye']) - center) < np.linalg.norm(np.array(aabb_cam['eye']) - center)
    for op in ('validate_camera', 'inspect_view_target'):
        assert api.probe(worksite.name, op, camera=report['locked_camera'], target='citadel')['framing_warning'] is None


def test_untested_functional_endpoint_fails_delivery_audit():
    hall = dict(id='palace', kind='building', bbox=[0, 0, 0, 3, 4, 3], purpose='palace approach',
                ports={'entry': dict(xyz=[0, 0, 0])}, expected_endpoints=[[2, 0, 2]])
    patch = VoxelPatch().paint(hall['bbox'], 'smooth_quartz')
    report = audit(patch, [-2, 0, -2, 5, 8, 5], nodes=[hall], facade_span=None)
    assert not report['passed']
    assert report['endpoint_reachability']['coverage']['tested_instances'] == 0
    assert any(e['kind'] == 'endpoint_reachability' and e['reason'] == 'untested' for e in report['errors'])


def test_horizontal_zebra_striped_windowless_wall_is_flagged():
    patch = VoxelPatch()
    blocks = ('smooth_quartz', 'quartz_bricks', 'smooth_sandstone', 'calcite')
    for y in range(28):
        patch.paint((0, y, 0, 27, y, 0), blocks[y % 4])
    report = audit(patch, (0, 0, -2, 27, 28, 2), facade_span=12)
    assert any(w['kind'] in ('blank_facade', 'barcode_facade') and w['view'] == 'south' for w in report['warnings'])
