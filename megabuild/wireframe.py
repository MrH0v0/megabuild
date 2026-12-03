"""Forward-project a measured blockout onto hand-marked reference views.

CalibrationSpec.anchors maps landmark IDs to reference pixels. Supply the same
ID -> world XYZ mapping to project_anchors or evaluate_views for all views.
Each known_spans entry names two landmark IDs ("anchors"), a locked 3D length
("world_blocks") and the length measured on this image ("reference_px").
Each depth_intervals entry names a landmark and contains axis, min and max in
blocks. Axes x/y/z are absolute world coordinates; camera_depth is signed
distance along this view's forward vector. Interval endpoints are inclusive.
"""

from dataclasses import dataclass, field
from itertools import product
import math
from zlib import crc32

import numpy as np
from PIL import Image, ImageDraw

from .geometry import box_bounds
from .renderer import _camera
from .views import USES


DEFAULT_MAX_OVERLAY_PIXELS = 3840 * 2160
_RESCALE_HINT = 'Scale down the reference image and its annotations proportionally.'


def _check_pixel_budget(size, max_pixels):
    pixels = size[0] * size[1]
    if pixels > max_pixels:
        raise ValueError(f'{size[0]}x{size[1]} ({pixels} pixels) exceeds max_pixels={max_pixels}. {_RESCALE_HINT}')


def _coords(value, size):
    point = np.asarray(value, dtype=float)
    if point.shape != (size,) or not np.isfinite(point).all():
        raise ValueError(f'Expected {size} finite coordinates')
    return point


def _positive(value, name):
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f'{name} must be finite and positive')
    return float(value)


@dataclass
class CalibrationSpec:
    """A views.py camera and its original viewport; ortho_width is in blocks."""

    projection: str
    camera: dict
    viewport: tuple
    ortho_width: float | None = None
    anchors: dict = field(default_factory=dict)
    known_spans: dict = field(default_factory=dict)
    depth_intervals: dict = field(default_factory=dict)
    world_revision: str | None = None
    reference_image_path: str | None = None

    def __post_init__(self):
        self.viewport = tuple(self.viewport)
        if len(self.viewport) != 2 or any(type(v) is not int or v < 1 for v in self.viewport):
            raise ValueError('Expected a positive integer viewport')
        _check_pixel_budget(self.viewport, DEFAULT_MAX_OVERLAY_PIXELS)
        cam = self.camera
        if self.projection not in ('perspective', 'ortho') or cam.get('projection', self.projection) != self.projection:
            raise ValueError('Expected matching explicit perspective or ortho projection')
        if tuple(cam.get('viewport', self.viewport)) != self.viewport:
            raise ValueError('Camera viewport differs from reference viewport')
        if self.world_revision is None:
            self.world_revision = cam.get('world_revision')
        if cam.get('world_revision', self.world_revision) != self.world_revision:
            raise ValueError('Camera world_revision differs from calibration')
        if self.projection == 'ortho':
            if 'fov' in cam or self.ortho_width is None:
                raise ValueError('Ortho projection requires ortho_width and excludes perspective fov')
            self.ortho_width = _positive(self.ortho_width, 'ortho_width')
        if 'ortho_width' in cam or (self.projection == 'perspective' and self.ortho_width is not None):
            raise ValueError('Specify ortho_width only on an ortho CalibrationSpec')
        eye, *_, limit = _camera(cam)
        self.camera = dict(eye=eye.tolist(), target=_coords(cam['target'], 3).tolist())
        if self.projection == 'perspective':
            self.camera['fov'] = float(cam.get('fov', 50))
        if math.isfinite(limit):
            self.camera['max_distance'] = limit
        if self.reference_image_path is not None:
            self.reference_image_path = str(self.reference_image_path)
        self.anchors = {k: _coords(px, 2).tolist() for k, px in self.anchors.items()}
        if any(not _in_frame(px, self.viewport) for px in self.anchors.values()):
            raise ValueError('Expected hand-marked pixels inside the reference viewport')
        for span in self.known_spans.values():
            if len(span['anchors']) != 2 or len(set(span['anchors'])) != 2:
                raise ValueError('A baseline requires two distinct landmark IDs')
            _positive(span['world_blocks'], 'world_blocks')
            _positive(span['reference_px'], 'reference_px')
        for interval in self.depth_intervals.values():
            lo, hi = _coords((interval['min'], interval['max']), 2)
            if interval['axis'] not in ('x', 'y', 'z', 'camera_depth') or lo > hi:
                raise ValueError('Invalid depth interval axis or bounds')

    def view(self):
        return dict(projection=self.projection, camera=dict(self.camera), viewport=list(self.viewport),
                    ortho_width=self.ortho_width, world_revision=self.world_revision)


