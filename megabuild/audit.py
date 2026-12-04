"""Deterministic site audits using streamed section geometry and explicit build intents."""
from __future__ import annotations

from collections import Counter, defaultdict, OrderedDict
from collections.abc import Sequence
from functools import lru_cache
from heapq import heappush, heapreplace, nsmallest
from itertools import groupby, product
import math

import numpy as np

from .anvil import AIR, MIN_Y, MAX_Y, UNSET, mc
from .evidence import _integer
from .urban import masked_land_use
from .verify import delivery_evidence
from .walk import land_use_summary, walk_graph
from .geometry import VoxelPatch, box_bounds


class _TerrainUnion:
    def __init__(self, fields):
        self.fields = fields

    def solid_section(self, origin):
        return np.logical_or.reduce([field.solid_section(origin) for field in self.fields])

    def ground_at(self, x, z):
        heights = (field.ground_at(x, z) for field in self.fields
                   if field.bounds[0] <= x <= field.bounds[3] and field.bounds[2] <= z <= field.bounds[5])
        return max((height for height in heights if height is not None), default=None)


def effective_terrain(terrain):
    if not isinstance(terrain, Sequence):
        return terrain
    if not terrain:
        return None
    return terrain[0] if len(terrain) == 1 else _TerrainUnion(terrain)

_AIR = frozenset(('air', 'cave_air', 'void_air', 'barrier', 'structure_void', 'light'))
DECORATIONS = ('water', 'lava', 'lantern', 'soul_lantern', 'chain', 'iron_chain', 'torch', 'wall_torch',
               'vine', 'glow_lichen', 'short_grass', 'tall_grass', 'fern', '*_leaves', '*_flower', '*_sapling')
_VIEWS = (('west', 0, -1), ('east', 0, 1), ('north', 2, -1), ('south', 2, 1))
_WALL_STEMS = ('quartz', 'diorite', 'calcite', 'stone_bricks', 'sandstone', 'concrete', 'terracotta',
               'bricks', 'smooth_stone', 'deepslate_tiles')
_BARE_TERRAIN = frozenset(('stone', 'deepslate', 'tuff', 'basalt', 'smooth_basalt',
                           'andesite', 'diorite', 'granite', 'cobblestone',
                           'dirt', 'coarse_dirt', 'rooted_dirt', 'grass_block', 'gravel', 'sand', 'red_sand',
                           'bedrock', 'clay', 'podzol', 'mud', 'snow_block'))
_COVERAGE_CLASSES = ('sky', 'building', 'bare_terrain', 'vegetation', 'water', 'other')


@lru_cache(maxsize=8192)
def _base(state):
    return state.partition('[')[0].removeprefix('minecraft:')


@lru_cache(maxsize=4096)
def _non_air_palette(palette):
    return np.array([_base(state) not in _AIR for state in palette])


@lru_cache(maxsize=4096)
def _obstacle_palette(palette):
    return np.array([_base(state) == 'barrier' or _base(state) not in _AIR for state in palette])


def _union_box(a, b):
    return tuple(map(min, zip(a[:3], b[:3]))) + tuple(map(max, zip(a[3:], b[3:])))


def _intersection(a, b):
    lo, hi = tuple(map(max, zip(a[:3], b[:3]))), tuple(map(min, zip(a[3:], b[3:])))
    return lo + hi if all(x <= y for x, y in zip(lo, hi)) else None


def _outside(box, inside):
    keep = _intersection(box, inside)
    if keep is None:
        yield box
        return
    remains = list(box)
    for axis in range(3):
        for index, edge in ((axis, -1), (axis + 3, 1)):
            if remains[index] == keep[index]:
                continue
            cut = remains.copy()
            cut[(index + 3) % 6] = keep[index] + edge
            yield tuple(cut)
            remains[index] = keep[index]


def _union_volume(boxes, dimension=0):
    if not boxes:
        return 0
    if len(boxes) == 1:
        return math.prod(b - a + 1 for a, b in zip(boxes[0][dimension:3], boxes[0][dimension + 3:]))
    cuts = sorted({end for b in boxes for end in (b[dimension], b[dimension + 3] + 1)})
    if dimension == 2:
        return sum(b - a for a, b in zip(cuts, cuts[1:]) if any(box[2] <= a <= box[5] for box in boxes))
    return sum((b - a) * _union_volume([box for box in boxes if box[dimension] <= a <= box[dimension + 3]],
                                      dimension + 1)
               for a, b in zip(cuts, cuts[1:]))


def _camera(box):
    x, y, z = ((a + b + 1) / 2 for a, b in zip(box[:3], box[3:]))
    size = max(10, *(b - a + 1 for a, b in zip(box[:3], box[3:])))
    return {'eye': [round(x + size, 2), round(y + size * 0.52, 2), round(z + size * 1.35, 2)],
            'target': [x, y, z], 'fov': 48}


def _finding(kind, box, **details):
    return {'kind': kind, 'bbox': list(box), **details, 'closeup_camera': _camera(box)}


