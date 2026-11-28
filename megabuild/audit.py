"""Deterministic site audits using streamed section geometry and explicit build intents."""
from __future__ import annotations

from collections import defaultdict, OrderedDict
from functools import lru_cache
from itertools import product
import math

import numpy as np

from .anvil import AIR, MIN_Y, MAX_Y, UNSET, mc
from .geometry import VoxelPatch, box_bounds

_AIR = frozenset(('air', 'cave_air', 'void_air', 'barrier', 'structure_void', 'light'))
DECORATIONS = ('water', 'lava', 'lantern', 'soul_lantern', 'chain', 'iron_chain', 'torch', 'wall_torch',
               'vine', 'glow_lichen', 'short_grass', 'tall_grass', 'fern', '*_leaves', '*_flower', '*_sapling')
_VIEWS = (('west', 0, -1), ('east', 0, 1), ('north', 2, -1), ('south', 2, 1))
_WALL_STEMS = ('quartz', 'diorite', 'calcite', 'stone_bricks', 'sandstone', 'concrete', 'terracotta',
               'bricks', 'smooth_stone', 'deepslate_tiles')


@lru_cache(maxsize=8192)
def _base(state):
    return state.partition('[')[0].removeprefix('minecraft:')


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


def _intent_findings(intents, allowed):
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
    result = []
    for cluster in clusters:
        box = cluster[0]
        for item in cluster[1:]:
            box = _union_box(box, item)
        result.append(_finding('out_of_bounds', box, source='intent', voxel_count=_union_volume(cluster)))
    return result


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
        for origin, ids, palette in self.world._box_sections(*bounds, retain_chunks=False, chunks=chunks):
            yield origin, ids, palette

    def state(self, x, y, z):
        if self.patch is not None:
            return self.patch.state(x, y, z) or AIR
        key = x >> 4, z >> 4
        if key not in self.cache:
            self.cache[key] = self.world.chunk(*key)
            self.world.chunks.pop(key, None)
            if len(self.cache) > 32:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        chunk = self.cache[key]
        if chunk is None or y >> 4 not in chunk[1]:
            return AIR
        ids, palette = chunk[1][y >> 4]
        return palette[ids[y & 15, z & 15, x & 15]]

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

    def _grounded(self, mask, origin, bounds):
        x, y, z = origin
        if self.support_y is not None and bounds[1] <= self.support_y:
            if mask[:, :max(0, self.support_y - y + 1), :].any():
                return True
        if self.terrain is not None:
            xx, yy, zz = np.ogrid[x:x + 16, y:y + 16, z:z + 16]
            return bool((mask & (self.terrain.sdf(xx, yy, zz) <= 0)).any())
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
        self.materials = {AIR: 0}
        self.wall = [False]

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
        for view, axis, sign in _VIEWS:
            depth, material = self.faces[view]
            samples = occupied if sign < 0 else np.flip(occupied, axis)
            p = samples.argmax(axis=axis)
            if sign > 0:
                p = voxels.shape[axis] - 1 - p
            surface = np.take_along_axis(voxels, np.expand_dims(p, axis), axis=axis).squeeze(axis)
            orth = 2 - axis
            rows, columns = position[1] - self.bounds[1], position[orth] - self.bounds[orth]
            if axis == 2:
                p, surface = p.T, surface.T
            area = np.s_[rows:rows + surface.shape[0], columns:columns + surface.shape[1]]
            distance = sign * (p + position[axis])
            closest = (surface != 0) & (distance > depth[area])
            depth[area][closest] = distance[closest]
            material[area][closest] = surface[closest]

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
                    if ((dist == focal) & mask).mean() < 0.97 or np.unique(blocks[mask]).size > 2:
                        vertical = (dist[1:] == dist[:-1]) & (blocks[1:] == blocks[:-1])
                        horizontal = (dist[:, 1:] != dist[:, :-1]) | (blocks[:, 1:] != blocks[:, :-1])
                        if vertical.mean() < 0.91 or not 0.10 <= horizontal.mean() <= 0.65:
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


def _features(source, features, structural):
    errors = []
    for feature in features:
        kind = feature['kind']
        cells = [tuple(map(int, cell)) for cell in feature['cells']]
        if kind == 'arch':
            blocked = set()
            for (x, low, z), (end_x, high, end_z) in feature.get('clearance_spans', ()):
                if x != end_x or z != end_z or high < low:
                    raise ValueError('Arch clearance spans must be ordered and vertical')
                blocked.update((x, y, z) for y in range(low, high + 1) if _base(source.state(x, y, z)) not in _AIR)
            blocked.update(cell for cell in cells if _base(source.state(*cell)) not in _AIR)
            blocked = sorted(blocked)
        elif kind == 'stairs':
            blocked = []
            for i, (x, y, z) in enumerate(cells):
                invalid = (not structural(source.state(x, y, z)) or not structural(source.state(x, y - 1, z))
                           or any(_base(source.state(x, y + dy, z)) not in _AIR for dy in (1, 2)))
                if i:
                    px, py, pz = cells[i - 1]
                    invalid |= abs(px - x) + abs(pz - z) != 1 or abs(py - y) > 1
                if invalid:
                    blocked.append((x, y, z))
            for x, y, z in feature.get('landings', ()):
                if not structural(source.state(x, y, z)):
                    blocked.append((x, y, z))
        else:
            raise ValueError(f'Unknown geometry feature {kind!r}')
        if blocked:
            box = tuple(map(min, zip(*blocked))) + tuple(map(max, zip(*blocked)))
            errors.append(_finding('blocked_arch' if kind == 'arch' else 'broken_stairway', box,
                                   feature=feature.get('name', kind), voxel_count=len(blocked),
                                   first_cells=[list(cell) for cell in blocked[:16]]))
    return errors