def _in_frame(px, viewport):
    return px is not None and all(-.5 <= n < size - .5 for n, size in zip(px, viewport))


def _clip(a, b, at_a, at_b):
    """Clip a segment against linear half-spaces with signed distances >= 0."""
    enter, leave = 0., 1.
    for first, last in zip(at_a, at_b):
        if first < 0 and last < 0:
            return None
        if first < 0:
            enter = max(enter, first / (first - last))
        elif last < 0:
            leave = min(leave, first / (first - last))
    if enter > leave:
        return None
    return a + enter * (b - a), a + leave * (b - a)


class _Projector:
    def __init__(self, spec):
        eye, forward, right, up, spread, self.limit = _camera(spec.camera)
        self.eye, self.forward = eye, forward
        w, h = self.viewport = spec.viewport
        self.perspective = spec.projection == 'perspective'
        scale = w / (2 * spread if self.perspective else spec.ortho_width)
        # Three homogeneous rows: (u * divisor, v * divisor, divisor).
        # The divisor is camera depth for perspective and one for ortho.
        axes = np.stack((right, -up, forward))
        self.matrix = np.column_stack((axes, -axes @ eye))
        self.matrix[:2] *= scale
        if not self.perspective:
            self.matrix[2] = (0, 0, 0, 1)
        self.matrix[:2] += np.array([[(w - 1) / 2], [(h - 1) / 2]]) * self.matrix[2]

    def depth(self, xyz):
        return float((xyz - self.eye) @ self.forward)

    def pixel(self, xyz):
        x, y, divisor = self.matrix @ np.append(xyz, 1)
        return [float(x / divisor), float(y / divisor)]

    def point(self, xyz):
        depth = self.depth(xyz)
        distance = np.linalg.norm(xyz - self.eye) if self.perspective else depth
        return self.pixel(xyz) if depth >= 1e-6 and distance <= self.limit else None

    def segment(self, start, end):
        a, b = _coords(start, 3), _coords(end, 3)
        # A perspective ray's max_distance is radial, as in the renderer.
        if self.perspective and math.isfinite(self.limit):
            delta = b - a
            length = np.linalg.norm(delta)
            if length:
                direction = delta / length
                along = (self.eye - a) @ direction
                offset = a - self.eye + along * direction
                radius_sq = self.limit ** 2 - offset @ offset
                if radius_sq < 0:
                    return None
                radius = math.sqrt(radius_sq)
                lo, hi = max(0., along - radius), min(length, along + radius)
                if lo > hi:
                    return None
                a, b = a + lo * direction, a + hi * direction
            elif np.linalg.norm(a - self.eye) > self.limit:
                return None

        def planes(p):
            depth = self.depth(p)
            u, v, d = self.matrix @ np.append(p, 1)
            w, h = self.viewport
            return (depth - 1e-6, self.limit - depth, u + .5*d, (w - .5)*d - u,
                    v + .5*d, (h - .5)*d - v)

        clipped = _clip(a, b, planes(a), planes(b))
        if clipped is not None:
            return [self.pixel(p) for p in clipped]
        return None


def projection_matrix(spec):
    """3x4 world XYZ1 to pixel homogeneous matrix; divide rows 0/1 by row 2."""
    return _Projector(spec).matrix


def project_point(spec, xyz):
    """Return a pixel center coordinate (possibly off-screen), or None when clipped in depth."""
    return _Projector(spec).point(_coords(xyz, 3))


def project_segment(spec, start, end):
    """Return the visible portion in pixel coordinates, or None."""
    return _Projector(spec).segment(start, end)


@dataclass(frozen=True)
class Segment:
    category: str
    start: tuple
    end: tuple


def bbox_segments(bbox, category='bbox'):
    """An inclusive block box extends to the far voxel's outer face."""
    box = box_bounds(bbox)
    corners = list(product(*[(lo, hi + 1) for lo, hi in zip(box[:3], box[3:])]))
    return [Segment(category, a, corners[i | bit]) for i, a in enumerate(corners)
            for bit in (1, 2, 4) if not i & bit]


def node_segments(node):
    """Accept a SceneNode or a scene/blockout record."""
    if isinstance(node, dict):
        return bbox_segments(node['bbox'], node.get('land_use') or node['kind'])
    return bbox_segments(node.bbox, node.land_use or node.kind)


def blockout_segments(nodes):
    """Use the records from blockout.build, without sampling its voxel patch."""
    return [edge for node in nodes for edge in node_segments(node)]


