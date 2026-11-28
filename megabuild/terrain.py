"""Terrain at section resolution, with warped cliffs and solid foundation contact."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import product
import math

import numpy as np

from .anvil import MIN_Y, MAX_Y, SECTION_SHAPE, UNSET, Palette, SparseSection, block_y
from .geometry import VoxelPatch, box_bounds


def _hash(x, y, z, seed):
    h = (np.asarray(x, dtype=np.int64).astype(np.uint32) * np.uint32(0x8DA6B343)
         ^ np.asarray(y, dtype=np.int64).astype(np.uint32) * np.uint32(0xD8163841)
         ^ np.asarray(z, dtype=np.int64).astype(np.uint32) * np.uint32(0xCB1AB31F)
         ^ np.uint32(seed & 0xFFFFFFFF))
    h ^= h >> 16
    h = h.astype(np.uint32) * np.uint32(0x7FEB352D)
    h ^= h >> 15
    h = h.astype(np.uint32) * np.uint32(0x846CA68B)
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
    shoulder: float = 0.2

    def __post_init__(self):
        block_y(self.y)
        if min(self.radius_x, self.radius_z, self.shoulder) <= 0:
            raise ValueError('Terrace radii and shoulder must be positive')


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


class TerrainField:
    """Finite mountain made of warped rock strata and locally carved terraces."""

    def __init__(self, bounds, *, seed=0, relief=None, terraces=(), channels=(), talus=0.15):
        self.bounds = box_bounds(bounds)
        x0, y0, z0, x1, y1, z1 = self.bounds
        block_y(y0)
        block_y(y1)
        self.seed, self.talus = int(seed), float(talus)
        self.terraces, self.channels = tuple(terraces), tuple(channels)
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
            radius = np.hypot((x - terrace.x) / terrace.radius_x, (z - terrace.z) / terrace.radius_z)
            shoulder = _smooth(np.clip((1.0 + terrace.shoulder - radius) / terrace.shoulder, 0, 1))
            height = height * (1 - shoulder) + terrace.y * shoulder
        inside = (x >= x0) & (x <= x1) & (z >= z0) & (z <= z1) & (dist < 1.04)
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
            r = np.hypot((x - terrace.x) / terrace.radius_x, (z - terrace.z) / terrace.radius_z)
            roughness = roughness * _smooth(np.clip((r - 0.75) / 0.35, 0, 1))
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
        return self._occupied(x, y, z, height) & (y >= self.bounds[1]) & (y <= self.bounds[4])

    def sections(self, palette=None):
        """Yield the same terrain used by ground_at, retaining only one chunk at a time."""
        if palette is None:
            raise TypeError('Terrain sections require the destination Palette')
        x0, floor, z0, x1, ceiling, z1 = self.bounds
        stone, tuff, andesite, calcite, moss, grass, dirt, gravel = map(palette.id, (
            'stone', 'tuff', 'andesite', 'calcite', 'moss_block', 'grass_block', 'coarse_dirt', 'gravel'))
        for cx in range(x0 >> 4, (x1 >> 4) + 1):
            for cz in range(z0 >> 4, (z1 >> 4) + 1):
                x, z, h = self._column_data(cx, cz)
                tops = self._ground_chunk(cx, cz)[:, None, :]
                top_max = int(tops.max())
                if top_max < floor:
                    continue
                dx = self.height(x + 1, z) - self.height(x - 1, z)
                dz = self.height(x, z + 1) - self.height(x, z - 1)
                slope = 0.5 * np.hypot(dx, dz)
                vegetation = fbm(x / 17, z / 17, seed=self.seed + 12, octaves=3)
                for sy in range(floor >> 4, (min(ceiling, top_max) >> 4) + 1):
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
                    yield SparseSection(cx, sy, cz, np.where(solid, ids, UNSET).astype(np.uint16))


def ground_skirt(patch, terrain, base_materials=('stone_bricks', 'andesite', 'cobblestone'), *, embed=2):
    """Extend every load-bearing contact column to the actual terrain surface."""
    if not base_materials or embed < 1:
        raise ValueError('A foundation needs at least one material and a positive embed depth')
    contacts = patch.inferred_supports()
    result = VoxelPatch(patch.palette)
    missing = []
    for (x, z), foot in contacts.items():
        ground = terrain.ground_at(x, z)
        if ground is None:
            missing.append((x, foot, z))
            continue
        bottom = max(MIN_Y, ground - embed + 1)
        if bottom >= foot:
            continue
        variation = (x * 19 ^ z * 23) % 17
        material = base_materials[variation % len(base_materials)] if variation < 4 else base_materials[0]
        result.paint((x, bottom, z, x, foot - 1, z), material)
    if missing:
        raise ValueError(f'{len(missing)} foundation columns have no terrain contact, first at {missing[0]}')
    return result
