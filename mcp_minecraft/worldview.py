"""Orthographic and eye-level projections of saved block geometry."""
from collections import OrderedDict
import math
import os

import numpy as np
from PIL import Image


ORTHO_VIEWS = {
    'south': (0, '+X'),
    'east': (1, '-Z'),
    'north': (2, '-X'),
    'west': (3, '+Z'),
}
SKY = (25, 35, 60)
_ELEVATIONS = OrderedDict()
_ELEVATION_CACHE_BYTES = 64 * 1024 * 1024


def composite_front(target, source):
    """Accumulate premultiplied source colors in front-to-back depth order."""
    target[..., :3] += source[..., :3] * target[..., 3:4]
    target[..., 3] *= 1 - source[..., 3]


def _palette_shapes(palette, invisible, rotation=0):
    from isorender import parse, stair_slab_shape
    shapes = np.ones((len(palette), 2, 2, 2), bool)
    for index, state in enumerate(palette):
        if invisible[index]:
            shapes[index] = False
        else:
            shape = stair_slab_shape(*parse(state), rotation=rotation)
            if shape is not None:
                shapes[index] = shape
    return shapes


def _elevation_scale(bounds, view, max_px, textured):
    x1, y1, z1, x2, y2, z2 = bounds
    width = (z2 - z1 if ORTHO_VIEWS[view][0] % 2 else x2 - x1) + 1
    height = y2 - y1 + 1
    if width * height * 4 > 12_000_000:
        raise ValueError('elevation canvas too large; split the visible face')
    scale = max(2, min(16, 2 * (max_px // (2 * max(width, height))))) if textured else 2
    while width * height * scale ** 2 > 12_000_000:
        scale -= 2
    return scale


def elevation(reader, bounds, view, max_px, invisible, textures=None, *, scale=None):
    """Compose sparse world sections into a single front-to-back elevation."""
    from blockcolors import color
    from isorender import cube_textures, parse, stair_slab_shape

    rotation, _ = ORTHO_VIEWS[view]
    x1, y1, z1, x2, y2, z2 = bounds
    width = (z2 - z1 if rotation % 2 else x2 - x1) + 1
    height = y2 - y1 + 1
    if scale is None:
        scale = _elevation_scale(bounds, view, max_px, textures is not None)
    canvas = np.zeros((height * scale, width * scale, 4), np.float32)
    canvas[..., 3] = 1.0  # transmitted light not yet occluded by a nearer pixel
    texel = np.arange(scale) * 16 // scale
    tiles = {}

    def tile(state):
        if state in tiles:
            return tiles[state]
        name, props = parse(state)
        rgba = np.zeros((scale, scale, 4), np.float32)
        if name not in invisible:
            face = None
            if textures is not None:
                if name.endswith('_pane'):
                    face = textures.get(name.removesuffix('_pane'))
                if face is None and props.get('facing') == view:
                    face = textures.get(name + '_front')
                if face is None:
                    _, face = cube_textures(textures, name, props)
            if face is None:
                rgba[..., :3] = color(state)
                rgba[..., 3] = 1
            else:
                rgba[:] = face[texel[:, None], texel]
                rgba[..., 3] /= 255
            shape = stair_slab_shape(name, props, rotation=rotation)
            if shape is not None:
                mask = shape.any(axis=2).T[::-1].repeat(scale // 2, axis=0).repeat(scale // 2, axis=1)
                rgba[..., 3] *= mask
            rgba[..., :3] *= rgba[..., 3:4]
        tiles[state] = rgba
        return rgba

    sections = reader.sections(*bounds, depth_axis=0 if rotation % 2 else 1, high_first=rotation < 2)
    for (x, y, z), ids, palette in sections:
        w, h, d = ids.shape
        offset = (x - x1, z2 - z - d + 1, x2 - x - w + 1, z - z1)[rotation]
        ids = np.rot90(ids, rotation, axes=(0, 2))
        left, top = offset * scale, (y2 - y - h + 1) * scale
        patch = canvas[top:top + h * scale, left:left + ids.shape[0] * scale]
        if not patch[..., 3].any():
            continue
        samples = np.stack([tile(state) for state in palette])
        visible = samples[..., 3].any(axis=(1, 2))
        if not visible.any():
            continue
        for plane in ids.transpose(2, 1, 0)[::-1, ::-1]:
            if not visible[plane].any():
                continue
            pixels = samples[plane].transpose(0, 2, 1, 3, 4).reshape(patch.shape)
            composite_front(patch, pixels)
            if not patch[..., 3].any():
                break
    canvas[..., :3] += canvas[..., 3:4] * SKY
    return Image.fromarray(np.clip(canvas[..., :3], 0, 255).astype(np.uint8))


def _changed_spans(chunks, horizontal_axis, lo, hi):
    spans = []
    for column in sorted({chunk[horizontal_axis] for chunk in chunks}):
        low, high = max(lo, column * 16), min(hi, column * 16 + 15)
        if spans and low == spans[-1][1] + 1:
            spans[-1] = spans[-1][0], high
        else:
            spans.append((low, high))
    return spans


def incremental_elevation(reader, bounds, view, max_px, invisible, textures=None):
    """Reuse complete projected columns whose source chunk signatures are stable."""
    texture_id = None
    if textures is not None:
        stat = os.fstat(textures.z.fp.fileno())
        texture_id = stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size
    key = reader.identity, reader.dimension, bounds, view, max_px, texture_id, frozenset(invisible)
    previous = _ELEVATIONS.get(key)
    delta = None
    if previous is None:
        image = elevation(reader, bounds, view, max_px, invisible, textures)
    else:
        image, base_revision, signatures, _ = previous
        reader._capture_unread()
        changed = {chunk for chunk in signatures.keys() | reader.signatures.keys()
                   if signatures.get(chunk) != reader.signatures.get(chunk)}
        rotation, direction = ORTHO_VIEWS[view]
        axis = 2 if rotation % 2 else 0
        lo, hi = bounds[axis], bounds[axis + 3]
        spans = _changed_spans(changed, axis // 2, lo, hi)
        scale = _elevation_scale(bounds, view, max_px, textures is not None)
        if spans:
            image = image.copy()
            for first, last in spans:
                cut = list(bounds)
                cut[axis], cut[axis + 3] = first, last
                strip = elevation(reader, cut, view, max_px, invisible, textures, scale=scale)
                left = first - lo if direction.startswith('+') else hi - last
                image.paste(strip, (left * scale, 0))
        delta = {'base_revision': base_revision, 'changed_chunks': len(changed),
                 'reused_columns': hi - lo + 1 - sum(last - first + 1 for first, last in spans)}
    revision = reader.revision()
    size = image.width * image.height * 3 + len(reader.signatures) * 200
    if size <= _ELEVATION_CACHE_BYTES:
        _ELEVATIONS[key] = image, revision, reader.signatures.copy(), size
        _ELEVATIONS.move_to_end(key)
        while len(_ELEVATIONS) > 8 or sum(item[3] for item in _ELEVATIONS.values()) > _ELEVATION_CACHE_BYTES:
            _ELEVATIONS.popitem(last=False)
    return image, revision, delta


def camera_parameters(camera):
    if not isinstance(camera, dict) or set(camera) - {'position', 'target', 'fov', 'max_distance'}:
        raise ValueError('camera requires position and target, with optional fov and max_distance')
    parsed = {}
    for key in ('position', 'target'):
        value = camera.get(key)
        if (not isinstance(value, (tuple, list)) or len(value) != 3
                or any(type(c) not in (int, float) or not math.isfinite(c) or abs(c) > 4e7 for c in value)):
            raise ValueError(f'camera.{key} must be three finite Minecraft world coordinates [x,y,z]')
        parsed[key] = list(value)
    if math.dist(parsed['position'], parsed['target']) < 1e-6:
        raise ValueError('camera position and target must differ')
    for key, default, minimum, maximum in (('fov', 70, 20, 110), ('max_distance', 256, 1, 512)):
        value = camera.get(key, default)
        if type(value) not in (int, float) or not minimum <= value <= maximum:
            raise ValueError(f'camera.{key} must be between {minimum} and {maximum}')
        parsed[key] = value
    return parsed


def _rays(camera, width, height):
    forward = np.subtract(camera['target'], camera['position'], dtype=np.float64)
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, (0., 1., 0.))
    if np.linalg.norm(right) < 1e-8:
        right = np.cross(forward, (0., 0., 1.))
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    spread = math.tan(math.radians(camera['fov']) / 2)
    x = ((np.arange(width) + .5) / width * 2 - 1) * spread
    y = (1 - (np.arange(height) + .5) / height * 2) * spread * height / width
    rays = forward + x[None, :, None] * right + y[:, None, None] * up
    rays = rays.reshape(-1, 3)
    return rays / np.linalg.norm(rays, axis=1, keepdims=True)


class _SectionIndex:
    """Pack occupied sections and preserve uniform sections as one stored value."""

    def __init__(self, reader, bounds, invisible):
        self.minimum = np.array(bounds[:3])
        self.maximum = np.array(bounds[3:]) + 1
        self.first = self.minimum >> 4
        width, height, depth = ((self.maximum - 1) >> 4) - self.first + 1
        self.section_stride = np.array((height * depth, depth, 1))
        # Distance is capped by the camera. A compact table of section
        # pointers gives constant-time lookup without a dense voxel array.
        self.slots = np.full(width * height * depth, -1, np.int32)
        indices = {'minecraft:air': 0}
        tiles = []
        values = []
        total = 0
        for origin, ids, palette in reader.sections(*bounds):
            mapped = np.array([0 if state.split('[', 1)[0].removeprefix('minecraft:') in invisible
                               else indices.setdefault(state, len(indices)) for state in palette], np.int32)
            if not mapped.any():
                continue
            if len(palette) == 1:
                data, stride = mapped, (0, 0, 0)
            else:
                data = mapped[ids].ravel()
                if not data.any():
                    continue
                _, h, d = ids.shape
                stride = (h * d, d, 1)
            # Index space follows the camera-clipped volume. Only occupied
            # sections consume memory, including a bound on mixed voxel data.
            if total + data.size > 64_000_000:
                raise ValueError('too many stored voxels in the camera range; reduce max_distance')
            key = ((np.array(origin) >> 4) - self.first) @ self.section_stride
            self.slots[key] = len(tiles)
            tiles.append((origin, stride, total))
            values.append(data)
            total += data.size
        self.origins = np.array([tile[0] for tile in tiles], np.int64)
        self.strides = np.array([tile[1] for tile in tiles], np.int64)
        self.offsets = np.array([tile[2] for tile in tiles], np.int64)
        self.values = np.concatenate(values) if values else np.empty(0, np.int32)
        self.palette = list(indices)

    def lookup(self, cells):
        blocks = cells >> 1
        keys = ((blocks >> 4) - self.first) @ self.section_stride
        positions = self.slots[keys]
        occupied = positions >= 0
        rows = positions[occupied]
        local = blocks[occupied] - self.origins[rows]
        offsets = self.offsets[rows] + (local * self.strides[rows]).sum(axis=1)
        return occupied, self.values[offsets]


def _trace(scene, shapes, origin, rays, distance):
    """Traverse at half-block precision, jumping over empty 16-block sections."""
    minimum, maximum = scene.minimum, scene.maximum
    hits = np.full(len(rays), -1, np.int32)
    faces = np.full(len(rays), 1, np.int8)
    if not len(scene.offsets):
        return hits, faces
    parallel = np.abs(rays) < 1e-12
    inverse = np.divide(1., rays, out=np.zeros_like(rays), where=~parallel)
    first, last = (minimum - origin) * inverse, (maximum - origin) * inverse
    near = np.where(parallel, -np.inf, np.minimum(first, last))
    far = np.where(parallel, np.inf, np.maximum(first, last))
    entry = np.maximum(near.max(axis=1), 0.)
    exit_at = np.minimum(far.min(axis=1), distance)
    inside_parallel = (~parallel | ((origin >= minimum) & (origin < maximum))).all(axis=1)
    active = np.flatnonzero(inside_parallel & (entry < exit_at))
    faces[active] = np.where(entry[active] > 0, near[active].argmax(axis=1), 1)
    cell = np.floor((origin + (entry[active, None] + 1e-8) * rays[active]) * 2).astype(np.int64)
    cell = cell.clip(minimum * 2, maximum * 2 - 1)

    while len(active):
        present, states = scene.lookup(cell)
        sx, sy, sz = (cell[present] & 1).T
        hit = shapes[states, sx, sy, sz]
        hits[active[present][hit]] = states[hit]
        remaining = np.ones(len(active), bool)
        remaining[present] = ~hit
        active, cell, present = active[remaining], cell[remaining], present[remaining]
        if not len(active):
            break

        direction = rays[active]
        size = np.where(present[:, None], 1, 32)
        boundary = (cell // size + (direction > 0)) * size
        following = np.where(parallel[active], np.inf, (boundary * .5 - origin) * inverse[active])
        face = following.argmin(axis=1)
        t = following[np.arange(len(active)), face]
        crossed = following <= t[:, None] + 1e-9
        # A half-cell crossing can advance the grid indices exactly. Within an
        # empty section a ray may cross many subcells on the other axes first.
        cell += np.sign(direction).astype(np.int64) * crossed
        empty = ~present
        if empty.any():
            coarse = np.floor((origin + (t[empty, None] + 1e-8) * direction[empty]) * 2).astype(np.int64)
            cell[empty] = np.where(crossed[empty], boundary[empty] - (direction[empty] < 0), coarse)
        keep = (t < exit_at[active]) & ((cell >= minimum * 2) & (cell < maximum * 2)).all(axis=1)
        faces[active[keep]] = face[keep]
        active, cell = active[keep], cell[keep]
    return hits, faces


def perspective(reader, bounds, invisible, camera, max_px):
    """Render the eye's reachable sparse sections using palette colors."""
    from blockcolors import color

    width = min(960, max_px)
    height = max(1, round(width * 9 / 16))
    gradient = np.linspace((105, 156, 220), (204, 219, 237), height)
    canvas = np.broadcast_to(gradient[:, None], (height, width, 3)).astype(np.float32, order='C')
    origin = np.array(camera['position'], dtype=np.float64)
    distance = camera['max_distance']
    low = np.maximum(bounds[:3], np.floor(origin - distance).astype(np.int64))
    high = np.minimum(bounds[3:], np.floor(origin + distance).astype(np.int64))
    if (low <= high).all():
        scene = _SectionIndex(reader, (*map(int, low), *map(int, high)), invisible)
        colors = np.array([color(state) for state in scene.palette], np.float32)
        shapes = _palette_shapes(scene.palette, np.arange(len(scene.palette)) == 0)
        rays = _rays(camera, width, height)
        shade = np.array((.82, 1., .72), np.float32)
        flat = canvas.reshape(-1, 3)
        for begin in range(0, len(rays), 16_384):
            batch = rays[begin:begin + 16_384]
            hits, faces = _trace(scene, shapes, origin, batch, distance)
            occupied = hits >= 0
            flat[begin:begin + len(batch)][occupied] = colors[hits[occupied]] * shade[faces[occupied], None]
    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8))