class _AuditErrors:
    """Count every finding and retain only the highest-impact examples of each kind."""

    def __init__(self, limit):
        self.limit = limit
        self.counts = Counter()
        self.out_of_bounds = 0
        self.kept = defaultdict(list)

    def add(self, kind, box, **details):
        self.counts[kind] += 1
        if kind == 'out_of_bounds':
            self.out_of_bounds += details['voxel_count']
        if not self.limit:
            return
        # Visible floating geometry first, then extent of damage, then discovery order.
        size = details.get('voxel_count', details.get('cluster_size', details.get('affected_cells', 1)))
        entry = (details.get('visibility') == 'visible', size, -self.counts[kind], box, details)
        heap = self.kept[kind]
        if len(heap) < self.limit:
            heappush(heap, entry)
        elif entry > heap[0]:
            heapreplace(heap, entry)

    def report(self, warnings):
        errors = [_finding(kind, box, **details)
                  for kind, heap in sorted(self.kept.items())
                  for _, _, _, box, details in sorted(heap, key=lambda e: (tuple(e[3]), -e[2]))]
        total = sum(self.counts.values())
        omitted = total - len(errors)
        return dict(passed=total == 0, errors=errors, warnings=warnings, omitted_count=omitted,
                    closeup_cameras=[f['closeup_camera'] for f in (*errors, *warnings)],
                    stats=dict(total_errors=total, error_counts=dict(self.counts), truncated_count=omitted,
                               out_of_bounds=self.out_of_bounds))


class _Groups:
    """Union–find over local components with geometry and ground contact on roots."""

    def __init__(self):
        self.parent = [0]
        self.items = [None]

    def add(self, count, bounds, grounded, foot):
        label = len(self.parent)
        self.parent.append(label)
        self.items.append((count, bounds, grounded, foot))
        return label

    def find(self, label):
        while label != self.parent[label]:
            self.parent[label] = self.parent[self.parent[label]]
            label = self.parent[label]
        return label

    def merge(self, a, b):
        a, b = self.find(a), self.find(b)
        if a == b:
            return
        if self.items[a][0] < self.items[b][0]:
            a, b = b, a
        count, box, grounded, foot = self.items[a]
        other_count, other_box, other_grounded, other_foot = self.items[b]
        self.parent[b] = a
        self.items[a] = (count + other_count, _union_box(box, other_box), grounded or other_grounded,
                         min(foot, other_foot, key=lambda p: (p[1], p[0], p[2])))
        self.items[b] = None


def _check_intents(intents, allowed, errors):
    if allowed is None:
        outside = [box_bounds(box) for box in intents]
    else:
        outside = [piece for box in intents for piece in _outside(box_bounds(box), allowed)]
    clusters = []
    for box in sorted(set(outside)):
        connected = []
        for cluster in clusters:
            if any(sum(max(a - d, c - b, 0) for a, b, c, d in zip(box[:3], box[3:], other[:3], other[3:])) <= 1
                   for other in cluster):
                connected.append(cluster)
        parts = [box]
        for cluster in connected:
            clusters.remove(cluster)
            parts.extend(cluster)
        clusters.append(parts)
    for cluster in clusters:
        box = cluster[0]
        for item in cluster[1:]:
            box = _union_box(box, item)
        errors.add('out_of_bounds', box, source='intent', voxel_count=_union_volume(cluster))


class _Source:
    def __init__(self, source):
        self.patch = source if isinstance(source, VoxelPatch) else None
        self.world = None if self.patch is not None else (
            source if isinstance(source, mc.WorldReader) else mc.WorldReader(str(source)))
        self.cache = OrderedDict()

    def sections(self, bounds):
        x0, y0, z0, x1, y1, z1 = bounds
        bounds = (x0 & ~15, y0 & ~15, z0 & ~15, x1 | 15, y1 | 15, z1 | 15)
        if self.patch is not None:
            for key in sorted(self.patch.sections, key=lambda p: (p[2], p[0], p[1])):
                if all(a >> 4 <= k <= b >> 4 for k, a, b in zip(key, bounds[:3], bounds[3:])):
                    ids = self.patch.sections[key]
                    yield tuple(k * 16 for k in key), np.where(ids == UNSET, 0, ids), self.patch.palette.states
            return
        chunks = sorted(self.world._allocated_chunks(x0, z0, x1, z1), key=lambda p: (p[1], p[0]))
        sections = self.world._box_sections(*bounds, retain_chunks=False, chunks=chunks)
        # NBT section list order is not guaranteed. Keep one chunk in ascending Y order.
        for _, column in groupby(sections, key=lambda row: (row[0][0], row[0][2])):
            yield from sorted(column, key=lambda row: row[0][1])

    def state(self, x, y, z):
        if self.patch is not None:
            return self.patch.state(x, y, z) or AIR
        chunk = self._chunk(x, z)
        if chunk is None or y >> 4 not in chunk[1]:
            return AIR
        ids, palette = chunk[1][y >> 4]
        return palette[ids[y & 15, z & 15, x & 15]]

    def _chunk(self, x, z):
        key = x >> 4, z >> 4
        if key not in self.cache:
            self.cache[key] = self.world.chunk(*key)
            self.world.chunks.pop(key, None)
            if len(self.cache) > 32:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        return self.cache[key]

    def blocked_vertical(self, x, z, low, high):
        chunk = None if self.patch is not None else self._chunk(x, z)
        if self.patch is None and chunk is None:
            return
        for sy in range(low >> 4, (high >> 4) + 1):
            start, stop = max(0, low - sy * 16), min(16, high - sy * 16 + 1)
            if self.patch is not None:
                ids = self.patch.sections.get((x >> 4, sy, z >> 4))
                if ids is None:
                    continue
                palette = self.patch.palette.states
                column = ids[x & 15, start:stop, z & 15]
                column = np.where(column == UNSET, 0, column)
            else:
                section = chunk[1].get(sy)
                if section is None:
                    continue
                ids, palette = section
                column = ids[start:stop, z & 15, x & 15]
            palette_mask = _obstacle_palette(tuple(palette))
            if palette_mask.any():
                for offset in np.flatnonzero(palette_mask[column]):
                    yield x, sy * 16 + start + int(offset), z

    def gap(self, foot, floor, terrain, structural):
        x, y, z = foot
        ground = terrain.ground_at(x, z) if terrain is not None else None
        if ground is not None and ground < y:
            return y - ground - 1
        for yy in range(y - 1, floor - 1, -1):
            if structural(self.state(x, yy, z)):
                return y - yy - 1
        return max(0, y - floor)


