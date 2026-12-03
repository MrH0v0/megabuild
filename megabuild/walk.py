"""Route and land-use checks on published blocks and registered scene footprints."""

from collections import Counter, defaultdict
from functools import lru_cache
from heapq import heapify, heappop, heappush
from itertools import product
from math import inf

import numpy as np

from .anvil import UNSET
from .evidence import EndpointSpec, ReachabilityStatus, _integer
from .geometry import VoxelPatch, box_bounds
from .scene import DIRECTIONS


_CLEAR, _CLIMB, _FLUID, _SOLID, _UNKNOWN = range(5)
_UNIFORM = tuple(bytes([m]) * 4096 for m in range(5))


@lru_cache(maxsize=2048)
def _walk_material(state):
    name, _, props = (state or 'air').removeprefix('minecraft:').partition('[')
    if name in ('ladder', 'vine', 'scaffolding'):
        return _CLIMB
    if name.endswith('_trapdoor') and 'open=true' in props:
        return _CLEAR
    if name in ('water', 'lava'):
        return _FLUID
    if name in ('air', 'cave_air', 'void_air', 'structure_void', 'light', 'torch',
                'wall_torch', 'short_grass', 'tall_grass', 'glow_lichen'):
        return _CLEAR
    return _SOLID


def solid_block(state):
    return _walk_material(state) == _SOLID


class _WalkMaterials:
    """Per-check XYZ material sections, with sparse reads for state-only sources."""

    def __init__(self, source):
        self.source = source
        self.sections = {}
        self.loaded_columns = set()
        patch = source if isinstance(source, VoxelPatch) else getattr(source, 'patch', None)
        self.patch = patch if isinstance(patch, VoxelPatch) else None
        self.reader = getattr(source, 'world', None) or getattr(source, 'reader', None)
        self.changes = getattr(source, 'changes', None)
        if self.patch is not None:
            self.palette = np.full(UNSET + 1, _CLEAR, np.uint8)
            self.palette[:len(self.patch.palette)] = [_walk_material(s) for s in self.patch.palette.states]

    def _load_column(self, cx, cz):
        # Anvil decompresses a whole chunk. Keep its compact materials for all
        # heights so crossing the audit reader's 32-chunk window cannot reread it.
        if hasattr(self.source, '_chunk'):
            chunk = self.source._chunk(cx << 4, cz << 4)
        else:
            cache = getattr(self.reader, 'chunks', {})
            resident = (cx, cz) in cache
            chunk = self.reader.chunk(cx, cz)
            if not resident:
                cache.pop((cx, cz), None)
        if chunk is not None:
            for sy, (ids, states) in chunk[1].items():
                palette = [_walk_material(s) for s in states]
                if len(set(palette)) == 1:
                    if palette[0] == _CLEAR:
                        continue
                    section = _UNIFORM[palette[0]]
                else:
                    section = np.asarray(palette, dtype=np.uint8)[ids.transpose(2, 0, 1)].tobytes()
                self.sections[cx, sy, cz] = section
        self.loaded_columns.add((cx, cz))

    def _section(self, key):
        if self.patch is not None:
            ids = self.patch.sections.get(key)
            section = _UNIFORM[_CLEAR] if ids is None else self.palette[ids].tobytes()
        elif hasattr(self.reader, 'chunk'):
            cx, _, cz = key
            if (cx, cz) not in self.loaded_columns:
                self._load_column(cx, cz)
            section = self.sections.get(key, _UNIFORM[_CLEAR])
        else:
            section = bytearray(_UNIFORM[_UNKNOWN])
        self.sections[key] = section
        return section

    def at(self, x, y, z):
        if self.changes:
            override = self.changes.get((x, y, z))
            if override is not None:
                return _walk_material(override)
        key = (x >> 4, y >> 4, z >> 4)
        section = self.sections.get(key)
        if section is None:
            section = self._section(key)
        offset = ((x & 15) << 8) | ((y & 15) << 4) | (z & 15)
        value = section[offset]
        if value == _UNKNOWN:
            section[offset] = value = _walk_material(self.source.state(x, y, z))
        return value

    def is_solid(self, x, y, z):
        return self.at(x, y, z) == _SOLID


