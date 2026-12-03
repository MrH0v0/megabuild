"""Section-accelerated textured rays, directional sunlight and atmospheric depth."""
from __future__ import annotations

from dataclasses import dataclass
import math
from zipfile import ZipFile

import numpy as np
from PIL import Image

from .anvil import AIR, UNSET, GeometryReader, mc
from .geometry import VoxelPatch, box_bounds

import isorender as native

_EPS = 1e-7
_MAX_PAINT_RAYS = 24_576
_NORMALS = np.array([[-1, 0, 0], [1, 0, 0], [0, -1, 0], [0, 1, 0], [0, 0, -1], [0, 0, 1]])
_VIEWS = {'south': (2, 1), 'north': (2, -1), 'east': (0, 1), 'west': (0, -1), 'top': (1, 1)}
_SAMPLES = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def _key(x, y, z):
    return ((x.astype(np.int64, copy=False) + (1 << 22)) << 32) | ((z.astype(np.int64, copy=False)
                                                                  + (1 << 22)) << 9) | (y + 64)


class _Lookup:
    __slots__ = ('keys', 'values')

    def __init__(self, entries, *, dtype=np.int32):
        ordered = sorted(entries.items())
        self.keys = np.array([key for key, _ in ordered] + [np.iinfo(np.int64).max], np.int64)
        self.values = np.array([v for _, v in ordered] + [0], dtype=dtype)

    def get(self, query):
        at = np.searchsorted(self.keys, query)
        return np.where(self.keys[at] == query, self.values[at], 0)


def _overlap_cells(origin, bounds):
    return tuple(slice(max(a - start, 0), min(b - start + 1, 16))
                 for start, a, b in zip(origin, bounds[:3], bounds[3:]))


class _TilePool:
    """Pack each nonuniform section with its own 1/2/4/8-bit palette index."""

    def __init__(self):
        self.parts = []
        self.specs = []
        self.palettes = {}
        self.bytes = 0

    def add(self, local, palette):
        cardinality = len(palette)
        if cardinality > 256:
            bits, alias = 16, 0
            packed = np.ascontiguousarray(palette[local], dtype='<u2').view(np.uint8).reshape(-1)
        else:
            bits = 1 if cardinality <= 2 else 2 if cardinality <= 4 else 4 if cardinality <= 16 else 8
            alias = self.palettes.setdefault(tuple(palette.tolist()), len(self.palettes) + 1)
            if bits == 1:
                packed = np.packbits(local.reshape(-1) != 0, bitorder='little')
            elif bits == 8:
                packed = local.astype(np.uint8).reshape(-1)
            else:
                width = 8 // bits
                groups = local.astype(np.uint8).reshape(-1, width)
                packed = np.bitwise_or.reduce(groups << (np.arange(width, dtype=np.uint8) * bits), axis=1)
        self.specs.append((self.bytes, bits, alias))
        self.parts.append(packed)
        self.bytes += packed.size
        return -len(self.specs)

    def finish(self):
        self.data = np.concatenate(self.parts) if self.parts else np.empty(0, dtype=np.uint8)
        self.parts.clear()
        spec = np.asarray(self.specs, dtype=np.int32).reshape(-1, 3)
        self.offset, self.bits, self.alias = np.ascontiguousarray(spec.T)
        self.specs.clear()
        width = max(map(len, self.palettes), default=1)
        self.states = np.zeros((len(self.palettes) + 1, width), np.uint16)
        for palette, index in self.palettes.items():
            self.states[index, :len(palette)] = palette
        self.palettes.clear()

    def read(self, rows, cells):
        bits = self.bits[rows]
        bit = cells * bits
        offset = self.offset[rows] + (bit >> 3)
        value = self.data[offset].astype(np.uint16)
        wide = bits == 16
        if wide.any():
            value[wide] |= self.data[offset[wide] + 1].astype(np.uint16) << 8
        small = ~wide
        small_bits = bits[small]
        local = (value[small] >> (bit[small] & 7)) & ((1 << small_bits) - 1)
        value[small] = self.states[self.alias[rows[small]], local]
        return value


