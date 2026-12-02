"""Build disposable massing from inclusive block-coordinate envelopes.

Each shape object has a type. A wall takes XZ points, thickness and inclusive
base_y/top_y (or one [bottom, top] pair per segment in segment_elevations).
A cylinder/dome takes an XZ center, radius, base_y and cylinder_height and
dome_height in blocks. An arch uses its axis as the direction of passage,
span in blocks, and absolute base_y, spring_y and crown_y.
"""

from itertools import pairwise
import math

import numpy as np

from .geometry import VoxelPatch, box_bounds
from .scene import SceneNode, resolve_column_owners

MATERIALS = dict(
    building='white_concrete',
    roof='white_concrete',
    stair='orange_concrete',
    road='yellow_concrete',
    plaza='yellow_concrete',
    promenade='yellow_concrete',
    bridge='yellow_concrete',
    park='lime_concrete',
    garden='lime_concrete',
    water='light_blue_concrete',
    water_court='light_blue_concrete',
)


def _integer(value, label):
    if type(value) is not int:
        raise ValueError(f'{label} must be an integer')
    return value


def _prism_edges(base, lid):
    yield from pairwise([*base, base[0]])
    yield from pairwise([*lid, lid[0]])
    yield from zip(base, lid)


def _wall(shape, box):
    """Sweep a ribbon along XZ block centers, sharing a cross section at each bend."""
    points = shape.get('points', shape.get('control_points'))
    if not isinstance(points, (list, tuple)) or len(points) < 2:
        raise ValueError('A wall needs at least two XZ points')
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2 or any(type(n) is not int for n in point):
            raise ValueError('Wall points must be integer XZ pairs')
        if not (box[0] <= point[0] <= box[3] and box[2] <= point[1] <= box[5]):
            raise ValueError('Wall point outside bbox')
    width = _integer(shape.get('thickness', 1), 'thickness')
    if width < 1:
        raise ValueError('thickness must be positive')
    centers = np.asarray(points, dtype=float) + 0.5
    steps = np.diff(centers, axis=0)
    lengths = np.linalg.norm(steps, axis=1)
    if (lengths == 0).any():
        raise ValueError('Consecutive wall points must differ')
    directions = steps / lengths[:, None]
    normals = directions[:, ::-1] * [-1, 1]
    # A one-block diagonal must cover a staircase of face-adjacent cells.
    diagonal_width = abs(normals).sum(axis=1)
    # Include grid-corner ties on diagonal strokes despite floating-point roundoff.
    half_widths = np.maximum(width, diagonal_width + (diagonal_width > 1) * 1e-8) / 2
    offsets = [normals[0] * half_widths[0]]
    for i, (before, after) in enumerate(pairwise(normals)):
        if np.allclose(before, after):
            offset = before * half_widths[i]
        elif np.allclose(before, -after):
            raise ValueError('Split a reversing wall into two polylines')
        else:
            # Intersect the offset rails to miter the joint.
            offset = np.linalg.solve([before, after], half_widths[i:i + 2])
        offsets.append(offset)
    offsets.append(normals[-1] * half_widths[-1])
    centers[0] -= 0.5 * directions[0]
    centers[-1] += 0.5 * directions[-1]
    offsets = np.asarray(offsets)
    limits = ([box[0], box[2]], [box[3] + 1, box[5] + 1])
    left, right = (np.clip(rail, *limits) for rail in (centers + offsets, centers - offsets))
    levels = shape.get('segment_elevations')
    if levels is None:
        levels = [(shape.get('base_y', shape.get('bottom_y', box[1])), shape.get('top_y', box[4]))] * len(steps)
    if len(levels) != len(steps):
        raise ValueError('Supply one segment_elevations pair per wall segment')
    for i, (bottom, top) in enumerate(levels):
        if not box[1] <= _integer(bottom, 'base_y') <= _integer(top, 'top_y') <= box[4]:
            raise ValueError('Wall elevations outside bbox')
        outline = [left[i], right[i], right[i + 1], left[i + 1]]
        base, lid = ([(x, y, z) for x, z in outline] for y in (bottom, top + 1))

        def inside(x, y, z, polygon=outline):
            # Half-open ray crossing gives even-width walls exactly their stated width.
            cells = False
            for (ax, az), (bx, bz) in pairwise([*polygon, polygon[0]]):
                if bz != az:
                    crosses = (az > z + 0.5) != (bz > z + 0.5)
                    cells = cells ^ (crosses & (x + 0.5 < ax + (z + 0.5 - az) * (bx - ax) / (bz - az)))
            return cells

        xs, zs = zip(*outline)
        bounds = (math.floor(min(xs)), bottom, math.floor(min(zs)),
                  math.ceil(max(xs)) - 1, top, math.ceil(max(zs)) - 1)
        yield bounds, inside, _prism_edges(base, lid)


