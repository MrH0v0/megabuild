"""Section-sized geometry edits shared by building assets and terrain."""
from __future__ import annotations

from itertools import product
from numbers import Integral

import numpy as np

from .anvil import SECTION_SHAPE, UNSET, Palette, SparseSection, block_y


def box_bounds(bounds):
    bounds = tuple(bounds)
    if len(bounds) != 6 or not all(isinstance(value, Integral) for value in bounds):
        raise ValueError('Bounds must be six integer block coordinates')
    bounds = tuple(map(int, bounds))
    if any(lo > hi for lo, hi in zip(bounds[:3], bounds[3:])):
        raise ValueError('Each lower bound must be at or below its upper bound')
    return bounds


def section_boxes(bounds):
    """Yield a section key, a local slice and the corresponding world box."""
    limits = [range(lo >> 4, (hi >> 4) + 1) for lo, hi in zip(bounds[:3], bounds[3:])]
    for key in product(*limits):
        start = tuple(k * 16 for k in key)
        lo = tuple(max(a, b) for a, b in zip(bounds[:3], start))
        hi = tuple(min(a, b + 15) for a, b in zip(bounds[3:], start))
        yield key, tuple(slice(a - b, c - b + 1) for a, b, c in zip(lo, start, hi)), lo + hi


def _check_palette_indices(blocks, palette):
    if np.any((blocks != UNSET) & (blocks >= len(palette))):
        raise ValueError('Patch references a state outside its palette')


class VoxelPatch:
    """Mutable sparse asset patch. Air explicitly cuts geometry and UNSET preserves it."""

    def __init__(self, palette=None):
        self.palette = palette if palette is not None else Palette()
        self.sections = {}
        self.supports = {}
        self.features = []

    def _section(self, key):
        section = self.sections.get(key)
        if section is None:
            section = self.sections[key] = np.full(SECTION_SHAPE, UNSET, dtype=np.uint16)
        return section

    def put(self, x, y, z, state):
        block_y(y)
        self._section((x >> 4, y >> 4, z >> 4))[x & 15, y & 15, z & 15] = self.palette.id(state)

    def get(self, x, y, z):
        section = self.sections.get((x >> 4, y >> 4, z >> 4))
        return UNSET if section is None else int(section[x & 15, y & 15, z & 15])

    def state(self, x, y, z):
        index = self.get(x, y, z)
        return None if index == UNSET else self.palette[index]

    def paint(self, bounds, state, where=None):
        """Paint an inclusive box, optionally using a vectorized XYZ predicate."""
        bounds = box_bounds(bounds)
        block_y(bounds[1])
        block_y(bounds[4])
        index = self.palette.id(state)
        for key, local, clipped in section_boxes(bounds):
            if where is None:
                self._section(key)[local] = index
                continue
            x, y, z = np.ogrid[clipped[0]:clipped[3] + 1, clipped[1]:clipped[4] + 1, clipped[2]:clipped[5] + 1]
            mask = np.broadcast_to(where(x, y, z), (x.size, y.size, z.size))
            if mask.any():
                np.copyto(self._section(key)[local], index, where=mask)
        return self

    def _state_table(self, source):
        if source is None or source is self.palette:
            return None
        table = np.full(UNSET + 1, UNSET, dtype=np.uint16)
        table[:len(source)] = [self.palette.id(state) for state in source.states]
        return table

    @staticmethod
    def _check_strategy(strategy):
        if strategy not in ('overwrite', 'keep_solid', 'carve_air'):
            raise ValueError(f'Unknown patch conflict strategy {strategy!r}')

    def write(self, origin, blocks, strategy='overwrite', *, source_palette=None):
        """Apply one at-most-section-sized array, translating source state IDs if supplied."""
        self._check_strategy(strategy)
        if blocks.ndim != 3 or blocks.dtype != np.uint16 or any(not 1 <= n <= 16 for n in blocks.shape):
            raise ValueError('Patch writes require a section-sized uint16 array')
        origin = tuple(origin)
        bounds = box_bounds((*origin, *(v + n - 1 for v, n in zip(origin, blocks.shape))))
        block_y(bounds[1])
        block_y(bounds[4])
        _check_palette_indices(blocks, self.palette if source_palette is None else source_palette)
        table = self._state_table(source_palette)
        self._write_blocks(bounds, table[blocks] if table is not None else blocks, strategy)

    def _write_blocks(self, bounds, blocks, strategy):
        for key, local, cropped in section_boxes(bounds):
            portion = blocks[tuple(slice(a - base, b - base + 1)
                                   for a, b, base in zip(cropped[:3], cropped[3:], bounds[:3]))]
            mask = portion != UNSET
            if strategy != 'carve_air':
                mask &= portion != 0
            if not mask.any():
                continue
            target = self._section(key)[local]
            if strategy == 'keep_solid':
                mask &= (target == 0) | (target == UNSET)
            np.copyto(target, portion, where=mask)

    def merge(self, other, *, offset=(0, 0, 0), strategy='overwrite'):
        """Translate and combine explicit voxels using the same conflict rules as write."""
        self._check_strategy(strategy)
        dx, dy, dz = offset
        writes = []
        for section in other:
            ids = section.ids
            _check_palette_indices(ids, other.palette)
            levels = np.flatnonzero((ids != UNSET).any(axis=(0, 2)))
            if not levels.size:
                continue
            first, last = int(levels[0]), int(levels[-1])
            x, y, z = section.cx * 16 + dx, section.sy * 16 + dy, section.cz * 16 + dz
            bounds = box_bounds((x, block_y(y + first), z, x + 15, block_y(y + last), z + 15))
            blocks = ids[:, first:last + 1, :]
            writes.append((bounds, blocks.copy() if other is self else blocks))
        table = self._state_table(other.palette)
        for bounds, blocks in writes:
            self._write_blocks(bounds, table[blocks] if table is not None else blocks, strategy)
        return self

    def support(self, x, y, z):
        self.supports[x, z] = min(y, self.supports.get((x, z), y))

    def inferred_supports(self):
        if self.supports:
            return dict(self.supports)
        bounds = self.bounds(solid=True)
        if bounds is None:
            return {}
        y = bounds[1]
        result = {}
        for (cx, sy, cz), ids in self.sections.items():
            if sy != y >> 4:
                continue
            plane = ids[:, y & 15, :]
            for x, z in np.argwhere((plane != UNSET) & (plane != 0)):
                result[cx * 16 + int(x), cz * 16 + int(z)] = y
        return result

    def bounds(self, *, solid=False):
        lower, upper = None, None
        for key, ids in self.sections.items():
            mask = ids != UNSET
            if solid:
                mask &= ids != 0
            if not mask.any():
                continue
            projections = (np.flatnonzero(mask.any(axis=axes)) for axes in ((1, 2), (0, 2), (0, 1)))
            limits = [(k * 16 + int(p[0]), k * 16 + int(p[-1])) for k, p in zip(key, projections)]
            lo, hi = zip(*limits)
            lower = lo if lower is None else tuple(map(min, zip(lower, lo)))
            upper = hi if upper is None else tuple(map(max, zip(upper, hi)))
        return lower + upper if lower is not None else None

    def __iter__(self):
        for key in sorted(self.sections, key=lambda k: (k[0] >> 5, k[2] >> 5, k[2], k[0], k[1])):
            yield SparseSection(*key, self.sections[key])