def polyline_segments(points, category='polyline', *, closed=False):
    points = [tuple(_coords(p, 3)) for p in points]
    if len(points) < 2:
        raise ValueError('A polyline needs at least two points')
    if closed:
        points.append(points[0])
    return [Segment(category, a, b) for a, b in zip(points, points[1:])]


def _curve(center, axes, radii, angle, steps, category, closed):
    if type(steps) is not int or steps < (3 if closed else 2):
        raise ValueError('Too few curve segments')
    origin = _coords(center, 3)
    angles = np.linspace(0, angle, steps if closed else steps + 1, endpoint=not closed)
    points = np.tile(origin, (len(angles), 1))
    points[:, axes[0]] += _positive(radii[0], 'radius') * np.cos(angles)
    points[:, axes[1]] += _positive(radii[1], 'radius') * np.sin(angles)
    return polyline_segments(points, category, closed=closed)


def circle_segments(center, radius, *, plane='xz', steps=32, category='circle'):
    axes = {'xy': (0, 1), 'xz': (0, 2), 'yz': (1, 2)}[plane]
    return _curve(center, axes, (radius, radius), 2 * math.pi, steps, category, True)


def arch_segments(center, span, rise, *, axis='x', steps=16, category='arch'):
    """An upper half ellipse centered on its spring line, spanning X or Z."""
    axes = ({'x': 0, 'z': 2}[axis], 1)
    return _curve(center, axes, (span / 2, rise), math.pi, steps, category, False)


def project_anchors(spec, world_anchors):
    projector = _Projector(spec)
    points = {}
    for key, xyz in world_anchors.items():
        point = _coords(xyz, 3)
        points[key] = dict(world_xyz=point.tolist(), projected_px=projector.point(point))
    return dict(view=spec.view(), anchors=points)


def evaluate_anchor_errors(spec, projected_anchors):
    """Measure projected minus marked pixels. A depth-clipped landmark has null error."""
    if projected_anchors['view'] != spec.view():
        raise ValueError('Projected anchors must use the same projection, camera, viewport and world_revision')
    points = projected_anchors['anchors']
    world = {k: p['world_xyz'] for k, p in points.items()}
    rows, errors = [], []
    for number, (key, expected) in enumerate(spec.anchors.items(), 1):
        px = points.get(key, {}).get('projected_px')
        dx = dy = error = None
        if px is not None:
            dx, dy = _coords(px, 2) - expected
            error = math.hypot(dx, dy)
            errors.append(error)
        rows.append(dict(anchor_id=key, number=number, expected_px=expected, projected_px=px,
                         dx=dx, dy=dy, px_error=error, in_frame=_in_frame(px, spec.viewport)))

    scales = {}
    for name, span in spec.known_spans.items():
        a, b = (points.get(k) for k in span['anchors'])
        if a is None or b is None:
            scales[name] = dict(world_blocks=span['world_blocks'], measured_blocks=None, world_locked=None,
                                reference_px=span['reference_px'], projected_px=None, ratio=None, ok=None)
            continue
        blocks = math.dist(a['world_xyz'], b['world_xyz'])
        pixels = None
        if a['projected_px'] is not None and b['projected_px'] is not None:
            pixels = math.dist(a['projected_px'], b['projected_px'])
        locked = math.isclose(blocks, span['world_blocks'], rel_tol=0, abs_tol=1e-8)
        # A length measured to the nearest reference pixel is accurate to half a pixel.
        scales[name] = dict(world_blocks=span['world_blocks'], measured_blocks=blocks, world_locked=locked,
                            reference_px=span['reference_px'], projected_px=pixels,
                            ratio=None if pixels is None else pixels / span['reference_px'],
                            ok=locked and pixels is not None and abs(pixels - span['reference_px']) <= .5)

    projector = _Projector(spec)
    depths = {}
    for key, interval in spec.depth_intervals.items():
        if key not in world:
            depths[key] = dict(value=None, within=None)
            continue
        xyz = _coords(world[key], 3)
        axis = interval['axis']
        value = projector.depth(xyz) if axis == 'camera_depth' else float(xyz['xyz'.index(axis)])
        depths[key] = dict(value=value, within=interval['min'] <= value <= interval['max'])
    replay_spec = dict(spec.view(), anchors=spec.anchors, known_spans=spec.known_spans,
                       depth_intervals=spec.depth_intervals, reference_image_path=spec.reference_image_path)
    return dict(anchors=rows, max_px_error=max(errors, default=None),
                mean_px_error=sum(errors) / len(errors) if errors else None,
                unprojectable=len(rows) - len(errors), scale_ratio_check=scales,
                depth_intervals=spec.depth_intervals, depth_checks=depths, world_revision=spec.world_revision,
                replay=dict(spec=replay_spec, world_anchors=world))


