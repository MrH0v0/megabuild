"""Offline, hand-measured fixtures for reference-image calibration."""

import json

import numpy as np
from PIL import Image
import pytest

from megabuild import wireframe as wf
from megabuild.renderer import perspective_rays
from megabuild.scene import SceneNode
from megabuild.views import auto_frame, lock_camera


def front(projection='perspective', **options):
    camera = dict(eye=[0, 0, 0], target=[0, 0, -1])
    if projection == 'perspective':
        camera['fov'] = 90
    else:
        options.setdefault('ortho_width', 40)
    return wf.CalibrationSpec(projection, camera, (200, 120), **options)


def report(spec, world):
    return wf.evaluate_anchor_errors(spec, wf.project_anchors(spec, world))


def test_near_tower_far_wall_and_renderer_pixel_centers():
    for spec, expected in [(front(), (60, 20)), (front('ortho'), (30, 30))]:
        for depth, height in zip((-10, -30), expected):
            base, top = wf.project_segment(spec, (0, -3, depth), (0, 3, depth))
            assert base[1] - top[1] == pytest.approx(height)
            assert top[0] == pytest.approx(99.5)
            homogeneous = wf.projection_matrix(spec) @ [0, 3, depth, 1]
            assert homogeneous[:2] / homogeneous[2] == pytest.approx(top)

    size = (153, 82)
    camera = lock_camera(auto_frame([-4, 0, 1, 8, 20, 7], *size), size, 'rev-south')
    pixels = [(0, 0), (41, 57), (152, 81)]
    eye, rays = perspective_rays(camera, *size, pixels)
    spec = wf.CalibrationSpec('perspective', camera, size)
    assert spec.world_revision == 'rev-south'
    for ray, xy in zip(rays, pixels):
        assert wf.project_point(spec, eye + ray * 37) == pytest.approx(xy)


def test_cannot_mix_orthographic_and_perspective_views():
    pose = dict(eye=(0, 0, 0), target=(0, 1, 0))
    for projection, camera, width in [
        ('automatic', pose, None), ('ortho', pose, None), ('ortho', pose, 0),
        ('ortho', dict(pose, fov=50), 20), ('perspective', pose, 20),
        ('perspective', dict(pose, projection='ortho'), None),
    ]:
        with pytest.raises(ValueError):
            wf.CalibrationSpec(projection, camera, (40, 30), ortho_width=width)
    projected = wf.project_anchors(front('ortho'), {'tip': (0, 0, -10)})
    with pytest.raises(ValueError, match='projection'):
        wf.evaluate_anchor_errors(front(), projected)


def test_world_span_is_locked_even_if_a_scaled_arch_has_the_same_silhouette():
    span = dict(anchors=['left', 'right'], world_blocks=8, reference_px=40)
    spec = front(known_spans={'main arch': span})
    feet = {'left': (-4, 0, -20), 'right': (4, 0, -20)}
    check = report(spec, feet)['scale_ratio_check']['main arch']
    assert check['ok'] and check['world_locked']
    assert check['world_blocks'] == check['measured_blocks'] == 8
    assert check['projected_px'] == pytest.approx(40)
    assert check['ratio'] == pytest.approx(1)
    enlarged = {k: np.multiply(xyz, 2) for k, xyz in feet.items()}
    wrong_world = report(spec, enlarged)['scale_ratio_check']['main arch']
    assert wrong_world['ratio'] == pytest.approx(1)
    assert wrong_world['measured_blocks'] == 16
    assert not wrong_world['world_locked'] and not wrong_world['ok']
    further = {k: (x, y, -40) for k, (x, y, _) in feet.items()}
    wrong_depth = report(spec, further)['scale_ratio_check']['main arch']
    assert wrong_depth['world_locked'] and not wrong_depth['ok']
    assert wrong_depth['ratio'] == pytest.approx(.5)


