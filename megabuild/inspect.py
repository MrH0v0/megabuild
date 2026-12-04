"""Read published voxel geometry and ordered sparse layer writes."""

import math
import zlib

import numpy as np

from .anvil import AIR, MAX_Y, MIN_Y, GeometryReader, UNSET
from .geometry import box_bounds


DEFAULT_MAX_SURFACE_SAMPLES = 16_384


def layer_sections(db, cx, cz, sy=None):
    if db is None:
        return
    query = (
        'SELECT l.name,l.version,p.sy,p.blocks FROM layers l JOIN patches p ON l.version=p.version '
        'WHERE p.cx=? AND p.cz=?'
    )
    args = [cx, cz]
    if sy is not None:
        query += ' AND p.sy=?'
        args.append(sy)
    for layer, version, section, data in db.execute(query + ' ORDER BY l.name,p.sy', args):
        yield layer, version, section, np.frombuffer(zlib.decompress(data), '<u2').reshape(16, 16, 16)


class Probe:
    def __init__(self, world, db, bounds):
        self.reader = GeometryReader(str(world))
        self.db, self.bounds = db, bounds

    def state(self, x, y, z):
        return self.reader.block(int(x), int(y), int(z)) or AIR

    def query(self, op, options):
        methods = {
            'roadway_airspace': self.roadway_airspace,
            'endpoint_reachability': self.endpoint_reachability,
            'validate_camera': self.validate_camera,
            'column': self.column,
            'probe_column': self.column,
            'box': self.box,
            'probe_box': self.box,
            'layer_of': self.layer_of,
            'raycast': self.raycast,
            'surface_map': self.surface_map,
            'inspect_pixel': self.inspect_pixel,
            'inspect_view_target': self.inspect_view_target,
            'rank_camera_candidates': self.rank_camera_candidates,
        }
        if op not in methods:
            raise ValueError(f'Unknown probe operation {op!r}')
        return methods[op](**options)

    def roadway_airspace(self, road_surfaces=None, node=None, voxels=None):
        from .access import check_roadway_airspace
        from .scene import nodes

        records = nodes(self.db)
        if node is not None:
            records = [n for n in records if n['id'] != node['id']] + [node]
        source = self
        if voxels is not None:
            from .prefab import patch_from_voxels

            patch = patch_from_voxels(voxels)

            class Preview:
                def state(_, x, y, z):
                    return patch.state(x, y, z) or self.state(x, y, z)

            source = Preview()
        return check_roadway_airspace(source, records, road_surfaces=road_surfaces)

    def endpoint_reachability(self, bounds=None, road_surfaces=None):
        from .access import check_endpoint_access
        from .scene import nodes

        return check_endpoint_access(self, nodes(self.db), bounds or self.bounds, road_surfaces=road_surfaces)

    def validate_camera(self, camera, viewport=None, camera_mode=None, target=None):
        from .scene import nodes
        from .views import check_framing, occupied_envelope, target_bounds, validate_camera

        viewport = viewport or camera.get('viewport', (96, 54))
        validate_camera(self, camera, *viewport, camera_mode=camera_mode)
        if target is None:
            envelope = occupied_envelope(self.reader, self.bounds)
            bounds = (
                [*envelope.min(axis=0).tolist(), *(envelope.max(axis=0) - 1).tolist()]
                if envelope is not None
                else None
            )
        else:
            bounds = target_bounds(target, nodes(self.db))
            envelope = occupied_envelope(self.reader, bounds)
            if envelope is None and occupied_envelope(self.reader, self.bounds) is None:
                bounds = None
        warning = check_framing(camera, viewport, bounds,
                                target if isinstance(target, str) else None, points=envelope)
        return dict(valid=True, framing_warning=warning)

    def inspect_pixel(self, camera, pixel, **options):
        from .visibility import inspect_pixel

        return inspect_pixel(self, camera, pixel, **options)

    def inspect_view_target(self, camera, target, **options):
        from .visibility import inspect_view_target

        return inspect_view_target(self, camera, target, **options)

    def rank_camera_candidates(self, target, candidates=None, **options):
        from .views import rank_camera_candidates

        return rank_camera_candidates(self, target, candidates, **options)

    def column(self, x, z, y0=None, y1=None):
        y0 = self.bounds[1] if y0 is None else y0
        y1 = self.bounds[4] if y1 is None else y1
        if not MIN_Y <= y0 <= y1 <= MAX_Y:
            raise ValueError('Invalid column height range')
        runs = []
        top = None
        for y in range(y0, y1 + 1):
            state = self.state(x, y, z)
            if state != AIR:
                top = y
            if runs and runs[-1][2] == state:
                runs[-1][1] = y
            else:
                runs.append([y, y, state])
        layers = {
            name
            for name, _, sy, ids in layer_sections(self.db, x >> 4, z >> 4)
            if sy * 16 <= y1
            and sy * 16 + 15 >= y0
            and (ids[x & 15, max(0, y0 - sy * 16) : min(16, y1 - sy * 16 + 1), z & 15] != UNSET).any()
        }
        headroom = (
            None
            if top is None
            else next(
                (y - top - 1 for y in range(top + 1, MAX_Y + 1) if self.state(x, y, z) != AIR), MAX_Y - top
            )
        )
        return dict(
            top_y=top,
            top_state=self.state(x, top, z) if top is not None else AIR,
            headroom=headroom,
            runs=runs,
            layers=sorted(layers),
        )

    def box(self, bounds):
        box = box_bounds(bounds)
        if math.prod(hi - lo + 1 for lo, hi in zip(box[:3], box[3:])) > 262144:
            raise ValueError('Box exceeds 262144 blocks')
        ids, palette = self.reader.box(*box)
        solid = ids != 0
        tops = (box[4] - solid[:, ::-1, :].argmax(axis=1))[solid.any(axis=1)]
        return dict(
            counts={state: int(n) for state, n in zip(palette, np.bincount(ids.ravel())) if n},
            non_air=int(solid.sum()),
            per_y=dict(zip(range(box[1], box[4] + 1), solid.sum((0, 2)).tolist())),
            top_range=[int(tops.min()), int(tops.max())] if tops.size else [None, None],
        )

    def layer_of(self, xyz):
        x, y, z = xyz
        writes = []
        for name, version, _, ids in layer_sections(self.db, x >> 4, z >> 4, y >> 4):
            index = int(ids[x & 15, y & 15, z & 15])
            if index != UNSET:
                (state,) = self.db.execute('SELECT state FROM palette WHERE id=?', (index,)).fetchone()
                writes.append(dict(layer=name, version=version, state=state))
        return dict(writes=writes, state=self.state(x, y, z), layer=writes[-1]['layer'] if writes else None)

    def raycast(self, eye, target, max_distance=None, stop_at_target=True):
        origin, end = np.asarray(eye, float), np.asarray(target, float)
        if origin.shape != (3,) or end.shape != (3,) or not np.isfinite([origin, end]).all():
            raise ValueError('Expected finite XYZ endpoints')
        delta = end - origin
        length = np.linalg.norm(delta)
        if not length:
            raise ValueError('Ray endpoints coincide')
        direction = delta / length
        limit = length if stop_at_target else math.inf
        if max_distance is not None:
            if not math.isfinite(max_distance) or max_distance < 0:
                raise ValueError('Invalid ray length')
            limit = min(limit, max_distance)
        cell = np.floor(origin).astype(int)
        radius = -1
        for r in range(3):
            if any(
                self.state(*(cell + np.array(offset) - r)) != AIR
                for offset in np.ndindex(*(3 * (2 * r + 1,)))
            ):
                break
            radius = r
        state = self.state(*cell)
        if state != AIR:
            return dict(
                hit=True,
                hit_xyz=cell.tolist(),
                hit_state=state,
                distance=0.0,
                clear_to_target=False,
                eye_clearance_radius=radius,
            )
        # Intersect the declared site first, so even unbounded rays can terminate.
        lo, hi = np.array(self.bounds[:3]), np.array(self.bounds[3:]) + 1
        inv = np.divide(1.0, direction, out=np.zeros(3), where=direction != 0)
        a, b = (lo - origin) * inv, (hi - origin) * inv
        near = max(0.0, np.where(direction != 0, np.minimum(a, b), -np.inf).max())
        far = min(limit, np.where(direction != 0, np.maximum(a, b), np.inf).min())
        if np.any((direction == 0) & ((origin < lo) | (origin >= hi))):
            far = -1.0
        cell = np.floor(
            np.nextafter(origin + direction * near, origin + direction * near + direction)
        ).astype(int)
        step = np.sign(direction).astype(int)
        while near <= far and np.all(cell >= lo) and np.all(cell < hi):
            state = self.state(*cell)
            if state != AIR:
                return dict(
                    hit=True,
                    hit_xyz=cell.tolist(),
                    hit_state=state,
                    distance=float(near),
                    clear_to_target=bool(near >= length),
                    eye_clearance_radius=radius,
                )
            times = np.where(direction != 0, (cell + (step > 0) - origin) * inv, np.inf)
            near = times.min()
            cell += (times == near) * step
        return dict(
            hit=False,
            hit_xyz=None,
            hit_state=None,
            distance=None,
            clear_to_target=bool(limit >= length),
            eye_clearance_radius=radius,
        )

    def surface_map(self, bounds=None, stride=4, *, max_samples=DEFAULT_MAX_SURFACE_SAMPLES):
        x0, y0, z0, x1, y1, z1 = box_bounds(self.bounds if bounds is None else bounds)
        if type(stride) != int or stride < 1:
            raise ValueError('Stride must be a positive integer')
        if type(max_samples) is not int or max_samples < 1:
            raise ValueError('max_samples must be a positive integer')
        dx, dz = x1 - x0, z1 - z0
        cols, rows = dx // stride + 1, dz // stride + 1
        if rows * cols > max_samples:
            # Sample count decreases monotonically; the longest side fits at one sample.
            lo, hi = stride + 1, max(dx, dz) + 1
            while lo < hi:
                mid = (lo + hi) // 2
                if (dx // mid + 1) * (dz // mid + 1) <= max_samples:
                    hi = mid
                else:
                    lo = mid + 1
            # A tile spans whole strides, so neighboring tiles preserve the sampling grid.
            side = math.isqrt(max_samples) * stride
            return dict(
                status='sample_budget_exceeded', rows=rows, columns=cols,
                samples=rows * cols, max_samples=max_samples, recommended_stride=lo,
                tiling=dict(side_blocks=side, columns=dx // side + 1, rows=dz // side + 1,
                            first_bounds=[x0, y0, z0, min(x1, x0 + side - 1), y1, min(z1, z0 + side - 1)]),
            )
        heights, materials = [], []
        for z in range(z0, z1 + 1, stride):
            row, states = [], []
            for x in range(x0, x1 + 1, stride):
                chunk = self.reader.chunk(x >> 4, z >> 4)
                top, state = None, AIR
                for sy in sorted(chunk[1] if chunk else (), reverse=True):
                    start, end = max(0, y0 - 16 * sy), min(16, y1 - 16 * sy + 1)
                    if start >= end:
                        continue
                    indices, palette = chunk[1][sy]
                    column = indices[start:end, z & 15, x & 15]
                    hits = np.flatnonzero(np.asarray([s != AIR for s in palette])[column])
                    if hits.size:
                        top, state = sy * 16 + start + int(hits[-1]), palette[column[hits[-1]]]
                        break
                row.append(top)
                states.append(state)
            heights.append(row)
            materials.append(states)
        from collections import Counter
        from .audit import _Facades, _base

        names = ('air', 'building', 'terrain', 'vegetation', 'water', 'other')
        classes = [
            [names[_Facades._cover(_base(s))] if s != AIR else 'air' for s in row] for row in materials
        ]
        tops = [v for row in heights for v in row if v is not None]
        return dict(
            heights=heights,
            materials=materials,
            classes=classes,
            stride=stride,
            top_range=[min(tops), max(tops)] if tops else [None, None],
            class_counts=dict(Counter(v for row in classes for v in row)),
        )


def _query_site(world_id, operation, **options):
    # Resolve the worksite with the same naming rules and lock as stdio clients.
    from .mcp_server import MegaBuild

    return MegaBuild().probe(world_id, operation, **options)


def probe_column(world_id, x, z, y0=None, y1=None):
    return _query_site(world_id, 'column', x=x, z=z, y0=y0, y1=y1)


def probe_box(world_id, bounds):
    return _query_site(world_id, 'box', bounds=bounds)


def layer_of(world_id, xyz):
    return _query_site(world_id, 'layer_of', xyz=xyz)


def raycast(world_id, eye, target, max_distance=None, stop_at_target=True):
    return _query_site(
        world_id, 'raycast', eye=eye, target=target, max_distance=max_distance, stop_at_target=stop_at_target
    )


def surface_map(world_id, bounds=None, stride=4, *, max_samples=DEFAULT_MAX_SURFACE_SAMPLES):
    return _query_site(world_id, 'surface_map', bounds=bounds, stride=stride, max_samples=max_samples)


def inspect_pixel(world_id, camera, pixel, **options):
    return _query_site(world_id, 'inspect_pixel', camera=camera, pixel=pixel, **options)


def inspect_view_target(world_id, camera, target, **options):
    return _query_site(world_id, 'inspect_view_target', camera=camera, target=target, **options)