def evaluate_views(main, holdouts, world_anchors):
    """Evaluate one shared 3D proposal against the main and named held-out views."""
    specs = [main, *holdouts.values()]
    if len({s.world_revision for s in specs if s.world_revision is not None}) > 1:
        raise ValueError('All views must describe the same world_revision')

    def evaluate(spec):
        return evaluate_anchor_errors(spec, project_anchors(spec, world_anchors))

    primary = evaluate(main)
    others = {name: evaluate(spec) for name, spec in holdouts.items()}
    checks = [check['within'] for report in [primary, *others.values()] for check in report['depth_checks'].values()]
    within = False if False in checks else (True if checks and None not in checks else None)
    return dict(main=primary, holdouts=others, within_depth_intervals=within)


_COLORS = dict(bbox=(220, 227, 240), polyline=(85, 230, 156), circle=(220, 140, 255), arch=(255, 178, 62))


def render_wireframe_overlay(spec, segments, world_anchors=None, *, output_path=None,
                             max_pixels=DEFAULT_MAX_OVERLAY_PIXELS):
    """Return a Pillow RGBA image; optionally write it as PNG at reference resolution."""
    if type(max_pixels) is not int or max_pixels < 1:
        raise ValueError('max_pixels must be a positive integer')
    _check_pixel_budget(spec.viewport, max_pixels)
    if spec.reference_image_path is None:
        base = Image.new('RGBA', spec.viewport, (25, 31, 40, 255))
    else:
        try:
            reference = Image.open(spec.reference_image_path)
        except Image.DecompressionBombError as exc:
            raise ValueError(f'Reference exceeds the image pixel safety limit. {_RESCALE_HINT}') from exc
        with reference as source:
            _check_pixel_budget(source.size, max_pixels)
            if source.size != spec.viewport:
                raise ValueError('Reference image does not match calibration viewport')
            base = source.convert('RGBA')
    layer = Image.new('RGBA', spec.viewport)
    draw = ImageDraw.Draw(layer)
    projector = _Projector(spec)
    w, h = spec.viewport

    def pixel(px):
        return min(w - 1, max(0, math.floor(px[0] + .5))), min(h - 1, max(0, math.floor(px[1] + .5)))

    for edge in segments:
        line = projector.segment(edge.start, edge.end)
        if line is not None:
            color = _COLORS.get(edge.category) or USES.get(edge.category)
            if color is None:
                seed = crc32(edge.category.encode())
                color = tuple(96 + ((seed >> shift) & 127) for shift in (0, 8, 16))
            draw.line([pixel(p) for p in line], fill=(*color, 192), width=2)

    if spec.anchors:
        points = project_anchors(spec, world_anchors or {})['anchors']
        for number, (key, expected) in enumerate(spec.anchors.items(), 1):
            x, y = pixel(expected)
            projected = points[key]['projected_px'] if key in points else None
            if projected is not None:
                start, delta = np.array(expected), np.array(projected) - expected
                # The mark is in frame. Stop an off-screen arrow at the image boundary.
                fraction = 1.
                for p, step, size in zip(start, delta, spec.viewport):
                    if step != 0:
                        fraction = min(fraction, ((size - .5 if step > 0 else -.5) - p) / step)
                tip = start + fraction * delta
                length = np.linalg.norm(tip - start)
                if length > 0:
                    draw.line([(x, y), pixel(tip)], fill=(255, 84, 78, 255), width=2)
                    direction = (tip - start) / length
                    head = min(5, length)
                    back = tip - head * direction
                    side = .55 * head * np.array([-direction[1], direction[0]])
                    draw.polygon([pixel(tip), pixel(back + side), pixel(back - side)], fill=(255, 84, 78, 255))
            draw.ellipse((x - 2, y - 2, x + 2, y + 2), outline='white')
            label = str(number)
            left, top, right, bottom = draw.textbbox((0, 0), label, stroke_width=1)
            tx = x + 3 if x + 3 + right <= w else x - 3 - right
            ty = y + 2 if y + 2 + bottom <= h else y - 2 - bottom
            draw.text((max(-left, tx), max(-top, ty)), label, fill='white', stroke_width=1, stroke_fill='black')
    image = Image.alpha_composite(base, layer)
    if output_path is not None:
        image.save(output_path, format='PNG')
    return image