class _StartBudget:
    """Limit candidate inspections, with one lookahead to distinguish exact exhaustion."""

    def __init__(self, limit):
        self.remaining = limit
        self.truncated = False

    def take(self, candidates):
        for point in candidates:
            if not self.remaining:
                self.truncated = True
                return
            self.remaining -= 1
            yield point


def find_endpoint_path(source, starts, endpoint, bounds, max_visited=200000):
    """Budgeted multi-source A* on floor coordinates, including ladder rungs.

    Bounds limit candidate stance coordinates (body clearance is read from the
    source). An endpoint is an inclusive floor box or a single floor point.
    visited counts settled stances, including a goal reached on the final pop.
    """
    _integer(max_visited, 'max_visited', 1)
    budget = _StartBudget(max_visited)
    return _find_endpoint_path(source, budget.take(starts), endpoint, bounds, max_visited, budget)


def _find_endpoint_path(source, starts, endpoint, bounds, max_visited, budget):
    bounds = box_bounds(bounds)
    target, = EndpointSpec(expected_endpoints=[endpoint]).expected_endpoints
    if len(target) == 3:
        target = target * 2

    materials = source if isinstance(source, _WalkMaterials) else _WalkMaterials(source)
    material = materials.at

    def obstruction(point):
        x, y, z = point
        feet = material(x, y + 1, z)
        if feet not in (_CLEAR, _CLIMB):
            return (x, y + 1, z), 'body_blocked'
        if material(x, y + 2, z) not in (_CLEAR, _CLIMB):
            return (x, y + 2, z), 'body_blocked'
        if feet != _CLIMB and material(x, y, z) not in (_SOLID, _CLIMB):
            return point, 'missing_footing'
        return None

    def inside(p):
        return all(bounds[i] <= p[i] <= bounds[i + 3] for i in range(3))

    def nearest_target(p):
        return tuple(max(target[i], min(v, target[i + 3])) for i, v in enumerate(p))

    def distance_to_target(p):
        return sum(max(lo - v, 0, v - hi) for v, lo, hi in zip(p, target, target[3:]))

    def passage(p, q):
        x, y, z = p
        a, h, c = q
        blocked = obstruction(q)
        if blocked:
            return blocked
        if (x, z) == (a, c):
            if _CLIMB not in (material(x, y + 1, z), material(a, h + 1, c)):
                return (a, min(y, h) + 1, c), 'missing_climb'
        elif y != h:
            # The head passes one block higher on the lower side of a step.
            low = p if y < h else q
            head = (low[0], low[1] + 3, low[2])
            if material(*head) not in (_CLEAR, _CLIMB):
                return head, 'body_blocked'
        return None

    parents = {tuple(p): None for p in starts if inside(p) and not obstruction(p)}
    if not parents:
        return dict(status='undetermined', reason='start_budget' if budget.truncated else 'no_walkable_road')
    costs = dict.fromkeys(parents, 0)
    # Prefer smaller remaining distance, then XYZ, for reproducible equal-f ties.
    queue = []
    for p in parents:
        h = distance_to_target(p)
        queue.append((h, h, p))
    heapify(queue)
    # A stair moves along two axes. Charging both keeps Manhattan distance
    # consistent for steps as well as flat and ladder moves.
    moves = [(dx, dy, dz, 1 + abs(dy)) for dx, dz in DIRECTIONS.values() for dy in (0, 1, -1)]
    moves.extend(((0, 1, 0, 1), (0, -1, 0, 1)))
    visited = 0
    best_distance = inf
    touched_boundary = False
    while queue:
        priority, distance, p = heappop(queue)
        cost = costs[p]
        if priority != cost + distance:
            continue
        visited += 1
        if distance == 0:
            path = []
            while p is not None:
                path.append(p)
                p = parents[p]
            return dict(status='reachable', path=path[::-1], visited=visited)
        if distance < best_distance:
            best_distance, last, closest = distance, p, nearest_target(p)
        if visited == max_visited:
            return dict(status='undetermined', reason='search_budget', last_reachable=last,
                        nearest_target=closest, visited=visited, max_visited=max_visited)
        x, y, z = p
        for dx, dy, dz, step_cost in moves:
            q = (x + dx, y + dy, z + dz)
            new_cost = cost + step_cost
            if new_cost >= costs.get(q, inf) or passage(p, q):
                continue
            if not inside(q):
                touched_boundary = True
                continue
            parents[q] = p
            costs[q] = new_cost
            h = distance_to_target(q)
            heappush(queue, (new_cost + h, h, q))

    if budget.truncated:
        return dict(status='undetermined', reason='start_budget', last_reachable=last,
                    nearest_target=closest, visited=visited, max_visited=max_visited)
    status = ReachabilityStatus.from_search(reached=False, touched_boundary=touched_boundary)
    result = dict(status=status.value, last_reachable=last, nearest_target=closest)
    if touched_boundary:
        return dict(result, reason='search_boundary')
    # A direct step toward the nearest goal was rejected; replay it to locate
    # the obstructing body cell, absent support or missing vertical access.
    axis = next(i for i in (0, 2, 1) if closest[i] != last[i])
    step = list(last)
    step[axis] += 1 if closest[axis] > last[axis] else -1
    blocked, reason = passage(last, tuple(step))
    return dict(result, blocking_xyz=blocked, reason=reason)