class Scene:
    """An immutable render index with sparse 16³ sections and coarser occupancy bins."""

    def __init__(self, source, bounds):
        self.bounds = box_bounds(bounds)
        self.minimum = np.array(self.bounds[:3])
        self.maximum = np.array(self.bounds[3:]) + 1
        self.horizontal = None
        self.chunk_slots = None
        self.chunk_origin = (0, 0)
        self.first_y = self.minimum[1] >> 4
        self.last_y = (self.maximum[1] - 1) >> 4
        palette = {AIR: 0}
        mapped_states = {}
        codes, cols, coarse = {}, {}, {7: {}, 5: {}}
        self.tiles = _TilePool()
        lo, hi = self.maximum.copy(), self.minimum.copy()
        for origin, ids, states in self._sections(source):
            key = tuple(states)
            p = mapped_states.get(key)
            if p is None:
                p = np.array([0 if native.parse(state)[0] in mc.INVISIBLE
                              else palette.setdefault(state, len(palette)) for state in states], dtype=np.uint16)
                if len(mapped_states) < 4096:
                    mapped_states[key] = p
            if not p.any():
                continue
            xs, ys, zs = _overlap_cells(origin, self.bounds)
            if any(s.start >= s.stop for s in (xs, ys, zs)):
                continue
            cx, sy, cz = tuple(value >> 4 for value in origin)
            uniform = xs == ys == zs == slice(0, 16) and len(states) == 1
            if uniform:
                code = int(p[0])
            else:
                region = ids[xs, ys, zs]
                actual = p[region]
                maximum = int(actual.max())
                if not maximum:
                    continue
                if xs == ys == zs == slice(0, 16) and int(actual.min()) == maximum:
                    code = maximum
                else:
                    local = np.zeros((16, 16, 16), dtype=np.uint16)
                    if p[0] != 0:
                        local[xs, ys, zs] = region + 1
                        pal = np.r_[np.uint16(0), p]
                    else:
                        local[xs, ys, zs] = region
                        pal = p
                    code = self.tiles.add(local, pal)
            codes[cx, sy, cz] = code
            cols.setdefault((cx, cz), len(cols) + 1)
            for shift in coarse:
                xx, yy, zz = map(np.int64, origin)
                coarse[shift][int(_key(xx >> shift, yy >> shift, zz >> shift))] = 1
            lo = np.minimum(lo, origin)
            hi = np.maximum(hi, np.add(origin, 16))
        self.palette = list(palette)
        self.tiles.finish()
        self.populated = bool(codes)
        self.minimum = np.maximum(self.minimum, lo)
        self.maximum = np.minimum(self.maximum, hi)
        self.coarse = {shift: _Lookup(keys, dtype=np.uint8) for shift, keys in coarse.items()}
        if not codes:
            self.section_lookup = _Lookup({})
            return
        min_x = min(x for x, z in cols)
        min_z = min(z for x, z in cols)
        w = max(x for x, z in cols) - min_x + 1
        d = max(z for x, z in cols) - min_z + 1
        if w * d <= max(65536, 8 * len(cols)):
            self.horizontal = np.zeros((w, d), np.int32)
            self.chunk_origin = min_x, min_z
            for (cx, cz), cid in cols.items():
                self.horizontal[cx - min_x, cz - min_z] = cid
            self.chunk_slots = np.zeros((len(cols) + 1, self.last_y - self.first_y + 1), np.int32)
            for (cx, sy, cz), code in codes.items():
                self.chunk_slots[cols[cx, cz], sy - self.first_y] = code
        else:
            self.section_lookup = _Lookup({int(_key(np.int64(x), y, np.int64(z))): code
                                           for (x, y, z), code in codes.items()})

    def _sections(self, source):
        bx, by, bz, ex, ey, ez = self.bounds
        sample = (bx & ~15, by & ~15, bz & ~15, ex | 15, ey | 15, ez | 15)
        if isinstance(source, VoxelPatch):
            for part in source:
                key = (part.cx * 16, part.sy * 16, part.cz * 16)
                if all(a <= k <= b for a, k, b in zip(sample[:3], key, sample[3:])):
                    yield key, np.where(part.ids == UNSET, 0, part.ids), source.palette.states
        else:
            reader = source if hasattr(source, 'sections') else GeometryReader(str(source))
            yield from reader.sections(*sample)

    def section_codes(self, x, y, z, *, bounded=False):
        cx, sy, cz = x >> 4, y >> 4, z >> 4
        if self.horizontal is None:
            return self.section_lookup.get(_key(cx, sy, cz))
        ix, iz = cx - self.chunk_origin[0], cz - self.chunk_origin[1]
        iy = sy - self.first_y
        if bounded:
            return self.chunk_slots[self.horizontal[ix, iz], iy]
        w, d = self.horizontal.shape
        good = (ix >= 0) & (ix < w) & (iz >= 0) & (iz < d) & (iy >= 0) & (iy < self.chunk_slots.shape[1])
        result = np.zeros(x.shape, np.int32)
        result[good] = self.chunk_slots[self.horizontal[ix[good], iz[good]], iy[good]]
        return result

    def states(self, x, y, z, code=None):
        result = self.section_codes(x, y, z) if code is None else code.copy()
        mixed = result < 0
        if mixed.any():
            index = ((x[mixed] & 15) << 8) | ((y[mixed] & 15) << 4) | (z[mixed] & 15)
            result[mixed] = self.tiles.read(-result[mixed] - 1, index)
        return result

    def jump(self, x, y, z, code):
        size = np.ones(len(x), np.int32)
        empty = code == 0
        if empty.any():
            xx, yy, zz = x[empty], y[empty], z[empty]
            leaps = np.full(len(xx), 16, np.int32)
            far = self.coarse[7].get(_key(xx >> 7, yy >> 7, zz >> 7)) == 0
            leaps[far] = 128
            close = ~far
            if close.any():
                leaps[close] = np.where(self.coarse[5].get(_key(xx[close] >> 5, yy[close] >> 5, zz[close] >> 5)),
                                        16, 32)
            size[empty] = leaps
        return size