def _local_labels(occupied, connectivity):
    """Label X runs and union them with overlapping runs in adjacent Y/Z rows."""
    grid = occupied.transpose(1, 2, 0)
    first = grid & ~np.pad(grid[:, :, :-1], ((0, 0), (0, 0), (1, 0)))
    last = grid & ~np.pad(grid[:, :, 1:], ((0, 0), (0, 0), (0, 1)))
    ys, zs, starts = np.nonzero(first)
    ends = np.nonzero(last)[2]
    offsets = np.r_[0, np.bincount(ys * 16 + zs, minlength=256).cumsum()].tolist()
    starts, ends = starts.tolist(), ends.tolist()
    parent = list(range(len(starts)))
    previous = ((-1, 0), (0, -1)) if connectivity == 6 else ((-1, -1), (-1, 0), (-1, 1), (0, -1))
    pad = int(connectivity == 26)

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for row in range(256):
        start, stop = offsets[row:row + 2]
        if start == stop:
            continue
        y, z = divmod(row, 16)
        for dy, dz in previous:
            if not (0 <= y + dy < 16 and 0 <= z + dz < 16):
                continue
            other = (y + dy) * 16 + z + dz
            prev, end = offsets[other:other + 2]
            i = start
            while i < stop and prev < end:
                if ends[i] + pad < starts[prev]:
                    i += 1
                elif ends[prev] + pad < starts[i]:
                    prev += 1
                else:
                    parent[root(i)] = root(prev)
                    if ends[i] < ends[prev]:
                        i += 1
                    else:
                        prev += 1
    roots = np.array([root(i) for i in range(len(starts))])
    count, inverse = np.unique(roots, return_inverse=True)
    ids = np.zeros((16, 16, 16), dtype=np.int32)
    ids[grid] = np.repeat(inverse + 1, np.asarray(ends) - starts + 1)
    return ids.transpose(2, 0, 1), len(count)


def _face_specs(connectivity):
    neighbours = defaultdict(list)
    steps = list(product((-1, 0, 1), repeat=3))
    for delta in steps:
        # The iteration order is Z chunk, X chunk, Y section.
        if (delta[2], delta[0], delta[1]) >= (0, 0, 0):
            continue
        if connectivity == 6 and sum(map(abs, delta)) != 1:
            continue
        axis = next(i for i, k in enumerate(delta) if k)
        own_side = axis * 2 + (delta[axis] > 0)
        other_side = axis * 2 + (delta[axis] < 0)
        axes = [i for i in range(3) if i != axis]
        for step in steps:
            if step[axis] != delta[axis] or any(d and k != d for k, d in zip(step, delta)):
                continue
            if connectivity == 6 and sum(map(abs, step)) != 1:
                continue
            aa, bb = [], []
            for i in axes:
                d, k = delta[i], step[i]
                if d:
                    aa.append(15 if d > 0 else 0)
                    bb.append(0 if d > 0 else 15)
                else:
                    aa.append(slice(max(0, -k), min(16, 16 - k)))
                    bb.append(slice(max(0, k), min(16, 16 + k)))
            neighbours[delta].append((own_side, other_side, tuple(aa), tuple(bb)))
    return neighbours