def land_use_summary(nodes, bounds, surfaces):
    """Sweep footprint rectangles; later layers win each overlap exactly once."""
    public = {'plaza', 'promenade', 'garden', 'park', 'water', 'water_court', 'road', 'buffer'}
    boxes = [(n['bbox'], n['land_use']) for n in nodes if n.get('land_use')]
    counts = Counter()
    edges = sorted({v for b, _ in boxes for v in (b[0], b[3] + 1)})
    for left, right in zip(edges, edges[1:]):
        active = [(b, use) for b, use in boxes if b[0] <= left <= b[3]]
        zs = sorted({v for b, _ in active for v in (b[2], b[5] + 1)})
        for z, next_z in zip(zs, zs[1:]):
            use = next((u for b, u in reversed(active) if b[2] <= z <= b[5]), None)
            if use:
                counts[use] += (right - left) * (next_z - z)
    total = (bounds[3] - bounds[0] + 1) * (bounds[5] - bounds[2] + 1)
    roof = sum(counts[k] for k in ('roof', 'building', 'residential', 'market', 'academy', 'civic'))
    bare_count = counts['bare_terrain']
    for (x, z), (_, bare) in surfaces.items():
        for b, _ in boxes:
            x0, x1 = max(x, b[0]), min(x + 15, b[3])
            z0, z1 = max(z, b[2]), min(z + 15, b[5])
            if x0 <= x1 and z0 <= z1:
                bare[x0 - x : x1 - x + 1, z0 - z : z1 - z + 1] = False
        bare_count += int(bare.sum())
    return dict(
        area=total,
        areas=dict(counts),
        roof_share=roof / total,
        public_realm_share=sum(counts[k] for k in public) / total,
        bare_terrain_share=bare_count / total,
        functional_coverage_share=(sum(counts.values()) - counts['bare_terrain']) / total,
    )


_ADJACENT = tuple(product((-1, 0, 1), repeat=3))