def test_anchor_error_direction_unprojectable_and_replay():
    center = [99.5, 59.5]
    marks = dict.fromkeys(('exact', 'moved', 'outside', 'behind'), center)
    spec = front(anchors=marks, world_revision='arch-v1')
    world = dict(exact=(0, 0, -20), moved=(15, 4, -20), outside=(-24, 0, -20), behind=(0, 0, 1))
    result = report(spec, world)
    exact, moved, outside, behind = result['anchors']
    assert exact == dict(anchor_id='exact', number=1, expected_px=center, projected_px=center,
                         dx=0, dy=0, px_error=0, in_frame=True)
    assert moved['projected_px'] == pytest.approx([174.5, 39.5])
    assert (moved['dx'], moved['dy'], moved['px_error']) == pytest.approx([75, -20, np.hypot(75, 20)])
    assert moved['in_frame']
    assert outside['dx'] == pytest.approx(-120) and not outside['in_frame']
    assert behind['projected_px'] is None and not behind['in_frame'] and behind['px_error'] is None
    assert result['unprojectable'] == 1 and result['max_px_error'] == pytest.approx(120)
    assert result['mean_px_error'] == pytest.approx((120 + np.hypot(75, 20)) / 3)
    assert result['world_revision'] == 'arch-v1'
    replay = json.loads(json.dumps(result, allow_nan=False))['replay']
    assert report(wf.CalibrationSpec(**replay['spec']), replay['world_anchors']) == result


def test_held_out_side_view_exposes_depth_hidden_in_primary():
    main = front(anchors={'spire': (99.5, 59.5)}, world_revision='v1')
    interval = {'spire': dict(axis='z', min=-21, max=-18)}
    side = wf.CalibrationSpec('ortho', dict(eye=[10, 0, -20], target=[0, 0, -20]), (200, 120),
                              ortho_width=40, anchors=main.anchors, depth_intervals=interval, world_revision='v1')
    for z, allowed in [(-18, True), (-20, True), (-31, False)]:
        result = wf.evaluate_views(main, {'side': side}, {'spire': (0, 0, z)})
        assert result['main']['max_px_error'] == pytest.approx(0)
        held = result['holdouts']['side']
        assert held['depth_intervals'] == interval
        assert held['depth_checks']['spire'] == dict(value=z, within=allowed)
        assert held['max_px_error'] == pytest.approx(5 * abs(z + 20))
        assert result['within_depth_intervals'] is allowed
    oblique = wf.CalibrationSpec('perspective', dict(eye=[-3, 0, 4], target=[0, 0, 0]), (17, 11),
                                 depth_intervals={'spire': dict(axis='camera_depth', min=4, max=6)})
    check = report(oblique, {'spire': (0, 0, 0)})['depth_checks']['spire']
    assert check['within'] and check['value'] == pytest.approx(5)
    with pytest.raises(ValueError, match='world_revision'):
        wf.evaluate_views(main, {'earlier': front(world_revision='v0')}, {})


@pytest.mark.parametrize('spec', [front(), front('ortho')])
def test_clips_lines_crossing_eye_and_viewport_even_with_both_endpoints_outside(spec):
    assert wf.project_point(spec, (1, 0, 0)) is None
    assert wf.project_segment(spec, (0, 0, 4), (3, 0, 1)) is None
    assert wf.project_segment(spec, (100, 0, -3), (101, 0, -2)) is None
    assert wf.project_segment(spec, (0, 0, 1), (0, 0, -10))[0] == pytest.approx([99.5, 59.5])
    left, right = wf.project_segment(spec, (-300, 0, -10), (300, 0, -10))
    assert left == pytest.approx([-.5, 59.5])
    assert right == pytest.approx([199.5, 59.5])
    # Near-plane clipping must retain the visible tail of an oblique segment.
    entry, end = wf.project_segment(spec, (-300, 0, 5), (0, 0, -10))
    assert entry == pytest.approx([-.5, 59.5])
    assert end == pytest.approx([99.5, 59.5])


def test_radial_range_clips_a_chord_even_when_both_ends_exceed_max_distance():
    cam = dict(front().camera, max_distance=5)
    spec = wf.CalibrationSpec('perspective', cam, (200, 120))
    assert wf.project_point(spec, (3.1, 0, -4)) is None
    a, b = wf.project_segment(spec, (-8, 0, -4), (8, 0, -4))
    assert a == pytest.approx((24.5, 59.5))
    assert b == pytest.approx((174.5, 59.5))