class _Connectivity:
    def __init__(self, connectivity, terrain, support_y):
        self.specs = _face_specs(connectivity)
        self.connectivity, self.terrain, self.support_y = connectivity, terrain, support_y
        self.groups = _Groups()
        self.faces = {}
        self.cz = None
        self.last_terrain = None

    def _grounded(self, mask, origin, bounds):
        x, y, z = origin
        if self.support_y is not None and bounds[1] <= self.support_y:
            if mask[:, :max(0, self.support_y - y + 1), :].any():
                return True
        if self.terrain is not None:
            if self.last_terrain is None or self.last_terrain[0] != origin:
                self.last_terrain = origin, self.terrain.solid_section(origin)
            return bool((mask & self.last_terrain[1]).any())
        return False

    def _component(self, mask, origin):
        x, y, z = (axis + offset for axis, offset in zip(np.nonzero(mask), origin))
        box = int(x.min()), int(y.min()), int(z.min()), int(x.max()), int(y.max()), int(z.max())
        at_base = y == box[1]
        base_x = int(x[at_base].min())
        foot = base_x, box[1], int(z[at_base & (x == base_x)].min())
        return self.groups.add(len(x), box, self._grounded(mask, origin, box), foot)

    def add(self, occupied, origin):
        key = tuple(i >> 4 for i in origin)
        if key[2] != self.cz:
            self.cz = key[2]
            self.faces = {k: v for k, v in self.faces.items() if k[2] >= self.cz - 1}
        if occupied.all():
            box = origin + tuple(p + 15 for p in origin)
            code = self.groups.add(4096, box, self._grounded(occupied, origin, box), origin)
            faces = tuple(np.broadcast_to(np.int32(code), (16, 16)) for _ in range(6))
        else:
            local, count = _local_labels(occupied, self.connectivity)
            mapping = np.zeros(count + 1, dtype=np.int32)
            for index in range(1, count + 1):
                mapping[index] = self._component(local == index, origin)
            faces = tuple(mapping[np.take(local, end, axis=axis)] for axis in range(3) for end in (0, 15))
        self.faces[key] = faces
        for delta, pairs in self.specs.items():
            other = self.faces.get(tuple(a + b for a, b in zip(key, delta)))
            if other is None:
                continue
            for side, their_side, at, bt in pairs:
                a, b = faces[side][at], other[their_side][bt]
                live = (a != 0) & (b != 0)
                if live.any():
                    tokens = (a[live].astype(np.int64) << 32) | b[live]
                    for pair in np.unique(tokens).tolist():
                        self.groups.merge(pair >> 32, pair & 0xFFFFFFFF)


