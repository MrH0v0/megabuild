"""Orthographic and eye-level projections of saved block geometry."""
import math

import numpy as np
from PIL import Image


ORTHO_VIEWS = {
    'south': (0, '+X'),
    'east': (1, '-Z'),
    'north': (2, '-X'),
    'west': (3, '+Z'),
}
SKY = (25, 35, 60)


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


def elevation(reader, bounds, view, max_px, invisible, textures=None):
    """Compose sparse world sections into a single front-to-back elevation."""
    from blockcolors import color
    from isorender import cube_textures, parse, stair_slab_shape

    rotation, _ = ORTHO_VIEWS[view]
    x1, y1, z1, x2, y2, z2 = bounds
    width = (z2 - z1 if rotation % 2 else x2 - x1) + 1
    height = y2 - y1 + 1
    if width * height * 4 > 12_000_000:
        raise ValueError('elevation canvas too large; split the visible face')
    scale = max(2, min(16, 2 * (max_px // (2 * max(width, height))))) if textures is not None else 2
    while width * height * scale ** 2 > 12_000_000:
        scale -= 2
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
            patch[..., :3] += pixels[..., :3] * patch[..., 3:4]
            patch[..., 3] *= 1 - pixels[..., 3]
            if not patch[..., 3].any():
                break
    canvas[..., :3] += canvas[..., 3:4] * SKY
    return Image.fromarray(np.clip(canvas[..., :3], 0, 255).astype(np.uint8))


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


def _trace(ids, shapes, origin, rays, distance):
    """Traverse the clipped volume on a half-block grid without expanding it."""
    maximum = np.array(ids.shape)
    parallel = np.abs(rays) < 1e-12
    inverse = np.divide(1., rays, out=np.zeros_like(rays), where=~parallel)
    first, last = -origin * inverse, (maximum - origin) * inverse
    near = np.where(parallel, -np.inf, np.minimum(first, last))
    far = np.where(parallel, np.inf, np.maximum(first, last))
    entry = np.maximum(near.max(axis=1), 0.)
    exit_at = np.minimum(far.min(axis=1), distance)
    inside_parallel = (~parallel | ((origin >= 0) & (origin < maximum))).all(axis=1)
    active = np.flatnonzero(inside_parallel & (entry < exit_at))
    hits = np.full(len(rays), -1, np.int32)
    faces = np.full(len(rays), 1, np.int8)
    faces[active] = np.where(entry[active] > 0, near[active].argmax(axis=1), 1)
    if not len(active):
        return hits, faces

    step = np.sign(rays[active]).astype(np.int32)
    cell = np.floor((origin + (entry[active, None] + 1e-8) * rays[active]) * 2).astype(np.int32)
    cell = cell.clip(0, maximum * 2 - 1)
    boundary = (cell + (step > 0)) * .5
    following = np.where(parallel[active], np.inf, (boundary - origin) * inverse[active])
    stride = np.where(parallel[active], 0., np.abs(inverse[active]) * .5)

    while len(active):
        bx, by, bz = (cell >> 1).T
        sx, sy, sz = (cell & 1).T
        states = ids[bx, by, bz]
        hit = shapes[states, sx, sy, sz]
        hits[active[hit]] = states[hit]
        remaining = ~hit
        active, cell, step = active[remaining], cell[remaining], step[remaining]
        following, stride = following[remaining], stride[remaining]
        if not len(active):
            break
        face = following.argmin(axis=1)
        t = following[np.arange(len(active)), face]
        crossed = following <= t[:, None] + 1e-9
        cell += step * crossed
        following += stride * crossed
        keep = (t < exit_at[active]) & ((cell >= 0) & (cell < maximum * 2)).all(axis=1)
        faces[active[keep]] = face[keep]
        active, cell, step = active[keep], cell[keep], step[keep]
        following, stride = following[keep], stride[keep]
    return hits, faces


def perspective(ids, palette, colors, invisible, bounds_min, camera, max_px):
    """Render an eye position in world coordinates, using palette colors and saved occupancy."""
    width = min(960, max_px)
    height = max(1, round(width * 9 / 16))
    origin = np.subtract(camera['position'], bounds_min, dtype=np.float64)
    hits, faces = _trace(ids, _palette_shapes(palette, invisible), origin,
                         _rays(camera, width, height), camera['max_distance'])
    shade = np.array((.82, 1., .72), np.float32)
    canvas = colors[np.maximum(hits, 0)] * shade[faces, None]
    gradient = np.linspace((105, 156, 220), (204, 219, 237), height)
    canvas = canvas.reshape(height, width, 3)
    sky = hits.reshape(height, width) < 0
    canvas[sky] = np.broadcast_to(gradient[:, None], canvas.shape)[sky]
    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8))
