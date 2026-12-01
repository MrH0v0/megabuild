"""Route and land-use checks on published blocks and registered scene footprints."""

from collections import Counter, defaultdict
import numpy as np

from .scene import DIRECTIONS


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


def walk_graph(source, nodes, features, structural, finding, *, mask=(), headroom=4):
    if type(headroom) != int or headroom < 1:
        raise ValueError('Invalid walking headroom')
    columns = defaultdict(set)
    errors = []
    reported = set()

    def flag(kind, a, b):
        key = (kind, tuple(sorted((tuple(a), tuple(b)))))
        if key not in reported:
            reported.add(key)
            errors.append(finding(kind, (*map(min, zip(a, b)), *map(max, zip(a, b))), samples=[a, b]))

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
    return dict(components=len(sizes), component_sizes=sorted(sizes, reverse=True), ports=len(ports)), errors