class _Facades:
    def __init__(self, bounds):
        self.bounds = bounds
        self.faces = {}
        x0, y0, z0, x1, y1, z1 = bounds
        for view, axis, _ in _VIEWS:
            shape = (y1 - y0 + 1, z1 - z0 + 1 if axis == 0 else x1 - x0 + 1)
            self.faces[view] = np.full(shape, np.iinfo(np.int32).min, dtype=np.int32), np.zeros(shape, np.uint16)
        shape = (x1 - x0 + 1, z1 - z0 + 1)
        self.faces['top'] = np.full(shape, np.iinfo(np.int32).min, dtype=np.int32), np.zeros(shape, np.uint16)
        self.materials = {AIR: 0}
        self.wall = [False]
        self.coverage_class = [0]

    @staticmethod
    def _cover(base):
        if base in _BARE_TERRAIN:
            return 2
        if (base.endswith(('_leaves', '_log', '_sapling', '_flower')) or
                base in {'moss_block', 'short_grass', 'tall_grass', 'vine', 'fern'}):
            return 3
        if base == 'water':
            return 4
        if (any(stem in base for stem in _WALL_STEMS) or base.endswith(
                ('_stairs', '_slab', '_door', '_pane', '_planks', '_wall', '_copper', '_glass',
                 '_fence', '_tiles', '_tile')) or base in {'glass', 'iron_bars', 'lapis_block', 'gold_block',
                                                       'bone_block', 'polished_andesite', 'copper_block'}):
            return 1
        return 5

    def add(self, ids, origin, states):
        ids = ids.astype(np.uint16, copy=False)
        state_ids = []
        for state in states:
            base = _base(state)
            if base in _AIR:
                state_ids.append(0)
                continue
            if base not in self.materials:
                self.materials[base] = len(self.wall)
                self.wall.append(any(stem in base for stem in _WALL_STEMS)
                                 and not base.endswith(('_stairs', '_slab', '_wall', '_pane')))
                self.coverage_class.append(self._cover(base))
            state_ids.append(self.materials[base])
        slices, position = [], []
        for start, lo, hi in zip(origin, self.bounds[:3], self.bounds[3:]):
            a, b = max(start, lo), min(start + 15, hi)
            slices.append(slice(a - start, b - start + 1))
            position.append(a)
        voxels = np.array(state_ids, np.uint16)[ids[tuple(slices)]]
        occupied = voxels != 0
        if not occupied.any():
            return
        for view, axis, sign in (*_VIEWS, ('top', 1, 1)):
            depth, material = self.faces[view]
            samples = occupied if sign < 0 else np.flip(occupied, axis)
            p = samples.argmax(axis=axis)
            if sign > 0:
                p = voxels.shape[axis] - 1 - p
            surface = np.take_along_axis(voxels, np.expand_dims(p, axis), axis=axis).squeeze(axis)
            if axis == 1:
                rows, columns = position[0] - self.bounds[0], position[2] - self.bounds[2]
            else:
                orth = 2 - axis
                rows, columns = position[1] - self.bounds[1], position[orth] - self.bounds[orth]
            if axis == 2:
                p, surface = p.T, surface.T
            area = np.s_[rows:rows + surface.shape[0], columns:columns + surface.shape[1]]
            distance = sign * (p + position[axis])
            closest = (surface != 0) & (distance > depth[area])
            depth[area][closest] = distance[closest]
            material[area][closest] = surface[closest]

    def coverage(self, span):
        """Measure the first visible block in each top-down or elevation cell."""
        views, exposed = {}, []
        classes = np.asarray(self.coverage_class)
        for view, axis, sign in (*_VIEWS, ('top', 1, 1)):
            depth, material = self.faces[view]
            surface = classes[material]
            counts = np.bincount(surface.ravel(), minlength=len(_COVERAGE_CLASSES))
            visible = int(counts[1:].sum())
            views[view] = {'visible_cells': visible,
                           'counts': dict(zip(_COVERAGE_CLASSES[1:], map(int, counts[1:]))),
                           'building_share': int(counts[1]) / visible if visible else 0.0,
                           'bare_terrain_share': int(counts[2]) / visible if visible else 0.0}
            if span is None:
                continue
            area_size = 2 * span
            for row in range(0, surface.shape[0] - area_size + 1, area_size):
                for col in range(0, surface.shape[1] - area_size + 1, area_size):
                    tile = np.s_[row:row + area_size, col:col + area_size]
                    mask = surface[tile] == 2
                    if mask.mean() < .9:
                        continue
                    lo, hi = list(self.bounds[:3]), list(self.bounds[:3])
                    horizontal = (0, 2) if axis == 1 else (1, 2 - axis)
                    for ax, start in zip(horizontal, (row, col)):
                        lo[ax] += start
                        hi[ax] = lo[ax] + area_size - 1
                    elevations = depth[tile][mask] * sign
                    lo[axis], hi[axis] = int(elevations.min()), int(elevations.max())
                    exposed.append(_finding('exposed_terrain', lo + hi, view=view, surface_cells=int(mask.sum())))
        return views, exposed

    def findings(self, span):
        results = []
        for view, axis, sign in _VIEWS:
            depth, material = self.faces[view]
            candidates = np.asarray(self.wall)[material]
            if min(material.shape) < span or not candidates.any():
                continue
            for y in range(0, material.shape[0] - span + 1, max(1, span // 2)):
                for u in range(0, material.shape[1] - span + 1, max(1, span // 2)):
                    area = np.s_[y:y + span, u:u + span]
                    mask = candidates[area]
                    if mask.mean() < 0.76:
                        continue
                    dist, blocks = depth[area], material[area]
                    focal = int(np.median(dist[mask]))
                    kind = 'blank_facade'
                    if ((dist == focal) & mask).mean() < 0.97 or np.unique(blocks[mask]).size > 3:
                        vertical = (dist[1:] == dist[:-1]) & (blocks[1:] == blocks[:-1])
                        horizontal = (dist[:, 1:] != dist[:, :-1]) | (blocks[:, 1:] != blocks[:, :-1])
                        vertical_barcode = vertical.mean() >= 0.91 and 0.10 <= horizontal.mean() <= 0.65
                        horiz_same = (dist[:, 1:] == dist[:, :-1]) & (blocks[:, 1:] == blocks[:, :-1])
                        vert_change = (dist[1:] != dist[:-1]) | (blocks[1:] != blocks[:-1])
                        horizontal_barcode = horiz_same.mean() >= 0.91 and vert_change.mean() >= 0.10
                        if not (vertical_barcode or horizontal_barcode):
                            continue
                        kind = 'barcode_facade'
                    orth = 2 - axis
                    lo, hi = [0, self.bounds[1] + y, 0], [0, self.bounds[1] + y + span - 1, 0]
                    lo[axis] = hi[axis] = sign * focal
                    lo[orth], hi[orth] = self.bounds[orth] + u, self.bounds[orth] + u + span - 1
                    results.append((kind, view, tuple(lo + hi)))
        merged = {}
        for kind, view, box in results:
            entries = merged.setdefault((kind, view), [])
            overlaps = [entry for entry in entries if _intersection(entry, box) is not None]
            for entry in overlaps:
                entries.remove(entry)
                box = _union_box(box, entry)
            entries.append(box)
        return [_finding(kind, box, view=view) for (kind, view), boxes in merged.items() for box in boxes]


def _clearance(source, spans):
    for (x, low, z), (end_x, high, end_z) in spans:
        if x != end_x or z != end_z or not MIN_Y <= low <= high <= MAX_Y:
            raise ValueError('Clearance spans must be ordered vertical columns within the world')
        yield from source.blocked_vertical(x, z, low, high)


def _feature_error(kind, cells, feature, source=None):
    cells = sorted(set(cells))
    bounds = tuple(map(min, zip(*cells))) + tuple(map(max, zip(*cells)))
    details = {'feature': feature.get('name', feature['kind']), 'voxel_count': len(cells),
               'first_cells': [list(cell) for cell in cells[:16]]}
    if source is not None:
        details['block_counts'] = dict(sorted(Counter(_base(source.state(*cell)) for cell in cells).items()))
    return kind, bounds, details


def _stair_walkable(cells, treads):
    if len(treads) != len(cells):
        raise ValueError('A stairway needs one tread cross-section per step')
    for index, ((x, y, z), (a, b)) in enumerate(zip(cells, treads)):
        x0, x1 = sorted((a[0], b[0]))
        z0, z1 = sorted((a[2], b[2]))
        if a[1] != y or b[1] != y or not (x0 <= x <= x1 and z0 <= z <= z1) or (x0 != x1 and z0 != z1):
            raise ValueError('Each tread must be an axis-aligned cross-section through its step')
        for neighbor in cells[max(0, index - 1):index] + cells[index + 1:index + 2]:
            if (x0 != x1 and neighbor[0] != x) or (z0 != z1 and neighbor[2] != z):
                raise ValueError('Tread cross-sections must be perpendicular to travel')
        yield from ((xx, y, zz) for xx in range(x0, x1 + 1) for zz in range(z0, z1 + 1))


def _features(source, features, structural):
    for feature in features:
        kind = feature['kind']
        cells = [tuple(map(int, cell)) for cell in feature['cells']]
        spans = feature.get('clearance_spans', ())
        if kind == 'arch':
            if not spans:
                if not cells:
                    raise ValueError('An arch needs at least one clearance column')
                yield _feature_error('incomplete_arch_clearance', cells, feature)
            blocked = set(_clearance(source, spans))
            blocked.update(cell for cell in cells if _obstacle_palette((source.state(*cell),))[0])
            if blocked:
                yield _feature_error('blocked_arch', blocked, feature, source)
        elif kind == 'stairs':
            if not cells:
                raise ValueError('A stairway needs at least one step')
            if 'treads' not in feature:
                yield _feature_error('incomplete_stairway_clearance', cells, feature)
            walkable = list(_stair_walkable(cells, feature['treads'])) if 'treads' in feature else cells
            headroom = feature.get('headroom', 4)
            if type(headroom) is not int or headroom < 4:
                raise ValueError('Stairway headroom must be at least four blocks')
            blocked = set(_clearance(source, spans))
            ceiling = [cell for cell in walkable if cell[1] + headroom > MAX_Y]
            if ceiling:
                yield _feature_error('insufficient_world_headroom', ceiling, feature)
            blocked.update(
                _clearance(
                    source,
                    (((x, y + 1, z), (x, min(MAX_Y, y + headroom), z)) for x, y, z in walkable if y < MAX_Y),
                )
            )
            if blocked:
                yield _feature_error('blocked_stairway', blocked, feature, source)
            broken = {(x, y, z) for x, y, z in walkable
                      if not structural(source.state(x, y, z)) or not structural(source.state(x, y - 1, z))}
            broken.update(b for a, b in zip(cells, cells[1:]) if
                          abs(a[0] - b[0]) + abs(a[2] - b[2]) != 1 or abs(a[1] - b[1]) > 1)
            broken.update(tuple(point) for point in feature.get('landings', ()) if not structural(source.state(*point)))
            if broken:
                yield _feature_error('broken_stairway', broken, feature)
        else:
            raise ValueError(f'Unknown geometry feature {kind!r}')


class _Overhangs:
    """Carry 16x16 support heights up each chunk, retaining only eligible underside cells."""

    def __init__(self, floor, min_depth, terrain, nodes, features):
        self.floor, self.min_depth, self.terrain = floor, min_depth, terrain
        self.tile = None
        self.cells = {}
        self.node_boxes = []
        self.arch_columns = defaultdict(list)
        for node in nodes:
            shape = node.get('meta', {}).get('blockout_shape', node.get('blockout_shape', {}))
            shape_type = shape.get('type', shape.get('kind')) if isinstance(shape, dict) else shape
            if node['kind'] in ('bridge', 'arch'):
                self.node_boxes.append(node['bbox'])
            clearances = list(node.get('clearances', ()))
            if shape_type in ('arch_void', 'negative_space'):
                clearances.append(node['bbox'])
            for x, y, z, x1, y1, z1 in clearances:
                self.node_boxes.append((x, y, z, x1, y1 + 1, z1))
        for feature in features:
            if feature['kind'] == 'arch':
                for (x, y, z), (_, y1, _) in feature.get('clearance_spans', ()):
                    self.arch_columns[x >> 4, z >> 4].append((x, y, z, x, y1 + 1, z))
                for x, y, z in feature.get('cells', ()):
                    self.arch_columns[x >> 4, z >> 4].append((x, y, z, x, y + 1, z))

    def add(self, occupied, origin):
        ox, oy, oz = origin
        if self.tile != (ox, oz):
            self.tile = ox, oz
            self.support = np.full((16, 16), self.floor - 1, dtype=np.int16)
            self.exemptions = [b for b in self.node_boxes
                               if b[0] <= ox + 15 and b[3] >= ox and b[2] <= oz + 15 and b[5] >= oz]
            self.exemptions.extend(self.arch_columns.get((ox >> 4, oz >> 4), ()))
        heights = np.arange(oy, oy + 16, dtype=np.int16)[None, :, None]
        highest = np.maximum.accumulate(np.where(occupied, heights, self.support[:, None, :]), axis=1)
        depth = heights - np.concatenate((self.support[:, None, :], highest[:, :-1, :]), axis=1) - 1
        self.support = highest[:, -1, :].copy()
        candidates = occupied & (depth >= self.min_depth)
        if not candidates.any():
            return
        section = (*origin, ox + 15, oy + 15, oz + 15)
        for box in self.exemptions:
            common = _intersection(section, box)
            if common:
                candidates[tuple(slice(common[i] - o, common[i + 3] - o + 1)
                                 for i, o in enumerate(origin))] = False
        for x, y, z in zip(*np.nonzero(candidates)):
            gap = int(depth[x, y, z])
            point = ox + int(x), oy + int(y), oz + int(z)
            if self.terrain is not None:
                ground = self.terrain.ground_at(point[0], point[2])
                if ground is not None:
                    gap = min(gap, point[1] - ground - 1)
            if gap >= self.min_depth:
                self.cells[point] = gap

    def clusters(self, min_area):
        while self.cells:
            seed, deepest = self.cells.popitem()
            stack = [seed]
            low, high = list(seed), list(seed)
            area = 0
            while stack:
                point = stack.pop()
                x, y, z = point
                area += 1
                for i, v in enumerate(point):
                    low[i] = min(low[i], v)
                    high[i] = max(high[i], v)
                for nx, nz in ((x - 1, z), (x + 1, z), (x, z - 1), (x, z + 1)):
                    for ny in (y - 1, y, y + 1):
                        neighbor = nx, ny, nz
                        gap = self.cells.pop(neighbor, None)
                        if gap is not None:
                            deepest = max(deepest, gap)
                            stack.append(neighbor)
            if area >= min_area:
                yield area, deepest, low + high


def audit(source, bounds, *, site=None, terrain=None, support_y=None, intents=(), features=None,
          connectivity=6, decorations=DECORATIONS, facade_span=24, nodes=(), overlaps=(), walk_mask=(), headroom=4,
          road_surfaces=None, search_bounds=None, land_use_masks=None, visibility_reports=(),
          min_cavity_depth=6, min_overhang_area=64, max_overhang_warnings=30, max_errors_per_kind=50):
    """Audit built geometry and proposed bounds. The source is never opened for writing."""
    bounds = box_bounds(bounds)
    _integer(min_cavity_depth, 'min_cavity_depth', 1)
    _integer(min_overhang_area, 'min_overhang_area', 1)
    _integer(max_overhang_warnings, 'max_overhang_warnings', 0)
    _integer(max_errors_per_kind, 'max_errors_per_kind', 0)
    if connectivity not in (6, 26):
        raise ValueError('Connectivity must be 6 or 26')
    if facade_span is not None and facade_span < 4:
        raise ValueError('Facade sample span must be at least four blocks')
    world_limit = (bounds[0], MIN_Y, bounds[2], bounds[3], MAX_Y, bounds[5])
    declared = (_intersection(box_bounds(site), (-30_000_000, MIN_Y, -30_000_000,
                                                  30_000_000, MAX_Y, 30_000_000))
                if site is not None else (-30_000_000, MIN_Y, -30_000_000, 30_000_000, MAX_Y, 30_000_000))
    errors = _AuditErrors(max_errors_per_kind)
    _check_intents(intents, declared, errors)
    scan = _intersection(bounds, world_limit)
    if scan is None:
        return errors.report([])
    source = _Source(source)
    @lru_cache(maxsize=8192)
    def structural(state):
        base = _base(state)
        return base not in _AIR and not any(
            base.endswith(name[1:]) if name.startswith('*') else base == name for name in decorations)
    terrain = effective_terrain(terrain)
    if support_y is None and terrain is None:
        support_y = scan[1]
    groups = _Connectivity(connectivity, terrain, support_y)
    facades = _Facades(scan) if facade_span is not None else None
    outside_groups = _Connectivity(6, None, None) if site is not None else None
    n_sections, n_structural, n_non_air = 0, 0, 0
    occupied_bounds = None
    occupied_chunks = set()
    nodes = list(nodes)
    if features is None:
        features = source.patch.features if source.patch is not None else ()
    features = list(features)
    overhangs = _Overhangs(scan[1], min_cavity_depth, terrain, nodes, features) if max_overhang_warnings else None
    surfaces = {}
    top_types = {}
    for origin, ids, palette in source.sections(scan):
        n_sections += 1
        if len(palette) == 1 and _base(palette[0]) in _AIR:
            continue
        keep = np.ones((16, 16, 16), dtype=bool)
        xx = np.ogrid[origin[0] : origin[0] + 16, origin[1] : origin[1] + 16, origin[2] : origin[2] + 16]
        for axis, coord in enumerate(xx):
            keep &= (coord >= scan[axis]) & (coord <= scan[axis + 3])
        present = _non_air_palette(tuple(palette))[ids] & keep
        if present.any():
            n_non_air += int(present.sum())
            occupied_chunks.add((origin[0] >> 4, origin[2] >> 4))
            tile = (origin[0], origin[2])
            if tile not in surfaces:
                surfaces[tile] = (np.full((16, 16), MIN_Y - 1, dtype=np.int16), np.zeros((16, 16), bool))
            heights, bare = surfaces[tile]
            local_top = 15 - present[:, ::-1, :].argmax(axis=1)
            xs, zs = np.nonzero(present.any(axis=1) & (origin[1] + local_top > heights))
            heights[xs, zs] = origin[1] + local_top[xs, zs]
            terrain_material = np.array([_base(state) in _BARE_TERRAIN for state in palette])
            bare[xs, zs] = terrain_material[ids[xs, local_top[xs, zs], zs]]
            if land_use_masks is not None:
                if tile not in top_types:
                    top_types[tile] = np.zeros((16, 16), dtype=np.uint8)
                # Material-only first pass. Road decks sharing roof materials are
                # resolved at their observed elevation during the 2-D comparison.
                codes = [4 if _base(s) in {'stone', 'gravel', 'cobblestone', 'andesite', 'diorite'} else
                         2 if _base(s) in ('dirt_path', 'yellow_concrete') else
                         3 if _base(s) == 'water' else 1 if _Facades._cover(_base(s)) == 1 else 0
                         for s in palette]
                top_types[tile][xs, zs] = np.asarray(codes)[ids[xs, local_top[xs, zs], zs]]
            projections = [np.flatnonzero(present.any(axis=axes)) for axes in ((1, 2), (0, 2), (0, 1))]
            bbox = tuple(start + int(p[0]) for start, p in zip(origin, projections)) + tuple(
                start + int(p[-1]) for start, p in zip(origin, projections)
            )
            occupied_bounds = bbox if occupied_bounds is None else _union_box(occupied_bounds, bbox)
        if outside_groups is not None:
            in_site = np.ones_like(keep) if declared is not None else np.zeros_like(keep)
            if declared is not None:
                for axis, coord in enumerate(xx):
                    in_site &= (coord >= declared[axis]) & (coord <= declared[axis + 3])
            outside = present & ~in_site
            if outside.any():
                outside_groups.add(outside, origin)
        occupied = np.array([structural(state) for state in palette])[ids] & keep
        if occupied.any():
            n_structural += int(occupied.sum())
            groups.add(occupied, origin)
            if overhangs is not None:
                overhangs.add(occupied, origin)
        if facades is not None:
            facades.add(ids, origin, palette)
    if outside_groups is not None:
        for item in outside_groups.groups.items:
            if item is not None:
                errors.add('out_of_bounds', item[1], source='stored', voxel_count=item[0])
    n_components = floating_voxels = 0
    floating_visibility = Counter()
    for item in groups.groups.items:
        if item is None:
            continue
        n_components += 1
        count, box, grounded, foot = item
        if not grounded:
            span = max(b - a for a, b in zip(box[:3], box[3:]))
            visibility = 'visible' if count >= 8 or span >= 2 else 'crumb' if count <= 3 else 'small'
            floating_visibility[visibility] += 1
            floating_voxels += count
            errors.add('floating_component', box, voxel_count=count, visibility=visibility, foot=foot)
    for kind, box, details in _features(source, features, structural):
        errors.add(kind, box, **details)
    graph, route_errors = walk_graph(
        source, nodes, features, structural, lambda kind, box, **details: (kind, box, details),
        mask=walk_mask, headroom=headroom, max_errors_per_kind=max(1, max_errors_per_kind)
    )
    for kind, box, details in route_errors:
        errors.add(kind, box, **details)
    # The walk graph already sampled its clusters. Include the ones it did not return.
    errors.counts.update(Counter(graph['cluster_counts']) - Counter(kind for kind, _, _ in route_errors))
    for conflict in overlaps:
        if conflict['kind'] != 'registered_carve':
            errors.add(conflict['kind'], conflict['bbox'],
                       **{k: v for k, v in conflict.items() if k not in ('kind', 'bbox')})
    use = land_use_summary(nodes,bounds,surfaces)
    delivery, defects = delivery_evidence(source, nodes, search_bounds if search_bounds is not None else scan,
                                          road_surfaces, visibility_reports)
    delivery['decomposed_metrics']['world_cells'] = dict(non_air=n_non_air, structural=n_structural)
    for kind, box, details in defects:
        errors.add(kind, box, **details)
    if land_use_masks is not None:
        domain = _intersection(scan, declared) if declared is not None else None
        use['masks'] = masked_land_use(domain, nodes, surfaces,
                                       top_types, land_use_masks, road_surfaces)
    warnings = facades.findings(facade_span) if facades is not None else []
    if overhangs is not None:
        largest = nsmallest(max_overhang_warnings, overhangs.clusters(min_overhang_area),
                            key=lambda c: (-c[0], -c[1], c[2]))
        warnings.extend(_finding('unsupported_overhang', box, area=area, max_cavity_depth=depth)
                        for area, depth, box in largest)
    coverage, exposed = facades.coverage(facade_span) if facades is not None else ({}, [])
    warnings.extend(exposed)
    if use['roof_share'] > 0.65 and use['public_realm_share'] < 0.15:
        warnings.append(_finding('overpacked_roofs',bounds))
    report = errors.report(warnings)
    floating = sorted((f for f in report['errors'] if f['kind'] == 'floating_component'),
                      key=lambda f: -f['voxel_count'])
    for f in floating:
        f['gap_to_ground'] = source.gap(f.pop('foot'), scan[1], terrain, structural)
    return {
        **report,
        **delivery,
        'coverage': coverage,
        'land_use_summary': use,
        'walk_graph': graph,
        'floating_closeups': [f['closeup_camera'] for f in floating[:20]],
        'stats': {
            **report['stats'],
            'sections': n_sections,
            'structural_voxels': n_structural,
            'components': n_components,
            'non_air_voxels': n_non_air,
            'occupied_chunks': len(occupied_chunks),
            'occupied_bounds': occupied_bounds,
            'floating_components': errors.counts['floating_component'],
            'floating_voxels': floating_voxels,
            'walk_components': graph['components'],
            'visible_floating': floating_visibility['visible'],
            'crumb_floating': floating_visibility['crumb'],
            'small_floating': floating_visibility['small'],
            **{
                kind: errors.counts[kind]
                for kind in (
                    'broken_stairway',
                    'unauthorized_carve',
                    'unauthorized_overwrite',
                    'unregistered_barrier',
                    'blocked_stairway',
                    'blocked_arch',
                )
            },
        },
    }