def _error_clusters(edges):
    """Group same-kind reports whose endpoints touch in the 3D block grid."""
    by_point = defaultdict(list)
    for edge in edges:
        a, b = edge
        by_point[a].append(edge)
        if a != b:
            by_point[b].append(edge)

    for seed in tuple(edges):
        if seed not in edges:
            continue
        singleton = list(edges[seed])
        low, high = [seed[0]] * 3, [seed[0]] * 3
        size = 0
        stack = [seed]
        while stack:
            edge = stack.pop()
            if edges.pop(edge, None) is None:
                continue
            size += 1
            for point in edge:
                for axis in range(3):
                    if point[axis] < low[axis][axis]:
                        low[axis] = point
                    if point[axis] > high[axis][axis]:
                        high[axis] = point
                x, y, z = point
                # Consume each spatial bucket once, even where many edges meet.
                for dx, dy, dz in _ADJACENT:
                    stack.extend(by_point.pop((x + dx, y + dy, z + dz), ()))
        box = tuple(p[i] for group in (low, high) for i, p in enumerate(group))
        samples = singleton if size == 1 else list(dict.fromkeys(low + high))
        yield size, box, samples


def walk_graph(source, nodes, features, structural, finding, *, mask=(), headroom=4, max_errors_per_kind=50):
    if type(headroom) != int or headroom < 1:
        raise ValueError('Invalid walking headroom')
    _integer(max_errors_per_kind, 'max_errors_per_kind', 1)
    columns = defaultdict(set)
    reports = defaultdict(dict)

    def flag(kind, a, b):
        key = tuple(sorted((tuple(a), tuple(b))))
        reports[kind].setdefault(key, (a, b))

    def walkable(x, y, z):
        return structural(source.state(x, y, z)) and all(
            not structural(source.state(x, y + i, z)) for i in range(1, headroom + 1)
        )

    def add(point):
        x, y, z = point
        if walkable(x, y, z):
            columns[x, z].add(y)
        else:
            flag('unregistered_barrier', point, point)

    for point in mask:
        add(point)
    endpoints = []
    for segment, f in enumerate(features):
        if f.get('kind') != 'stairs':
            continue
        cells = [tuple(c) for c in f['cells']]
        for a, b in f.get('treads', [(p, p) for p in cells]):
            for x in range(min(a[0], b[0]), max(a[0], b[0]) + 1):
                for z in range(min(a[2], b[2]), max(a[2], b[2]) + 1):
                    if walkable(x, a[1], z):
                        columns[x, z].add(a[1])
        if len(cells) > 1:
            for p, q in [(cells[0], cells[1]), (cells[-1], cells[-2])]:
                endpoints.append((segment, p, (p[0] - q[0], p[2] - q[2])))
    for i, (segment, p, (dx, dz)) in enumerate(endpoints):
        for other, q, direction in endpoints[i + 1 :]:
            if segment == other or direction != (-dx, -dz):
                continue
            horizontal = (q[0] - p[0], q[2] - p[2])
            if horizontal in ((dx, dz), (2 * dx, 2 * dz)):
                middle = [y for y in range(p[1] - 1, p[1] + 2) if walkable(p[0] + dx, y, p[2] + dz)]
                if not any(abs(y - p[1]) <= 1 and abs(y - q[1]) <= 1 for y in middle):
                    flag('stair_join_mismatch', p, q)
                elif horizontal == (dx, dz) and abs(q[1] - p[1]) > 1:
                    flag('stair_join_mismatch', p, q)
    ports = {}
    links = []
    for n in nodes:
        b = n['bbox']
        if n['kind'] in ('bridge', 'road', 'plaza', 'stair'):
            for x in range(b[0], b[3] + 1):
                for z in range(b[2], b[5] + 1):
                    for y in range(b[4], b[1] - 1, -1):
                        if structural(source.state(x, y, z)):
                            add((x, y, z))
                            break
        node_ports = dict(n.get('ports', {}))
        if n['kind'] == 'bridge' and not node_ports:
            along_x = b[3] - b[0] >= b[5] - b[2]
            for i, face in enumerate(('west', 'east') if along_x else ('north', 'south')):
                x = b[3 * i] if along_x else (b[0] + b[3]) // 2
                z = (b[2] + b[5]) // 2 if along_x else b[2 + 3 * i]
                heights = [h for h in columns.get((x, z), ()) if b[1] <= h <= b[4]]
                node_ports[face] = dict(xyz=(x, max(heights, default=b[1]), z), facing=face)
        for name, port in node_ports.items():
            if port.get('kind', 'walk') != 'walk':
                continue
            p = tuple(port['xyz'])
            key = n['id'] + '.' + name
            ports[key] = p
            add(p)
            targets = port.get('connects_to', ())
            if isinstance(targets, str):
                targets = [targets]
            links.extend((key, target) for target in targets)
            if n['kind'] not in ('bridge', 'stair') or not port.get('facing'):
                continue
            dx, dz = DIRECTIONS[port['facing']]
            width = port.get('width', 1)
            for lane in range(-(width // 2), width - width // 2):
                x, z = p[0] + dx + lane * dz, p[2] + dz + lane * dx
                if not any(walkable(x, y, z) for y in range(p[1] - 1, p[1] + 2)):
                    flag(
                        'bridge_unlanded' if n['kind'] == 'bridge' else 'stair_join_mismatch', p, (x, p[1], z)
                    )
    for _, p, (dx, dz) in endpoints:
        near = columns.get((p[0] + dx, p[2] + dz))
        if not near:
            continue
        nearest_y = min(near, key=lambda y: abs(y - p[1]))
        if abs(nearest_y - p[1]) > 1:
            flag('stair_join_mismatch', p, (p[0] + dx, nearest_y, p[2] + dz))
    components = {}
    sizes = []
    for (x, z), levels in columns.items():
        for y in levels:
            seed = (x, y, z)
            if seed in components:
                continue
            label = len(sizes)
            stack = [seed]
            components[seed] = label
            size = 0
            while stack:
                a, h, c = stack.pop()
                size += 1
                for dx, dz in DIRECTIONS.values():
                    xx, zz = a + dx, c + dz
                    near = columns.get((xx, zz), ())
                    if near and min(abs(v - h) for v in near) > 1:
                        flag('unregistered_barrier', (a, h, c), (xx, min(near, key=lambda v: abs(v - h)), zz))
                    for v in near:
                        q = (xx, v, zz)
                        if abs(v - h) <= 1 and q not in components:
                            components[q] = label
                            stack.append(q)
            sizes.append(size)
    for a, b in links:
        first = components.get(ports[a])
        second = components.get(ports.get(b))
        if first is not None and first == second:
            continue
        p, q = ports[a], ports.get(b, ports[a])
        if first is not None and second is not None:
            # Bound the nearest-pair search by X distance, then compare the
            # remaining candidates using grid (Manhattan) distance in XYZ.
            candidates = np.array(sorted(k for k, label in components.items() if label == second))
            best = sum(abs(v - w) for v, w in zip(p, q)) + 1
            for point, label in components.items():
                if label != first:
                    continue
                lo, hi = candidates[:, 0].searchsorted([point[0] - best, point[0] + best + 1])
                if lo < hi:
                    near = candidates[lo:hi]
                    distances = abs(near - point).sum(1)
                    index = distances.argmin()
                    if distances[index] < best:
                        best = int(distances[index])
                        p, q = point, near[index].tolist()
        flag('disconnected_ports', p, q)
    error_counts = {kind: len(edges) for kind, edges in reports.items()}
    cluster_counts = Counter()
    errors = []
    for kind, edges in reports.items():
        # Bucket by integer size so even a very large limit needs no full sort.
        by_size = defaultdict(list)
        for size, box, samples in _error_clusters(edges):
            cluster_counts[kind] += 1
            if len(by_size[size]) < max_errors_per_kind:
                by_size[size].append((box, samples))
        remaining = max_errors_per_kind
        for size in range(max(by_size), 0, -1):
            for box, samples in by_size.get(size, ())[:remaining]:
                errors.append(finding(kind, box, samples=samples, cluster_size=size))
                remaining -= 1
            if not remaining:
                break
    return dict(components=len(sizes), component_sizes=sorted(sizes, reverse=True), ports=len(ports),
                error_counts=error_counts, total_barriers=error_counts.get('unregistered_barrier', 0),
                cluster_counts=dict(cluster_counts), truncated_count=sum(cluster_counts.values()) - len(errors)), errors