def audit(source, bounds, *, site=None, terrain=None, support_y=None, intents=(), features=None,
          connectivity=6, decorations=DECORATIONS, facade_span=24):
    """Audit built geometry and proposed bounds. The source is never opened for writing."""
    bounds = box_bounds(bounds)
    if connectivity not in (6, 26):
        raise ValueError('Connectivity must be 6 or 26')
    if facade_span is not None and facade_span < 4:
        raise ValueError('Facade sample span must be at least four blocks')
    world_limit = (bounds[0], MIN_Y, bounds[2], bounds[3], MAX_Y, bounds[5])
    declared = (_intersection(box_bounds(site), (-30_000_000, MIN_Y, -30_000_000,
                                                  30_000_000, MAX_Y, 30_000_000))
                if site is not None else (-30_000_000, MIN_Y, -30_000_000, 30_000_000, MAX_Y, 30_000_000))
    errors = _intent_findings(intents, declared)
    scan = _intersection(bounds, world_limit)
    if scan is None:
        return {'passed': not errors, 'errors': errors, 'warnings': [],
                'closeup_cameras': [f['closeup_camera'] for f in errors]}
    source = _Source(source)
    @lru_cache(maxsize=8192)
    def structural(state):
        base = _base(state)
        return base not in _AIR and not any(
            base.endswith(name[1:]) if name.startswith('*') else base == name for name in decorations)
    if support_y is None and terrain is None:
        support_y = scan[1]
    groups = _Connectivity(connectivity, terrain, support_y)
    facades = _Facades(scan) if facade_span is not None else None
    outside_groups = _Connectivity(6, None, None) if site is not None else None
    n_sections, n_structural = 0, 0
    for origin, ids, palette in source.sections(scan):
        n_sections += 1
        if len(palette) == 1 and _base(palette[0]) in _AIR:
            continue
        keep = np.ones((16, 16, 16), dtype=bool)
        xx = np.ogrid[origin[0]:origin[0] + 16, origin[1]:origin[1] + 16, origin[2]:origin[2] + 16]
        for axis, coord in enumerate(xx):
            keep &= (coord >= scan[axis]) & (coord <= scan[axis + 3])
        if outside_groups is not None:
            in_site = np.ones_like(keep) if declared is not None else np.zeros_like(keep)
            if declared is not None:
                for axis, coord in enumerate(xx):
                    in_site &= (coord >= declared[axis]) & (coord <= declared[axis + 3])
            outside = np.array([_base(state) not in _AIR for state in palette])[ids] & keep & ~in_site
            if outside.any():
                outside_groups.add(outside, origin)
        occupied = np.array([structural(state) for state in palette])[ids] & keep
        if occupied.any():
            n_structural += int(occupied.sum())
            groups.add(occupied, origin)
        if facades is not None:
            facades.add(ids, origin, palette)
    if outside_groups is not None:
        errors.extend(_finding('out_of_bounds', item[1], source='stored', voxel_count=item[0])
                      for item in outside_groups.groups.items[1:] if item is not None)
    n_components = 0
    for item in groups.groups.items[1:]:
        if item is None:
            continue
        n_components += 1
        count, box, grounded, foot = item
        if not grounded:
            errors.append(_finding('floating_component', box, voxel_count=count,
                                   gap_to_ground=source.gap(foot, scan[1], terrain, structural)))
    if features is None:
        features = source.patch.features if source.patch is not None else ()
    errors.extend(_features(source, features, structural))
    errors.sort(key=lambda finding: (finding['kind'], finding['bbox']))
    warnings = facades.findings(facade_span) if facades is not None else []
    return {'passed': not errors, 'errors': errors, 'warnings': warnings,
            'closeup_cameras': [f['closeup_camera'] for f in (*errors, *warnings)],
            'stats': {'sections': n_sections, 'structural_voxels': n_structural, 'components': n_components,
                      'out_of_bounds': sum(f['voxel_count'] for f in errors if f['kind'] == 'out_of_bounds'),
                      'floating_components': sum(f['kind'] == 'floating_component' for f in errors)}}