class _Textures(native.Textures):
    def __init__(self, jar):
        if jar is None:
            try:
                super().__init__()
            except FileNotFoundError:
                self.z, self.names, self.cache = None, set(), {}
        else:
            self.z = ZipFile(jar)
            prefix = 'assets/minecraft/textures/block/'
            self.names = {key[len(prefix):-4] for key in self.z.namelist()
                          if key.startswith(prefix) and key.endswith('.png')}
            self.cache = {}


def _boxes(name, props):
    stairs = native.stair_slab_shape(name, props)
    if stairs is not None and not stairs.all():
        return [(*(.5 * cell), *(.5 * (cell + 1))) for cell in np.argwhere(stairs)]
    if name in ('water', 'lava'):
        level = int(props.get('level', 0))
        height = 1.0 if level >= 8 else (8 - level) / 9
        return [(0, 0, 0, 1, height, 1)]
    if name.endswith(('_wall', '_fence', '_pane')) or name == 'iron_bars':
        wall, pane = name.endswith('_wall'), name.endswith('_pane') or name == 'iron_bars'
        inset = 0.4375 if pane else 0.3125 if wall else 0.375
        arms = []
        if not wall or props.get('up', 'true') == 'true':
            arms.append((inset, 0, inset, 1 - inset, 1, 1 - inset))
        for direction, a, b in (('north', (inset, 0), (1 - inset, 0.5)),
                                ('east', (0.5, inset), (1, 1 - inset)),
                                ('south', (inset, 0.5), (1 - inset, 1)),
                                ('west', (0, inset), (0.5, 1 - inset))):
            connection = props.get(direction, 'none')
            if connection not in ('none', 'false'):
                low, high = (0, .875 if connection == 'low' else 1) if wall else (0 if pane else .375,
                                                                                    1 if pane else .9375)
                arms.append((a[0], low, a[1], b[0], high, b[1]))
        return arms
    if name in ('lantern', 'soul_lantern'):
        return [(.3125, 0, .3125, .6875, .5625, .6875)]
    if name.endswith('_chain') or name == 'chain':
        dims = [(0.4, 0.6)] * 3
        dims['xyz'.index(props.get('axis', 'y'))] = (0, 1)
        return [tuple(pair[0] for pair in dims) + tuple(pair[1] for pair in dims)]
    return None


class OpticalGeometry:
    """Palette-indexed collision shapes and optical properties, independent of textures."""

    def __init__(self, palette):
        count = len(palette)
        self.boxes = np.full((count, 8, 6), np.nan, dtype=np.float32)
        self.partial = np.zeros(count, dtype=bool)
        self.opacity = np.ones(count, dtype=np.float32)
        self.opacity[0] = 0
        for i, state in enumerate(palette[1:], 1):
            name, props = native.parse(state)
            if name == 'water':
                self.opacity[i] = .35
            elif name == 'lava':
                self.opacity[i] = .92
            elif name.endswith('_leaves'):
                self.opacity[i] = .89
            elif 'glass' in name or name in ('ice', 'packed_ice'):
                self.opacity[i] = .36 if 'stained' in name else .25
            boxes = _boxes(name, props)
            if boxes is not None:
                self.partial[i] = True
                self.boxes[i, :len(boxes)] = boxes
        self.translucent = (self.opacity > 0) & (self.opacity < 1)
        self.opaque = self.opacity >= .84  # Shadow casting threshold used by the textured renderer.


