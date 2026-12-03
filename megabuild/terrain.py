"""Terrain at section resolution, with warped cliffs and solid foundation contact."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import product
import math

import numpy as np

from .anvil import MIN_Y, MAX_Y, SECTION_SHAPE, UNSET, Palette, SparseSection, block_y
from .urban import contour_scale
from .geometry import VoxelPatch, box_bounds


def _hash(x, y, z, seed):
    def mix(values, coefficient):
        return np.multiply(np.asarray(values, dtype=np.int64).astype(np.uint32), np.uint32(coefficient))

    h = mix(x, 0x8DA6B343) ^ mix(y, 0xD8163841) ^ mix(z, 0xCB1AB31F) ^ np.uint32(seed & 0xFFFFFFFF)
    h ^= h >> 16
    h = np.multiply(h, np.uint32(0x7FEB352D))
    h ^= h >> 15
    h = np.multiply(h, np.uint32(0x846CA68B))
    h ^= h >> 16
    return h.astype(np.float64) * (2.0 / 4294967295.0) - 1.0


def _smooth(t):
    return t * t * (3.0 - 2.0 * t)


def noise(x, z, *, y=None, seed=0):
    """Deterministic vectorized value noise in two or three dimensions."""
    coords = [np.asarray(x), np.asarray(z)] if y is None else [np.asarray(x), np.asarray(y), np.asarray(z)]
    cells = [np.floor(c).astype(np.int64) for c in coords]
    fractions = [_smooth(c - i) for c, i in zip(coords, cells)]
    value = 0.0
    for bits in product((0, 1), repeat=len(cells)):
        indices = [cell + bit for cell, bit in zip(cells, bits)]
        weight = math.prod(t if bit else 1.0 - t for t, bit in zip(fractions, bits))
        if y is None:
            indices.insert(1, 0)
        value = value + weight * _hash(*indices, seed)
    return value


def fbm(x, z, *, y=None, seed=0, octaves=4, ridged=False):
    total, weight, scale = 0.0, 0.0, 1.0
    for octave in range(octaves):
        n = noise(x * scale, z * scale, y=None if y is None else y * scale, seed=seed + octave * 117)
        if ridged:
            n = (1.0 - np.abs(n)) ** 2
        amplitude = 0.5 ** octave
        total = total + amplitude * n
        weight += amplitude
        scale *= 2.0
    return total / weight


@dataclass(frozen=True, slots=True)
class Terrace:
    x: float
    z: float
    y: int
    radius_x: float
    radius_z: float
    shoulder: float = 0.0
    taper: float = 0.0
    blend_width: float | None = None

    @property
    def blend(self):
        # Before contour shaping, shoulder controlled only the slope transition.
        if self.blend_width is not None:
            return self.blend_width
        return self.shoulder if not self.taper and self.shoulder > 0 else 0.2

    def radius(self, x, z):
        v = (z - self.z) / self.radius_z
        shape = self.shoulder if self.taper or self.blend_width is not None else 0.0
        return np.hypot((x-self.x)/(self.radius_x*contour_scale(v,self.taper,shape)),v)

    def __post_init__(self):
        block_y(self.y)
        if self.taper or self.blend_width is not None:
            if not -0.5 <= self.shoulder <= 0.5:
                raise ValueError('Contour shoulder must be between -0.5 and 0.5')
        elif not self.shoulder >= 0:
            raise ValueError('Legacy terrace shoulder must be nonnegative')
        if min(self.radius_x, self.radius_z, self.blend) <= 0 or not -.65 <= self.taper <= .65:
            raise ValueError('Terrace needs positive radii and blend width, and taper between -0.65 and 0.65')


@dataclass(frozen=True, slots=True)
class Channel:
    """Carve an incised channel along XYZ control points tracking the channel bed."""

    path: tuple
    half_width: float
    depth: float
    wall_slope: float = 0.25

    def __post_init__(self):
        if (len(self.path) < 2 or any(len(point) != 3 for point in self.path)
                or self.half_width <= 0 or self.depth < 1 or self.wall_slope < 0):
            raise ValueError('Channel needs a path, positive dimensions and nonnegative wall slope')
        if any((a[0], a[2]) == (b[0], b[2]) for a, b in zip(self.path, self.path[1:])):
            raise ValueError('Adjacent channel points must differ horizontally')

    def sdf(self, x, y, z):
        distance = float('inf')
        for (ax, ay, az), (bx, by, bz) in zip(self.path, self.path[1:]):
            dx, dz = bx - ax, bz - az
            t = np.clip(((x - ax) * dx + (z - az) * dz) / (dx * dx + dz * dz), 0.0, 1.0)
            dy = y - (ay + t * (by - ay))
            lateral = np.hypot(x - (ax + t * dx), z - (az + t * dz))
            side = lateral - self.half_width - np.clip(dy, 0, self.depth) * self.wall_slope
            distance = np.minimum(distance, np.maximum(side, -dy))
        return distance


@dataclass(frozen=True, slots=True)
class ContourBench:
    """Flat cut-and-fill bench with a continuous, arcaded retaining edge."""

    x: int
    z: int
    y: int
    radius_x: int
    radius_z: int
    height: int
    depth: int = 12
    bay: int = 23
    stories: int = 2
    taper: float = 0.0
    shoulder: float = 0.

    def __post_init__(self):
        block_y(self.y)
        if (not -.65<=self.taper<=.65 or not -.5<=self.shoulder<=.5 or not 1 <= self.stories <= 6 or self.height < 8 * self.stories
                or not 3 <= self.depth < min(self.radius_x, self.radius_z)
                or self.bay < 9):
            raise ValueError('Invalid dimensions for a contour bench and retaining gallery')

    def inset(self, x, z):
        v = (z - self.z) / self.radius_z
        u = (x - self.x) / (self.radius_x * contour_scale(v, self.taper, self.shoulder))
        return (1-np.hypot(u,v))*min(self.radius_x,self.radius_z)

    def facing(self, x, y, z):
        inset = self.inset(x, z)
        length = 2 * math.pi * math.sqrt(self.radius_x * self.radius_z)
        bays = max(4, round(length / self.bay))
        v = (z - self.z) / self.radius_z
        angle = np.arctan2(v,(x-self.x)/(self.radius_x*contour_scale(v,self.taper,self.shoulder)))
        phase = np.mod(angle * (bays / (2 * math.pi)), 1.0)
        local = (y - self.y + self.height) * self.stories / self.height
        level = local % 1.0
        opening = np.abs(phase - .5) < .33
        arch = .48 + .37 * np.sqrt(np.maximum(0, 1 - ((phase - .5) / .33) ** 2))
        band = (inset >= 0) & (inset < self.depth) & (local >= 0) & (local <= self.stories)
        passage = ((inset >= 3) & (level < .83)) | (opening & (level < arch))
        hole = band & passage & (level > .13) & (inset < self.depth - 2)
        trim = (level < .14) | (level > .88) | (opening & (abs(level - arch) < .055))
        return band, hole, trim


class TerrainField:
    """Finite mountain made of warped rock strata and locally carved terraces."""

    def __init__(self, bounds, *, seed=0, relief=None, terraces=(), channels=(), benches=(), talus=0.15):
        self.bounds = box_bounds(bounds)
        x0, y0, z0, x1, y1, z1 = self.bounds
        block_y(y0)
        block_y(y1)
        self.seed, self.talus = int(seed), float(talus)
        self.terraces, self.channels = tuple(terraces), tuple(channels)
        self.benches = tuple(sorted(benches, key=lambda bench: bench.y))
        if any(not y0 <= bench.y <= y1 for bench in self.benches):
            raise ValueError('Bench elevations must fit the terrain bounds')
        self.center = ((x0 + x1) / 2, (z0 + z1) / 2)
        self.radii = (max(1, (x1 - x0 + 1) / 2), max(1, (z1 - z0 + 1) / 2))
        self.relief = y1 - y0 if relief is None else relief
        if self.relief <= 0 or self.relief > y1 - y0 or not 0 <= self.talus <= 1:
            raise ValueError('Terrain relief or talus is outside the available range')
        self.undulation = min(13.0, 0.06 * self.relief)
        self._column_data = lru_cache(maxsize=128)(self._column_data)
        self._ground_chunk = lru_cache(maxsize=128)(self._ground_chunk)

    def height(self, x, z):
        x, z = np.asarray(x), np.asarray(z)
        seed = self.seed
        x0, floor, z0, x1, ceiling, z1 = self.bounds
        cx, cz = self.center
        rx, rz = self.radii
        u, v = (x - cx) / rx, (z - cz) / rz
        warped_x = u + 0.095 * fbm(u * 3.1, v * 3.1, seed=seed + 104, octaves=3)
        warped_z = v + 0.095 * fbm(u * 3.1, v * 3.1, seed=seed + 169, octaves=3)
        dist = np.hypot(warped_x, warped_z)
        rim = 1.0 - _smooth(np.clip((dist - 0.22) / 0.81, 0, 1))
        abrupt = 1.0 - _smooth(np.clip((dist - 0.46) / 0.29, 0, 1))
        ridge = fbm(u * 3.7, v * 3.7, seed=seed + 331, ridged=True)
        erosion = np.maximum(0, fbm(u * 9.6, v * 5.5, seed=seed + 419))
        rubble = np.maximum(0, 1 - np.abs(dist - 0.79) / 0.23) * ridge
        height = floor - 1 + self.relief * (0.38 * rim + 0.44 * abrupt
                                           + 0.25 * ridge * rim - 0.19 * erosion * abrupt
                                           + self.talus * rubble)
        for terrace in self.terraces:
            radius = terrace.radius(x, z)
            shoulder = _smooth(np.clip((1.0 + terrace.blend - radius) / terrace.blend, 0, 1))
            height = height * (1 - shoulder) + terrace.y * shoulder
        inside = (x >= x0) & (x <= x1) & (z >= z0) & (z <= z1) & (dist < 1.04)
        for bench in self.benches:
            on_bench = bench.inset(x, z) >= 0
            height = np.where(on_bench, bench.y, height)
            inside |= on_bench & (x >= x0) & (x <= x1) & (z >= z0) & (z <= z1)
        return np.where(inside, np.minimum(height, ceiling), floor - 1)

    def sdf(self, x, y, z, *, height=None):
        """Negative inside the rock, with a three-dimensional cliff and channel cuts."""
        if height is None:
            height = self.height(x, z)
        x0, floor, z0, x1, ceiling, z1 = self.bounds
        roughness = self.undulation * fbm(np.asarray(x) / 23, np.asarray(z) / 23, y=np.asarray(y) / 29,
                                           seed=self.seed + 710, octaves=3)
        # Keep plateau floors walkable while leaving the transition weathered.
        for terrace in self.terraces:
            r = terrace.radius(x, z)
            roughness = roughness * _smooth(np.clip((r - 0.75) / 0.35, 0, 1))
        for bench in self.benches:
            roughness = np.where(bench.inset(x, z) >= 0, 0, roughness)
        value = np.maximum(y - height + roughness, floor - y)
        value = np.maximum(value, y - ceiling)
        value = np.where((height < floor) | (x < x0) | (x > x1) | (z < z0) | (z > z1), np.inf, value)
        for channel in self.channels:
            value = np.maximum(value, -channel.sdf(x, y, z))
        return value

    def _column_data(self, cx, cz):
        x = 16 * cx + np.arange(16)[:, None, None]
        z = 16 * cz + np.arange(16)[None, None, :]
        return x, z, self.height(x, z)

    def _occupied(self, x, y, z, height):
        if not self.channels and y.max() < height.min() - self.undulation:
            return np.ones(np.broadcast_shapes(x.shape, y.shape, z.shape), bool)
        return self.sdf(x, y, z, height=height) <= 0

    def _ground_chunk(self, cx, cz):
        x, z, height = self._column_data(cx, cz)
        floor, ceiling = self.bounds[1], self.bounds[4]
        empty = floor - 1
        tops = np.full((16, 16), empty, dtype=np.int16)
        possible = height[:, 0, :] >= floor
        max_y = min(ceiling, math.floor(height.max() + self.undulation))
        for sy in range(max_y >> 4, (floor >> 4) - 1, -1):
            first, last = max(sy * 16, floor), min(sy * 16 + 15, max_y)
            y = np.arange(last, first - 1, -1)[None, :, None]
            solid = self._occupied(x, y, z, height)
            take = possible & (tops == empty) & solid.any(axis=1)
            tops[take] = (last - solid.argmax(axis=1))[take]
            if np.all((tops != empty) | ~possible):
                break
        return tops

    def ground_at(self, x, z):
        top = int(self._ground_chunk(x >> 4, z >> 4)[x & 15, z & 15])
        return top if top >= self.bounds[1] else None

    def solid_section(self, origin):
        """Return the terrain mask for a section-aligned XYZ origin."""
        x0, y0, z0 = origin
        x, z, height = self._column_data(x0 >> 4, z0 >> 4)
        y = np.arange(y0, y0 + 16)[None, :, None]
        base = self._occupied(x, y, z, height) & (y >= self.bounds[1]) & (y <= self.bounds[4])
        if not self.benches or not base.any():
            return base

        mask = base.copy()
        for bench in self.benches:
            if y0 > bench.y or y0 + 15 < bench.y - bench.height:
                continue
            inset = bench.inset(x, z)
            if not ((inset >= 0) & (inset < bench.depth)).any():
                continue
            # A higher retaining wall can fill an earlier gallery inside the original rock.
            edge, vault, _ = bench.facing(x, y, z)
            mask[base & edge] = True
            mask[base & vault] = False
        return mask

    def sections(self, palette=None):
        """Yield the same terrain used by ground_at, retaining only one chunk at a time."""
        if palette is None:
            raise TypeError('Terrain sections require the destination Palette')
        x0, floor, z0, x1, ceiling, z1 = self.bounds
        stone, tuff, andesite, calcite, moss, grass, dirt, gravel = map(palette.id, (
            'stone', 'tuff', 'andesite', 'calcite', 'moss_block', 'grass_block', 'coarse_dirt', 'gravel'))
        stone_interior = np.full(SECTION_SHAPE, stone, dtype=np.uint16)
        stone_interior.flags.writeable = False
        ashlar, banding = map(palette.id, ('sandstone', 'polished_andesite')) if self.benches else (0, 0)
        for cx in range(x0 >> 4, (x1 >> 4) + 1):
            for cz in range(z0 >> 4, (z1 >> 4) + 1):
                x, z, h = self._column_data(cx, cz)
                tops = self._ground_chunk(cx, cz)[:, None, :]
                top_max = int(tops.max())
                if top_max < floor:
                    continue
                apron = self.height(16 * cx + np.arange(-1, 17)[:, None, None],
                                    16 * cz + np.arange(-1, 17)[None, None, :])
                dx = apron[2:, :, 1:-1] - apron[:-2, :, 1:-1]
                dz = apron[1:-1, :, 2:] - apron[1:-1, :, :-2]
                slope = 0.5 * np.hypot(dx, dz)
                vegetation = fbm(x / 17, z / 17, seed=self.seed + 12, octaves=3)
                # The visible weathered crust stays three-dimensional. A full
                # section deep below it can reuse one immutable stone array.
                interior = min(int(tops.min()) - 48, float(h.min()) - self.undulation)
                nearby = []
                for bench in self.benches:
                    inset = bench.inset(x, z)
                    if ((inset >= 0) & (inset < bench.depth)).any():
                        nearby.append(bench)
                for sy in range(floor >> 4, (min(ceiling, top_max) >> 4) + 1):
                    facing = [b for b in nearby if sy * 16 <= b.y and sy * 16 + 15 >= b.y - b.height]
                    if not facing and not self.channels and sy * 16 >= floor and sy * 16 + 15 < interior:
                        yield SparseSection(cx, sy, cz, stone_interior)
                        continue
                    y = sy * 16 + np.arange(16)[None, :, None]
                    solid = self._occupied(x, y, z, h) & (y >= floor) & (y <= ceiling)
                    if not solid.any():
                        continue
                    depth = tops - y
                    veins = noise(x / 9 + y / 39, z / 11, y=y / 7, seed=self.seed + 91)
                    banded = np.sin(y / 5.6 + x / 47 + z / 55 + veins * 1.4)
                    surface = np.where(veins > 0.57, calcite, np.where(veins > 0.13, andesite, tuff))
                    surface = np.where((slope < 0.8) & (vegetation > -0.17), grass, surface)
                    surface = np.where((slope < 1.8) & (slope >= 0.8) & (vegetation > 0.24), moss, surface)
                    surface = np.where((slope < 1.5) & (vegetation < -0.39), gravel, surface)
                    rock = np.where(banded > 0.63, andesite, np.where(veins < -0.16, tuff, stone))
                    ids = np.broadcast_to(np.where(depth <= 0, surface,
                                                   np.where((depth <= 3) & (surface == grass), dirt, rock)),
                                          SECTION_SHAPE)
                    ids = np.where(solid, ids, UNSET).astype(np.uint16)
                    for bench in facing:
                        edge, vault, trim = bench.facing(x, y, z)
                        ids[solid & edge] = np.broadcast_to(np.where(trim, banding, ashlar), SECTION_SHAPE)[solid & edge]
                        ids[solid & vault] = 0
                    yield SparseSection(cx, sy, cz, ids)


def cut_stair_clearance(patch, terrain, feature, *, headroom=4, shoulder=2,
                        retaining='polished_andesite', ceiling_clamp=None, existing=None):
    """Cut the full stair section to grade and face both retained banks."""
    if headroom < 4 or shoulder < 1:
        raise ValueError('Road cuts need four blocks of headroom and room for their shoulders')
    cells = feature['cells']
    if len(cells) < 2:
        raise ValueError('A cut needs a straight flight with two distinct steps')
    dx = int(cells[-1][0] != cells[0][0])
    dz = int(cells[-1][2] != cells[0][2])
    if dx + dz != 1:
        raise ValueError('Cut each straight flight separately')
    spans = []
    cross = 0 if dz else 2
    steps = list(zip(cells, feature['treads'], strict=True))
    for (_, y, _), _ in steps:
        block_y(y)
        block_y(y + headroom)
    capped = set()
    overhead = existing if existing is not None else patch
    strata = (*getattr(terrain, 'benches', ()), *getattr(terrain, 'terraces', ()))

    def cut_top(xx, y, zz, grade):
        top = min(MAX_Y, max(y + headroom, grade if grade is not None else y))
        limit = ceiling_clamp(xx, y, zz) if callable(ceiling_clamp) else ceiling_clamp
        if limit is not None:
            top_limit = min(top, limit)
        else:
            top_limit = top if len(strata) == 1 else min(top, y + headroom)
        floors = [
            s.y
            for s in strata
            if (s.inset(xx, zz) >= 0 if isinstance(s, ContourBench) else s.radius(xx, zz) <= 1)
        ]
        higher = [h for h in floors if h > y + 1]
        if len(strata) > 1 and higher:
            top_limit = min(top_limit, y + headroom, min(higher) - 2)
        in_gap = overhead.state(xx, y + 1, zz) in (None, 'minecraft:air')
        for level in range(y + 2, top_limit + 3):
            solid = overhead.state(xx, level, zz) not in (None, 'minecraft:air')
            if solid and in_gap:
                top_limit = min(top_limit, level - 2)
                break
            in_gap = not solid
        if top_limit < top:
            capped.add((xx, zz))
        return min(top, top_limit)

    for (x, y, z), (left, right) in steps:
        first, last = sorted((left[cross], right[cross]))
        first, last = first - 1, last + 1
        for i in range(first - shoulder, last + shoulder + 1):
            xx, zz = (i, z) if dz else (x, i)
            grade = terrain.ground_at(xx, zz)
            top = cut_top(xx,y,zz,grade)
            rail = i in (first, last)
            low = y + (2 if rail else 1)
            if low <= top:
                patch.paint((xx, low, zz, xx, top, zz), 'air')
                spans.append(((xx, low, zz), (xx, top, zz)))
        for i in (first - shoulder - 1, last + shoulder + 1):
            xx, zz = (i, z) if dz else (x, i)
            grade = terrain.ground_at(xx, zz)
            if grade is not None and grade > y:
                top = cut_top(xx, y, zz, grade)
                if top >= y:
                    patch.paint((xx, y, zz, xx, top, zz), retaining)
    feature['capped_columns'] = len(capped)
    feature['headroom'] = headroom
    feature['clearance_spans'] = spans
    return patch


def ground_skirt(
    patch,
    terrain,
    base_materials=('stone_bricks', 'andesite', 'cobblestone'),
    *,
    embed=2,
    batter_step=5,
    batter_limit=12,
    contacts=None,
    strict=False,
    support_all=False,
    single_column_limit=3,
):
    """Seat bearing feet on rock, widening exposed foundations in steps below the foot."""
    if not base_materials or embed < 1 or batter_step < 1 or batter_limit < 0:
        raise ValueError('A foundation needs materials, positive embed/step, and a nonnegative batter limit')
    explicit = bool(patch.supports) if contacts is None else False
    contacts = patch.inferred_supports() if contacts is None else contacts
    result = VoxelPatch(patch.palette)
    neighbors = ((1, 0), (-1, 0), (0, 1), (0, -1))
    square = tuple(product((-1, 0, 1), repeat=2))
    core = {(x + dx, z + dz) for x, z in contacts
            if all((x + i, z + j) in contacts for i, j in square) for dx, dz in square}
    columns = {}
    skipped = 0
    for (x, z), foot in contacts.items():
        ground = terrain.ground_at(x, z)
        bearing = (x, z) in core or explicit or strict or support_all
        if not bearing and (ground is None or foot - ground > single_column_limit):
            skipped += 1
            continue
        if ground is None:
            raise ValueError(f'Foundation column has no terrain contact at {(x, foot, z)}')
        bottom = max(MIN_Y, ground - embed + 1)
        if bottom < foot:
            columns[x, z] = (bottom, foot - 1)

    def paint(x, z, bottom, top, *, rock=False):
        for y in range(top, bottom - 1, -5):
            variation = (x // 3 * 19 ^ z // 3 * 23 ^ y // 5 * 29) % 17
            material = base_materials[variation % len(base_materials)] if rock or variation < 5 else base_materials[0]
            result.paint((x, max(bottom, y - 4), z, x, y, z), material)

    for (x, z), (bottom, top) in columns.items():
        paint(x, z, bottom, top)

    edge = {cell: columns[cell] for cell in core & columns.keys()
            if any((cell[0] + dx, cell[1] + dz) not in contacts for dx, dz in neighbors)}
    visited = set(contacts)
    for _ in range(batter_limit):
        if not edge:
            break
        next_edge = {}
        for (x, z), (bottom, top) in edge.items():
            for dx, dz in neighbors:
                cell = x + dx, z + dz
                if cell in visited:
                    continue
                ground = terrain.ground_at(*cell)
                if ground is None:
                    continue
                # Keep a shared side face with the preceding step and stop inside the rock.
                low = max(bottom, ground - embed + 1)
                high = top - batter_step
                if low <= high and high > ground:
                    previous = next_edge.get(cell)
                    if previous is None or (high, -low) > (previous[1], -previous[0]):
                        next_edge[cell] = low, high
        for (x, z), (bottom, top) in next_edge.items():
            paint(x, z, bottom, top, rock=True)
        visited.update(next_edge)
        edge = next_edge
    result.skirt_report = dict(skipped_columns=skipped, seated_columns=len(columns))
    return result