def test_sparse_primitives_and_inclusive_blockout_faces():
    node = SceneNode('pier', 'tower', 'base', [-1, 1, 4, 0, 1, 4])
    edges = wf.node_segments(node)
    assert edges == wf.bbox_segments(node.bbox, 'tower')
    assert len(edges) == len({frozenset((e.start, e.end)) for e in edges}) == 12
    points = {p for e in edges for p in (e.start, e.end)}
    assert len(points) == 8
    assert np.min(list(points), axis=0).tolist() == [-1, 1, 4]
    assert np.max(list(points), axis=0).tolist() == [1, 2, 5]
    park = dict(kind='district', land_use='park', bbox=[2, 0, 0, 3, 0, 3])
    assert wf.blockout_segments([node, park]) == edges + wf.bbox_segments(park['bbox'], 'park')
    line = wf.polyline_segments([(0, 0, 0), (1, 2, 3), (4, 5, 6)], 'ridge')
    assert len(line) == 2 and line[0].category == 'ridge' and line[0].end == line[1].start
    circle = wf.circle_segments((1, 2, 3), 2, steps=8)
    assert len(circle) == 8 and circle[-1].end == circle[0].start
    assert all(e.start[1] == 2 and np.linalg.norm(np.subtract(e.start, (1, 2, 3))) == pytest.approx(2)
               for e in circle)
    arch = wf.arch_segments((1, 2, 3), 8, 3, axis='z', steps=4)
    assert arch[0].start == pytest.approx((1, 2, 7))
    assert arch[2].start == pytest.approx((1, 5, 3))
    assert arch[-1].end == pytest.approx((1, 2, -1))


@pytest.mark.parametrize('reference', [False, True])
def test_png_preserves_reference_and_draws_colors_numbers_and_directed_arrow(tmp_path, reference):
    size = (200, 120)
    ref = None
    background = (25, 31, 40, 255)
    if reference:
        ref = tmp_path / 'ref.png'
        background = (18, 106, 137, 255)
        im = Image.new('RGBA', size, background)
        im.putpixel((0, 0), (203, 7, 90, 63))
        im.save(ref)
    spec = front('ortho', anchors={'peak': (25, 20), 'corner': (199, 119)}, reference_image_path=ref)
    edges = wf.polyline_segments([(-6, 0, -10), (6, 0, -10)]) + wf.arch_segments((0, 0, -10), 8, 4)
    path = tmp_path / 'overlay.png'
    world = {'peak': (0, 7.9, -10), 'corner': (19.9, -11.9, -10)}
    overlay = wf.render_wireframe_overlay(spec, edges, world, output_path=path)
    with Image.open(path) as saved:
        assert saved.format == 'PNG' and saved.size == size
        assert saved.tobytes() == overlay.tobytes()
    assert overlay.getpixel((0, 0)) == ((203, 7, 90, 63) if reference else background)
    assert overlay.getpixel((0, 1)) == background
    line, apex = overlay.getpixel((100, 60)), overlay.getpixel((100, 40))
    assert line != apex and line[1] > line[0] and apex[0] > apex[2]
    assert line == tuple(round((v * 192 + b * 63) / 255) for v, b in
                         zip((85, 230, 156), background)) + (255,)
    assert overlay.getpixel((65, 20))[:3] == (255, 84, 78)
    assert overlay.getpixel((95, 18))[:3] == (255, 84, 78)
    assert overlay.getpixel((27, 18)) == background
    assert any(overlay.getpixel((x, y)) != background for x in range(28, 39) for y in range(24, 35))
    assert any(overlay.getpixel((x, y)) != background for x in range(183, 196) for y in range(99, 117))
    if reference:
        with pytest.raises(ValueError, match='viewport'):
            wf.render_wireframe_overlay(wf.CalibrationSpec('perspective', front().camera, (25, 25),
                                                           reference_image_path=ref), [])


@pytest.mark.parametrize('world', [None, {'visible': (0, 7.9, -10), 'behind': (0, 0, 5)}],
                         ids=['no-world-anchors', 'partial-world-anchors'])
def test_overlay_keeps_reference_marks_with_incomplete_world_anchors(world):
    marks = {'visible': (25, 20), 'missing': (25, 55), 'behind': (25, 90)}
    spec = front('ortho', anchors=marks)
    overlay = wf.render_wireframe_overlay(spec, [], world_anchors=world)
    pixels = np.asarray(overlay)
    for x, y in marks.values():
        assert overlay.getpixel((x, y - 2)) == (255, 255, 255, 255)
        label = pixels[y + 3:y + 18, x + 3:x + 17]
        assert np.any(label != pixels[0, 0])

    arrows = np.all(pixels == (255, 84, 78, 255), axis=-1)
    if world is None:
        assert not arrows.any()
    else:
        assert arrows[20, 65]
        assert not arrows[35:].any()