class Materials(OpticalGeometry):
    def __init__(self, palette, jar=None):
        super().__init__(palette)
        textures = _Textures(jar)
        self.texture = np.zeros((len(palette), 2, 16, 16, 4), dtype=np.float32)
        try:
            for i, state in enumerate(palette[1:], 1):
                name, props = native.parse(state)
                if name == 'water':
                    top = textures.get('water_still', (65, 130, 230))
                    side = textures.get('water_flow', (65, 130, 230))
                elif name == 'lava':
                    top = textures.get('lava_still')
                    side = textures.get('lava_flow')
                elif name.endswith('_leaves'):
                    top = side = textures.get(name, native.FOLIAGE.get(name[:-7], (103, 162, 83)))
                else:
                    top, side = native.cube_textures(textures, name, props)
                top = native.solid_color_tex(native.flat_color(name)) if top is None else top
                side = top if side is None else side
                self.texture[i] = top, side
        finally:
            if textures.z is not None:
                textures.z.close()
        self.mean = self.texture.mean(axis=(2, 3))


def _interval(origin, inverse, parallel, lo, hi):
    a, b = (lo - origin) * inverse, (hi - origin) * inverse
    near = np.where(parallel, -np.inf, np.minimum(a, b))
    far = np.where(parallel, np.inf, np.maximum(a, b))
    allowed = (~parallel | ((origin >= lo) & (origin < hi))).all(axis=-1)
    return near, far, allowed


def _partial_hits(materials, states, x, y, z, origin, inverse, parallel, t, face):
    boxes = materials.boxes[states]
    cells = np.column_stack((x, y, z))[:, None, :]
    with np.errstate(invalid='ignore'):
        near, far, allowed = _interval(origin[:, None, :], inverse[:, None, :], parallel[:, None, :],
                                       cells + boxes[..., :3], cells + boxes[..., 3:])
    enter = near.max(axis=-1)
    leave = far.min(axis=-1)
    legal = allowed & (leave >= np.maximum(enter, t[:, None]) - _EPS)
    distance = np.where(legal, np.maximum(enter, t[:, None]), np.inf)
    closest = distance.argmin(axis=1)
    rows = np.arange(len(t))
    tt = distance[rows, closest]
    hit_face = np.where(enter[rows, closest] >= t - _EPS, near[rows, closest].argmax(axis=1), face)
    return tt, hit_face