def _round_mass(shape, box, kind):
    x0, y0, z0, x1, y1, z1 = box
    cx, cz = shape.get('center', ((x0 + x1) / 2, (z0 + z1) / 2))
    radius = shape.get('radius', min(x1 - x0, z1 - z0) / 2)
    bottom = _integer(shape.get('base_y', y0), 'base_y')
    dome = _integer(shape.get('dome_height', round(radius) if kind == 'dome' else 0), 'dome_height')
    height = _integer(shape.get('cylinder_height', y1 - bottom + 1 - dome), 'cylinder_height')
    if radius <= 0 or height < 0 or dome < 0 or height + dome < 1:
        raise ValueError('Invalid cylinder or dome dimensions')
    top = bottom + height + dome - 1
    shoulder = max(bottom, bottom + height - 1)
    bounds = (math.ceil(cx - radius), bottom, math.ceil(cz - radius),
              math.floor(cx + radius), top, math.floor(cz + radius))
    if any(bounds[i] < box[i] or bounds[i + 3] > box[i + 3] for i in range(3)):
        raise ValueError('Cylinder or dome outside bbox')

    def inside(x, y, z):
        rise = np.maximum(y - shoulder, 0) / max(1, top - shoulder)
        return ((x - cx) ** 2 + (z - cz) ** 2) / radius**2 + rise**2 <= 1

    def point(angle, y, r):
        return (cx + 0.5 + r * math.cos(angle), y, cz + 0.5 + r * math.sin(angle))

    def edges():
        angles = [i * math.tau / 16 for i in range(16)]
        for y in sorted({bottom, bottom + height}):
            ring = [point(a, y, radius) for a in angles]
            yield from pairwise([*ring, ring[0]])
        for angle in angles[::4]:
            yield point(angle, bottom, radius), point(angle, bottom + height, radius)
            if dome:
                arc = [point(angle, bottom + height + dome * math.sin(t), radius * math.cos(t))
                       for t in (i * math.pi / 8 for i in range(5))]
                yield from pairwise(arc)

    yield bounds, inside, edges()


def _arch(shape, box):
    axis = shape.get('axis', 'z')  # Direction through the opening.
    if axis not in ('x', 'z'):
        raise ValueError('arch axis must be x or z')
    across, depth = (0, 2) if axis == 'z' else (2, 0)
    width = box[across + 3] - box[across] + 1
    span = _integer(shape.get('span', width), 'span')
    middle = (box[across + 3] + box[across]) / 2
    bottom = _integer(shape.get('base_y', box[1]), 'base_y')
    crown = _integer(shape.get('crown_y', box[4]), 'crown_y')
    spring = _integer(shape.get('spring_y', (bottom + crown) // 2), 'spring_y')
    if not (1 <= span <= width and box[1] <= bottom <= spring <= crown <= box[4]):
        raise ValueError('Invalid arch span or elevations')
    # Choose exactly span block columns, including when bbox and span differ in parity.
    start = math.ceil(middle - (span - 1) / 2)
    center = start + (span - 1) / 2
    radius = span / 2

    def inside(x, y, z):
        u = x if across == 0 else z
        offset = (u - center) / radius
        top = spring + np.rint((crown - spring) * np.sqrt(np.maximum(0, 1 - offset**2)))
        return (u >= start) & (u < start + span) & (y >= bottom) & (y <= top)

    def profile(d):
        curve = [(start, bottom)]
        for i in range(9):
            angle = math.pi * (1 - i / 8)
            curve.append((center + 0.5 + radius * math.cos(angle),
                          spring + 1 + (crown - spring) * math.sin(angle)))
        curve.append((start + span, bottom))
        return [(u, y, d) if across == 0 else (d, y, u) for u, y in curve]

    front, back = (profile(d) for d in (box[depth], box[depth + 3] + 1))
    edges = [*pairwise([*front, front[0]]), *pairwise([*back, back[0]])]
    edges.extend((front[i], back[i]) for i in (0, 1, 5, -2, -1))
    yield box, inside, edges


def _pieces(record):
    box = box_bounds(record['bbox'])
    meta = record.get('meta')
    shape = record.get('shape', meta.get('blockout_shape') if isinstance(meta, dict) else None)
    if shape is None:
        x, y, z, x1, y1, z1 = box
        corners = [(x, z), (x1 + 1, z), (x1 + 1, z1 + 1), (x, z1 + 1)]
        base, lid = ([(a, h, b) for a, b in corners] for h in (y, y1 + 1))
        yield box, None, _prism_edges(base, lid), False
        return
    if not isinstance(shape, dict):
        raise ValueError('blockout shape must be an object')
    kind = shape.get('type', shape.get('kind'))
    carve = kind in ('arch_void', 'negative_space')
    if kind in ('wall_band', 'polyline_wall'):
        pieces = _wall(shape, box)
    elif kind in ('cylinder', 'dome'):
        pieces = _round_mass(shape, box, kind)
    elif carve:
        pieces = _arch(shape, box)
    else:
        raise ValueError(f'Unknown blockout shape {kind!r}')
    for limits, mask, edges in pieces:
        yield limits, mask, edges, carve


def extract_blockout_wireframe(records):
    """Return unique undirected world-space XYZ edges, independent of voxel resolution."""
    edges = set()
    for record in records:
        for _, _, outline, _ in _pieces(record):
            for a, b in outline:
                ends = tuple(sorted(tuple(round(float(n), 8) for n in point) for point in (a, b)))
                if ends[0] != ends[1]:
                    edges.add(ends)
    return sorted(edges)


def build(records, bounds, layer='05_blockout'):
    """Paint records in order. An arch explicitly carves earlier solids or lower layers."""
    nodes = []
    for record in records:
        entry = dict(record, layer=layer, land_use=record.get('land_use', record['kind']))
        if 'shape' in entry:
            entry['meta'] = dict(entry.get('meta', {}), blockout_shape=entry.pop('shape'))
        nodes.append(SceneNode(**entry).record(bounds))

    owners = resolve_column_owners(nodes)
    patch = VoxelPatch()
    for node in nodes:
        material = MATERIALS.get(node['land_use'], MATERIALS.get(node['kind'], 'white_concrete'))
        for box, mask, _, carve in _pieces(node):
            if owners:
                def writable(x, y, z, inside=mask):
                    columns = np.array([[not owners.is_read_only(node['id'], int(a), int(b))
                                         for b in z.flat] for a in x.flat])[:, None, :]
                    return columns if inside is None else columns & inside(x, y, z)
                mask = writable
            patch.paint(box, 'air' if carve else material, where=mask)
    return patch, nodes