def _trace(scene, materials, origins, directions, maximum, *, start=0.0, shadows=False,
           hit_cells=None, start_cells=None, bounds=None):
    """Packet DDA. Large empty cells then sections then voxels, with sub-block intersections."""
    count = len(directions)
    hits = np.zeros(count, np.int32)
    hit_time = np.full(count, np.inf)
    hit_face = np.zeros(count, np.uint8)
    if not scene.populated:
        return hits, hit_time, hit_face
    low, high = scene.minimum, scene.maximum
    if bounds is not None:
        low = np.maximum(low, bounds[:3])
        high = np.minimum(high, np.add(bounds[3:], 1))
        if (low >= high).any():
            return hits, hit_time, hit_face
    origins = np.broadcast_to(origins, directions.shape)
    parallel = np.abs(directions) < 1e-12
    inverse = np.divide(1.0, directions, out=np.zeros_like(directions), where=~parallel)
    near, far, valid = _interval(origins, inverse, parallel, low, high)
    entry = np.maximum(near.max(axis=1), start)
    exit_at = np.minimum(far.min(axis=1), maximum)
    active = np.flatnonzero(valid & (entry < exit_at))
    t, face = entry[active], near[active].argmax(axis=1)
    origin, ray, inv, par = origins[active], directions[active], inverse[active], parallel[active]
    positive = ray > 0
    cell = np.floor(origin + (t[:, None] + _EPS) * ray).astype(np.int32)
    if start_cells is not None:
        cell = start_cells[active]
    cell = cell.clip(low, high - 1).astype(np.int32, copy=False)
    while len(active):
        x, y, z = cell.T
        code = scene.section_codes(x, y, z, bounded=True)
        states = scene.states(x, y, z, code)
        visible = materials.opaque[states] if shadows else states != 0
        partial = visible & materials.partial[states]
        if partial.any():
            tt, ff = _partial_hits(materials, states[partial], x[partial], y[partial], z[partial], origin[partial],
                                   inv[partial], par[partial], t[partial], face[partial])
            face[partial] = ff
            finite = np.isfinite(tt)
            visible[partial] = finite & (tt < exit_at[active[partial]])
            t[partial] = np.where(finite, tt, t[partial])
        if visible.any():
            take = active[visible]
            hits[take], hit_time[take] = states[visible], t[visible]
            if hit_cells is not None:
                hit_cells[take] = cell[visible]
            normal_axis = face[visible]
            hit_face[take] = normal_axis * 2 + ~positive[visible, normal_axis]
            remaining = ~visible
            active = active[remaining]
            if not len(active):
                break
            cell, code = cell[remaining], code[remaining]
            origin, ray, inv, par = origin[remaining], ray[remaining], inv[remaining], par[remaining]
            positive = positive[remaining]
        size = scene.jump(*cell.T, code)
        boundary = (cell // size[:, None] + positive) * size[:, None]
        following = np.where(par, np.inf, (boundary - origin) * inv)
        axis = following.argmin(axis=1)
        following_t = following[np.arange(len(active)), axis]
        keep = following_t + _EPS < exit_at[active]
        # Set crossed coordinates from integer grid boundaries. A time epsilon
        # alone cannot cross a face on nearly parallel, negative-going rays.
        if keep.all():
            keep = slice(None)
        crossed = following[keep] == following_t[keep, None]
        at = np.floor(origin[keep] + following_t[keep, None] * ray[keep]).astype(np.int32)
        bin_low = (cell[keep] // size[keep, None]) * size[keep, None]
        cell = np.where(crossed, boundary[keep] - ~positive[keep], at.clip(bin_low, bin_low + size[keep, None] - 1))
        cell = cell.clip(low, high - 1)
        t, face = following_t[keep], axis[keep]
        active, origin, ray, inv, par, positive = (a[keep] for a in (active, origin, ray, inv, par, positive))
    return hits, hit_time, hit_face


def _next_voxel(cells, origins, rays):
    positive = rays > 0
    boundary = cells + positive
    exits = np.divide(boundary - origins, rays, out=np.full_like(rays, np.inf), where=np.abs(rays) >= 1e-12)
    time = exits.min(axis=1)
    adjacent = cells + (exits == time[:, None]) * np.sign(rays).astype(np.int32)
    return time, adjacent


def _optical_packets(scene, optics, origins, directions, maximum):
    """Yield ray indices, state IDs, exact visited cells and depths through the first opaque hit."""
    origins = np.broadcast_to(origins, directions.shape)
    limits = np.broadcast_to(maximum, (len(directions),))
    active = np.arange(len(directions))
    start, adjacent = 0.0, None
    while len(active):
        cells = np.empty((len(active), 3), np.int32)
        ids, depths, _ = _trace(scene, optics, origins[active], directions[active], limits[active],
                                start=start, start_cells=adjacent, hit_cells=cells)
        hit = ids != 0
        if not hit.any():
            return
        yield active[hit], ids[hit], cells[hit], depths[hit]
        through = hit & optics.translucent[ids]
        active = active[through]
        start, adjacent = _next_voxel(cells[through], origins[active], directions[active])
        # The outer exit can round just below the scene's slab distance. Never clamp
        # an already-exited ray back into the same translucent boundary voxel.
        inside = ((adjacent >= scene.minimum) & (adjacent < scene.maximum)).all(axis=1)
        active, start, adjacent = active[inside], start[inside], adjacent[inside]


def trace_rays(scene, optics, origins, directions, max_distance=np.inf):
    """Return ordered optical hits per ray. Depth is distance from its origin in blocks."""
    rays = np.atleast_2d(np.asarray(directions, dtype=float))
    lengths = np.linalg.norm(rays, axis=1, keepdims=True)
    if rays.shape[1] != 3 or not np.isfinite(lengths).all() or (lengths == 0).any():
        raise ValueError('Expected finite nonzero XYZ directions')
    origins = np.asarray(origins, dtype=float)
    if origins.shape not in ((3,), (1, 3), rays.shape) or not np.isfinite(origins).all() or not max_distance > 0:
        raise ValueError('Expected finite origins and positive max_distance')
    results = [dict(first_hit=None, translucent_hits=[], solid_hit=None) for _ in rays]
    for indices, ids, cells, depths in _optical_packets(scene, optics, origins, rays / lengths, max_distance):
        for i, state, xyz, depth in zip(indices, ids, cells, depths):
            hit = dict(world_xyz=xyz.tolist(), state=scene.palette[state], depth=float(depth))
            result = results[i]
            if result['first_hit'] is None:
                result['first_hit'] = hit
            if optics.translucent[state]:
                result['translucent_hits'].append(hit)
            else:
                result['solid_hit'] = hit
    return results


@dataclass(frozen=True)
class Light:
    azimuth: float = 315
    elevation: float = 38
    fog_distance: float = 4200
    fog_height: float = 320
    shadows: bool = True
    ambient_occlusion: bool = True

    def __post_init__(self):
        if not 0 < self.elevation <= 90 or not math.isfinite(self.azimuth):
            raise ValueError('Sun elevation must be in (0, 90] and azimuth finite')
        if self.fog_distance <= 0 or self.fog_height <= 0:
            raise ValueError('Fog distances must be positive')

    @property
    def sun(self):
        a, e = map(math.radians, (self.azimuth, self.elevation))
        return np.array((math.sin(a) * math.cos(e), math.sin(e), -math.cos(a) * math.cos(e)))


def fog_amount(distance, y, light):
    height = np.exp(-np.maximum(y - 48, 0) / light.fog_height)
    return 1.0 - np.exp(-np.asarray(distance) / light.fog_distance * (.50 + .5 * height))


def ambient_occlusion(scene, materials, points, face):
    axes = face >> 1
    normal = _NORMALS[face]
    front = np.floor(points + normal * (.5 + _EPS)).astype(np.int32)
    u, v = (axes + 1) % 3, (axes + 2) % 3
    rows = np.arange(len(points))
    result = np.zeros(len(points), np.float32)
    for i, j in _SAMPLES:
        near = front.copy()
        near[rows, u] += i
        near[rows, v] += j
        occupied = materials.opaque[scene.states(*near.T)]
        result += occupied * (1.0 if i == 0 or j == 0 else .58)
    return 1.0 - result * .060


def _sunlit(scene, materials, points, face, direction):
    # At most one visibility ray per quadrant of a visible block face. Origins
    # are quantized on the face only, so rays cannot cross thin geometry to start.
    codes = np.column_stack((np.floor((points - _NORMALS[face] * _EPS) * 2).astype(np.int64), face))
    _, first, remap = np.unique(codes, return_index=True, return_inverse=True, axis=0)
    hit, _, _ = _trace(scene, materials, points[first] + _NORMALS[face[first]] * 2e-5,
                      np.broadcast_to(direction, (len(first), 3)), np.inf, shadows=True)
    return (hit == 0)[remap]


def _paint(scene, materials, origins, rays, background, distance, light, detail_scale, *, orthographic=False):
    size = len(rays)
    origins = np.broadcast_to(origins, rays.shape)
    colors = np.zeros((size, 3), dtype=np.float32)
    transmission = np.ones(size, dtype=np.float32)
    t_start = np.zeros(size)
    active = np.arange(size)
    texture = materials.texture
    solar = light.sun
    for _ in range(5):
        if not len(active):
            break
        shot = rays[active]
        eye = origins[active]
        ids, time, faces = _trace(scene, materials, eye, shot, distance, start=t_start[active])
        any_hit = ids != 0
        if not any_hit.any():
            break
        active, ids, shot, eye, time, faces = (a[any_hit] for a in (active, ids, shot, eye, time, faces))
        points = eye + time[:, None] * shot
        sides = faces >> 1
        norm = _NORMALS[faces]
        vertical = sides == 1
        frac = points - np.floor(points)
        tex_u = np.where(sides == 0, frac[:, 2], frac[:, 0])
        tex_v = np.where(vertical, frac[:, 2], 1.0 - frac[:, 1])
        sampling = texture[ids, ~vertical * 1, np.minimum((tex_v * 16).astype(int), 15),
                           np.minimum((tex_u * 16).astype(int), 15)]
        detail = np.clip((detail_scale if orthographic else detail_scale / np.maximum(time, .1)) - .40,
                         0, 1)
        mean = materials.mean[ids, ~vertical * 1]
        texel = mean + (sampling - mean) * np.asarray(detail)[..., None]
        direct = np.maximum(0, (norm * solar).sum(axis=1))
        sun = direct > 0
        if light.shadows and sun.any():
            direct[sun] *= _sunlit(scene, materials, points[sun], faces[sun], solar)
        ao = ambient_occlusion(scene, materials, points, faces) if light.ambient_occlusion else 1
        skylight = np.where(vertical, np.where(faces == 3, 1.11, .69), .97) * ao
        daylight = ((np.array((.50, .60, .75)) * skylight[:, None])
                    + direct[:, None] * np.array((.72, .64, .50)))
        color = texel[:, :3] * daylight
        fog = fog_amount(time, points[:, 1], light)
        if orthographic:
            fog *= .6
        color = color * (1 - fog[:, None]) + np.array((179, 199, 219)) * fog[:, None]
        alpha = np.where(materials.opacity[ids] == 1, 1,
                         materials.opacity[ids] * np.maximum(.48, texel[:, 3] / 255))
        colors[active] += color * (transmission[active] * alpha)[:, None]
        transmission[active] *= 1 - alpha
        keep = transmission[active] >= .045
        if not keep.any():
            break
        # Resume at the first adjacent voxel, avoiding duplicate faces of one transparent block.
        voxel = np.floor(points + shot * (2 * _EPS))
        exit_time, _ = _next_voxel(voxel, eye, shot)
        t_start[active] = exit_time + 4 * _EPS
        active = active[keep]
    return np.clip(colors + background * transmission[:, None], 0, 255).astype(np.uint8)


def _camera(camera):
    eye = np.asarray(camera.get('eye', camera.get('position')), dtype=float)
    target = np.asarray(camera.get('target'), dtype=float)
    if eye.shape != (3,) or target.shape != (3,) or not np.isfinite((eye, target)).all():
        raise ValueError('Camera requires finite eye and target XYZ coordinates')
    fov, distance = float(camera.get('fov', 50)), float(camera.get('max_distance', np.inf))
    if not 4 <= fov <= 140 or not distance > 0:
        raise ValueError('Camera fov must be 4–140 degrees and max_distance positive')
    forward = target - eye
    if not np.linalg.norm(forward):
        raise ValueError('Camera eye and target must differ')
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, (0, 1, 0) if abs(forward[1]) < .999 else (0, 0, 1))
    right /= np.linalg.norm(right)
    return eye, forward, right, np.cross(right, forward), math.tan(math.radians(fov) / 2), distance


def _background(first, last, width, height):
    fraction = np.arange(first, last, dtype=np.float32) / max(1, height - 1)
    sky = np.array((89, 142, 205)) * (1 - fraction[:, None]) + np.array((219, 231, 240)) * fraction[:, None]
    return np.repeat(sky, width, axis=0)


def perspective_rays(camera, width, height, pixels=None, *, first=0, last=None):
    """Pixel-center rays in top-left image coordinates, for selected pixels or a row band."""
    if any(type(n) != int or n < 1 for n in (width, height)):
        raise ValueError('Expected positive integer viewport dimensions')
    eye, forward, right, up, spread, _ = _camera(camera)
    if pixels is None:
        last = height if last is None else last
        if not 0 <= first <= last <= height:
            raise ValueError('Row band outside viewport')
        x = np.arange(width)[None, :]
        y = np.arange(first, last)[:, None]
    else:
        xy = np.atleast_2d(np.asarray(pixels))
        if (xy.ndim != 2 or xy.shape[1] != 2 or xy.dtype.kind not in 'iu' or
                (xy < 0).any() or (xy >= [width, height]).any()):
            raise ValueError('Expected integer pixels inside viewport')
        x, y = xy.T
    u = ((x + .5) / width * 2 - 1) * spread
    v = (1 - (y + .5) / height * 2) * spread * height / width
    rays = (forward + u[..., None] * right + v[..., None] * up).reshape(-1, 3)
    return eye, rays / np.linalg.norm(rays, axis=1, keepdims=True)


class Renderer:
    def __init__(self, source, bounds, *, client_jar=None, light=None):
        self.scene = source if isinstance(source, Scene) else Scene(source, bounds)
        self.materials = Materials(self.scene.palette, client_jar)
        self.light = light if light is not None else Light()

    def _render(self, width, height, ssaa, rays, scale, distance, orthographic):
        if (type(width) is not int or type(height) is not int or min(width, height) < 1
                or ssaa not in (1, 2)):
            raise ValueError('Render dimensions must be positive integers and ssaa must be 1 or 2')
        full = Image.new('RGB', (width, height))
        pixels = width * ssaa
        rows = height * ssaa
        band = max(4, _MAX_PAINT_RAYS // pixels // ssaa)
        for y0 in range(0, height, band):
            y1 = min(y0 + band, height)
            halo = 3 if ssaa == 2 else 0
            start, end = max(0, y0 - halo), min(height, y1 + halo)
            first, last = start * ssaa, end * ssaa
            origins, direction = rays(first, last, pixels, rows)
            background = _background(first, last, pixels, rows)
            # Keep the Lanczos halo intact in the RGB tile, but bound the heavier tracing arrays.
            result = np.empty((len(direction), 3), dtype=np.uint8)
            for offset in range(0, len(direction), _MAX_PAINT_RAYS):
                batch = slice(offset, offset + _MAX_PAINT_RAYS)
                eye = origins if origins.ndim == 1 else origins[batch]
                result[batch] = _paint(self.scene, self.materials, eye, direction[batch], background[batch],
                                       distance, self.light, scale * ssaa, orthographic=orthographic)
            tile = Image.fromarray(result.reshape(last - first, pixels, 3))
            if ssaa == 2:
                tile = tile.resize((width, end - start), Image.Resampling.LANCZOS)
            full.paste(tile.crop((0, y0 - start, width, y1 - start)), (0, y0))
        return full

    def preview(self, view, camera=None, *, width=480, height=270):
        """Fast framing pass. Report the sampling grid separately from the output size."""
        from copy import copy
        from dataclasses import replace

        sketch = copy(self)
        sketch.light = replace(self.light, shadows=False, ambient_occlusion=False)
        scale = 0.5 if width * height >= 480 * 270 else 1.0
        w, h = max(1, round(width * scale)), max(1, round(height * scale))
        img = (
            sketch.perspective(camera, width=w, height=h)
            if view == 'perspective'
            else sketch.elevation(view, width=w, height=h)
        )
        return img.resize((width,height),Image.Resampling.BILINEAR),(w,h)

    def perspective(self, camera, *, width=1600, height=900, ssaa=1):
        if type(width) is not int or not 1 <= width <= 4096:
            raise ValueError('Perspective width must be an integer between 1 and 4096')
        *_, spread, limit = _camera(camera)

        def rays(first, last, w, h):
            return perspective_rays(camera, w, h, first=first, last=last)

        return self._render(width, height, ssaa, rays, width / (2 * spread), limit, False)

    def elevation(self, view, *, width=1600, height=900, ssaa=1, padding=.035):
        if view not in _VIEWS or not 0 <= padding < .5:
            raise ValueError('Elevation requires north, south, east, west or top and padding from 0 to .5')
        axis, sign = _VIEWS[view]
        lo, hi = np.asarray(self.scene.bounds[:3]), np.asarray(self.scene.bounds[3:]) + 1
        u_axis, v_axis = (0, 2) if axis == 1 else (2 - axis, 1)
        right_sign = -1 if view in ('north', 'east') else 1
        up_sign = -1 if view == 'top' else 1
        center = (lo + hi) * .5
        fit = (1 - padding * 2) * min(width / (hi[u_axis] - lo[u_axis]), height / (hi[v_axis] - lo[v_axis]))

        def rays(first, last, w, h):
            scale = fit * w / width
            u = center[u_axis] + right_sign * ((np.arange(w) + .5) - w / 2) / scale
            v = center[v_axis] + up_sign * (h / 2 - (np.arange(first, last) + .5)) / scale
            origin = np.zeros((last - first, w, 3), dtype=float)
            origin[..., axis] = hi[axis] + 1 if sign > 0 else lo[axis] - 1
            origin[..., u_axis] = u[None, :]
            origin[..., v_axis] = v[:, None]
            direction = np.zeros(3)
            direction[axis] = -sign
            origin = origin.reshape(-1, 3)
            return origin, np.broadcast_to(direction, origin.shape)

        return self._render(width, height, ssaa, rays, fit, np.inf, True)


def camera_suite(bounds):
    """Default wide views for site overview and asset turntables."""
    box = box_bounds(bounds)
    target = tuple((a + b + 1) / 2 for a, b in zip(box[:3], box[3:]))
    x, y, z = target
    span = max(b - a + 1 for a, b in zip(box[:3], box[3:]))
    cameras = {}
    for name, dx, dz in (('southeast', 1, 1), ('southwest', -1, 1), ('northeast', 1, -1), ('northwest', -1, -1)):
        cameras[name] = {'eye': [x + span * 1.20 * dx, y + span * .46, z + span * 1.20 * dz],
                         'target': target, 'fov': 48}
    return cameras


def asset_turntable(renderer, *, size=400, ssaa=1):
    collage = Image.new('RGB', (2 * size, 2 * size))
    for i, camera in enumerate(camera_suite(renderer.scene.bounds).values()):
        collage.paste(renderer.perspective(camera, width=size, height=size, ssaa=ssaa), (i % 2 * size, i // 2 * size))
    return collage


def megacity_overview(renderer, *, width=1600, height=900, ssaa=1):
    images = {view: renderer.elevation(view, width=width, height=height, ssaa=ssaa) for view in _VIEWS}
    images['hero'] = renderer.perspective(camera_suite(renderer.scene.bounds)['southeast'],
                                          width=width, height=height, ssaa=ssaa)
    return images
