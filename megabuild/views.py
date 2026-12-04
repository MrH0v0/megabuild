"""Clipped material, semantic and revision-difference projections."""

from itertools import product
import zlib

import numpy as np
from PIL import Image, ImageDraw

from .audit import _Source, _non_air_palette
from .geometry import box_bounds
from .renderer import _camera, _overlap_cells, native


def occupied_bounds(world, box, *, fallback_to_box=True):
    lo = hi = None
    for origin, ids, palette in _Source(world).sections(box):
        slices = _overlap_cells(origin, box)
        occupied = _non_air_palette(tuple(palette))[ids[slices]]
        if occupied.any():
            axes = [np.flatnonzero(occupied.any(axis=other)) for other in ((1, 2), (0, 2), (0, 1))]
            start = np.array(origin) + [s.start for s in slices]
            lower, upper = start + [a[0] for a in axes], start + [a[-1] for a in axes]
            lo = lower if lo is None else np.minimum(lo, lower)
            hi = upper if hi is None else np.maximum(hi, upper)
    if lo is None:
        return box if fallback_to_box else None
    return np.concatenate((lo, hi)).tolist()


def occupied_envelope(world, box):
    """Return tight outer block-corner points grouped by 4-block Y bands."""
    layers = {}
    for origin, ids, palette in _Source(world).sections(box):
        slices = _overlap_cells(origin, box)
        occupied = _non_air_palette(tuple(palette))[ids[slices]]
        if not occupied.any():
            continue
        start = np.array(origin) + [s.start for s in slices]
        y_len = occupied.shape[1]
        for y0 in range(0, y_len, 4):
            sub = occupied[:, y0:min(y_len, y0 + 4), :]
            if not sub.any():
                continue
            axes = [np.flatnonzero(sub.any(axis=other)) for other in ((1, 2), (0, 2), (0, 1))]
            base = start + np.array([0, y0, 0])
            lower, upper = base + [a[0] for a in axes], base + [a[-1] for a in axes]
            band = int(lower[1]) >> 2
            if band in layers:
                lo, hi = layers[band]
                layers[band] = (np.minimum(lo, lower), np.maximum(hi, upper))
            else:
                layers[band] = (lower, upper)
    if not layers:
        return None
    merged = []
    for _, (lo, hi) in sorted(layers.items()):
        if merged and merged[-1][0][0] == lo[0] and merged[-1][0][2] == lo[2] and merged[-1][1][0] == hi[0] and merged[-1][1][2] == hi[2]:
            merged[-1] = (merged[-1][0], np.maximum(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    points = [
        [int(hi[0] + 1 if i & 1 else lo[0]), int(hi[1] + 1 if i & 2 else lo[1]), int(hi[2] + 1 if i & 4 else lo[2])]
        for lo, hi in merged
        for i in range(8)
    ]
    return np.unique(np.asarray(points, dtype=int), axis=0)


def target_bounds(target, nodes):
    if isinstance(target, str):
        for node in nodes:
            if node['id'] == target:
                return box_bounds(node['bbox'])
        raise ValueError(f'Unknown view target {target!r}')
    return box_bounds(target)


def check_framing(camera, viewport, target_bounds, target_label=None, *, points=None):
    """Project the outer faces of an inclusive block box into a half-open viewport."""
    if target_bounds is None:
        return None
    width, height = viewport
    if any(type(n) != int or n < 1 for n in viewport):
        raise ValueError('Expected positive integer viewport width and height')
    bounds = box_bounds(target_bounds)
    eye, forward, right, up, spread, _ = _camera(camera)
    focal = width / (2 * spread)
    outside = []
    clipped = set()
    corners = (
        [tuple(int(v) for v in pt) for pt in points]
        if points is not None and len(points)
        else list(product(*[(lo, hi + 1) for lo, hi in zip(bounds[:3], bounds[3:])]))
    )
    for corner in corners:
        offset = np.asarray(corner, dtype=float) - eye
        depth = offset @ forward
        if depth <= 0:
            sides, pixel = ['behind'], None
        else:
            # Pixel edges are integers; remove roundoff at exact viewport boundaries.
            x = round(float(width / 2 + focal * (offset @ right) / depth), 12)
            y = round(float(height / 2 - focal * (offset @ up) / depth), 12)
            pixel = [x, y]
            sides = [s for s, hit in (('top', y < 0), ('bottom', y >= height),
                                      ('left', x < 0), ('right', x >= width)) if hit]
        if sides:
            clipped.update(sides)
            outside.append(dict(world_xyz=list(corner), pixel=pixel, sides=sides))
    if not outside:
        return None
    warning = dict(kind='framing_warning', target_bounds=list(bounds), out_of_frame_corners=outside,
                   clipped_sides=[s for s in ('top', 'bottom', 'left', 'right', 'behind') if s in clipped],
                   hint='建议使用 frame_target 或后撤机位避免主体被裁切')
    if target_label is not None:
        warning['target_label'] = target_label
    return warning


def auto_frame(bounds, width, height, azimuth=135, elevation=24, margin=0.12, fov=50, *, points=None):
    if not 0 <= margin < 0.5:
        raise ValueError('Camera margin must lie in [0,.5)')
    az, el = np.radians((azimuth, elevation))
    outward = np.array((np.cos(el) * np.cos(az), np.sin(el), np.cos(el) * np.sin(az)))
    if points is not None and len(points):
        pts = np.asarray(points, dtype=float)
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        center = (lo + hi) * 0.5
        cam = dict(eye=(center + outward).tolist(), target=center.tolist(), fov=fov)
        _, forward, right, up, spread, _ = _camera(cam)
        rel = pts - center
        r_proj, u_proj = rel @ right, rel @ up
        center = center + right * (0.5 * (r_proj.min() + r_proj.max())) + up * (0.5 * (u_proj.min() + u_proj.max()))
        cam['target'] = center.tolist()
        corners = pts - center
    else:
        lo, hi = np.array(bounds[:3]), np.array(bounds[3:]) + 1
        center = (lo + hi) * 0.5
        cam = dict(eye=(center + outward).tolist(), target=center.tolist(), fov=fov)
        _, forward, right, up, spread, _ = _camera(cam)
        corners = np.array([np.where(i, hi, lo) for i in np.ndindex(2, 2, 2)]) - center
    required = np.maximum(abs(corners @ right), abs(corners @ up) * width / height) / (
        spread * (1 - 2 * margin)
    )
    cam['eye'] = (center + outward * (max(required - corners @ forward) + 3)).tolist()
    return cam


def _camera_mode(camera, override=None):
    mode = camera.get('camera_mode', 'free_camera') if override is None else override
    if mode not in ('player_eye', 'free_camera'):
        raise ValueError(f'Unknown camera mode {mode!r}')
    return mode


def _check_envelope(probe, eye, mode):
    if mode == 'player_eye':
        # Standing player: width .6, height 1.8, eyes 1.62 above the feet.
        # Snap roundoff at integral walking surfaces before testing the open body volume.
        low = np.floor(np.round(eye - (.3, 1.62, .3), 10)).astype(int)
        high = np.ceil(np.round(eye + (.3, .18, .3), 10)).astype(int) - 1
    else:
        cell = np.floor(eye).astype(int)
        low, high = cell - 2, cell + 2
    for offset in np.ndindex(tuple(high - low + 1)):
        p = low + offset
        if probe.state(*p) != 'minecraft:air':
            return f'Camera envelope blocked at {p.tolist()}'


def _check_sight(probe, basis, width, height, mode):
    eye, forward, right, up, spread, _ = basis
    samples = ((0, 0),) if mode == 'player_eye' else ((0, 0), (-1, -1), (1, -1), (-1, 1), (1, 1))
    for u, v in samples:
        ray = forward + spread * (u * right + v * up * height / width)
        ray /= np.linalg.norm(ray)
        # Exact DDA tests the full first four metres, including all three checkpoints.
        hit = probe.raycast(eye, eye + 4 * ray)
        if hit['hit']:
            return f'Camera sight line blocked at {hit["hit_xyz"]}'


def validate_camera(probe, camera, width, height, camera_mode=None):
    mode = _camera_mode(camera, camera_mode)
    basis = _camera(camera)
    error = _check_envelope(probe, basis[0], mode) or _check_sight(probe, basis, width, height, mode)
    if error:
        raise ValueError(error)


def lock_camera(camera, viewport, world_revision, camera_mode=None):
    eye, *_, limit = _camera(camera)
    if len(viewport) != 2 or any(type(n) != int or n < 1 for n in viewport):
        raise ValueError('Expected positive integer viewport width and height')
    if not isinstance(world_revision, str) or not world_revision.strip():
        raise ValueError('A locked camera requires a world_revision')
    if camera.get('world_revision', world_revision) != world_revision:
        raise ValueError('Camera world_revision differs from the published world')
    locked = dict(eye=eye.tolist(), target=list(map(float, camera['target'])), fov=float(camera.get('fov', 50)),
                  viewport=list(viewport), camera_mode=_camera_mode(camera, camera_mode), world_revision=world_revision)
    if np.isfinite(limit):
        locked['max_distance'] = limit
    return locked


def _candidate_views(probe, box, width, height, mode, fov):
    for azimuth in range(0, 360, 45):
        camera = auto_frame(box, width, height, azimuth, 0 if mode == 'player_eye' else 24, fov=fov)
        if mode == 'player_eye':
            # Look for a walkable approach at the base of the subject.
            x, _, z = camera['eye']
            ground = probe.raycast([x, box[1] + 1, z], [x, min(box[1], probe.bounds[1]) - 1, z])
            surface = ground['hit_xyz'][1] + 1 if ground['hit'] else box[1]
            camera['eye'][1] = surface + 1.62
        yield camera


def rank_camera_candidates(probe, target, candidates=None, *, viewport=(96, 54), camera_mode='free_camera',
                           world_revision=None, fov=50):
    """Rank supplied or generated viewpoints by safety, clear sight and visible target pixels."""
    from .visibility import ViewGeometry

    geometry = ViewGeometry(probe, world_revision)
    box = geometry.target_bounds(target)
    width, height = viewport
    if candidates is None:
        candidates = _candidate_views(probe, box, width, height, _camera_mode({}, camera_mode), fov)
    results = []
    for candidate in candidates:
        camera = lock_camera(candidate, viewport, geometry.world_revision, candidate.get('camera_mode', camera_mode))
        basis = _camera(camera)
        mode = camera['camera_mode']
        collision = _check_envelope(probe, basis[0], mode)
        obstruction = _check_sight(probe, basis, width, height, mode)
        measure = geometry.measure(camera, box)
        results.append(dict(camera=camera, valid=not (collision or obstruction), near_clear=obstruction is None,
                            errors=[error for error in (collision, obstruction) if error],
                            visible_pixels=measure['visible_pixels']))
    return sorted(results, key=lambda row: (row['valid'], row['near_clear'], row['visible_pixels']), reverse=True)


USES = dict(
    roof=(179, 213, 246),
    building=(179, 213, 246),
    road=(244, 197, 86),
    promenade=(244, 197, 86),
    plaza=(244, 197, 86),
    stair=(250, 144, 40),
    garden=(55, 182, 111),
    park=(55, 182, 111),
    water=(53, 158, 249),
    water_court=(53, 158, 249),
)


def semantic(state):
    name = state.partition('[')[0].rsplit(':', 1)[-1]
    if 'water' in name:
        return USES['water']
    if any(k in name for k in ('leaves', 'grass', 'moss', 'lime_concrete')):
        return USES['garden']
    if 'stairs' in name:
        return USES['stair']
    if 'yellow_concrete' in name or 'path' in name:
        return USES['road']
    if any(k in name for k in ('quartz', 'calcite', 'white_concrete', 'slab')):
        return USES['roof']
    return (129, 137, 148)


def _revision_changes(db, bounds, revision):
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE name='publications'").fetchone():
        if revision is not None:
            raise ValueError('Unknown diff revision')
        return
    if revision is None:
        since = db.execute('SELECT coalesce(max(id),0)-1 FROM publications').fetchone()[0]
    else:
        row = db.execute('SELECT max(id) FROM publications WHERE revision=?', (revision,)).fetchone()
        if row[0] is None:
            raise ValueError(f'Unknown diff revision {revision}')
        since = row[0]
    query = (
        'SELECT cx,sy,cz,changes FROM deltas WHERE publication>? AND cx BETWEEN ? AND ? '
        'AND sy BETWEEN ? AND ? AND cz BETWEEN ? AND ? ORDER BY cx,sy,cz,publication'
    )
    from itertools import groupby

    args = [since, *[bounds[i] >> 4 for i in (0, 3, 1, 4, 2, 5)]]
    for key, rows in groupby(db.execute(query, args), key=lambda row: row[:3]):
        before = np.full(4096, -1, int)
        after = np.zeros(4096, int)
        for *_, raw in rows:
            idx, old, new = np.frombuffer(zlib.decompress(raw), '<u2').reshape(-1, 3).T
            first = before[idx] < 0
            before[idx[first]] = old[first]
            after[idx] = new
        idx = np.flatnonzero((before >= 0) & (before != after))
        xyz = np.array(np.unravel_index(idx, (16, 16, 16))).T + np.array(key) * 16
        yield xyz, np.where(before[idx] == 0, 1, np.where(after[idx] == 0, 2, 3))


def diagnostic(world, db, nodes, bounds, view, mode, size, slice_at, thickness, revision, findings):
    if mode not in ('material', 'semantic', 'diff'):
        raise ValueError('Unknown diagnostic mode')
    axes = {'section_x': 0, 'section_y': 1, 'section_z': 2, 'top': 1, 'plan': 1}
    if view not in axes:
        raise ValueError('Diagnostic views require a section or plan')
    axis = axes[view]
    box = list(bounds)
    if view.startswith('section_'):
        if (
            type(slice_at) != int
            or not box[axis] <= slice_at <= box[axis + 3]
            or type(thickness) != int
            or thickness < 1
        ):
            raise ValueError('Invalid section plane or thickness')
        box[axis] = slice_at
        box[axis + 3] = min(box[axis + 3], slice_at + thickness - 1)
    u, v = [(2, 1), (0, 2), (0, 1)][axis]
    width, height = size
    scale = min(width / (box[u + 3] - box[u] + 1), height / (box[v + 3] - box[v] + 1))
    du = (width - scale * (box[u + 3] - box[u] + 1)) * 0.5
    dv = (height - scale * (box[v + 3] - box[v] + 1)) * 0.5

    def pixels(points):
        return ((points[:, u] - box[u] + 0.5) * scale + du).astype(int).clip(0, width - 1), (
            ((points[:, v] - box[v] if axis == 1 else box[v + 3] - points[:, v]) + 0.5) * scale + dv
        ).astype(int).clip(0, height - 1)

    # Render to the smaller of world cells and requested pixels to keep zoomed
    # single voxels contiguous and oversized worlds bounded by the output.
    nw, nh = box[u + 3] - box[u] + 1, box[v + 3] - box[v] + 1
    sw, sh = min(nw, width), min(nh, height)
    rgb = np.full((sh, sw, 3), (32, 39, 48), np.uint8)
    depth = np.full((sh, sw), -np.inf)

    def project(xyz, colors, overlay=False):
        inside = ((xyz >= box[:3]) & (xyz <= box[3:])).all(1)
        points, colors = xyz[inside], colors[inside]
        if not len(points):
            return
        order = np.argsort(points[:, axis], kind='stable')
        points, colors = points[order], colors[order]
        xx = (points[:, u] - box[u]) * sw // nw
        yy = (points[:, v] - box[v]) * sh // nh
        if axis != 1:
            yy = sh - 1 - yy
        keep = np.ones(len(xx), bool) if overlay else points[:, axis] >= depth[yy, xx]
        xx, yy = xx[keep], yy[keep]
        depth[yy, xx] = points[keep, axis]
        rgb[yy, xx] = colors[keep]

    for origin, ids, palette in _Source(world).sections(box):
        valid = np.array(
            [s not in ('minecraft:air', 'minecraft:cave_air', 'minecraft:void_air') for s in palette]
        )
        coords = np.argwhere(valid[ids])
        if not len(coords):
            continue
        points = coords + origin
        table = np.array(
            [
                semantic(s) if mode == 'semantic' else native.flat_color(s.split(':')[-1].split('[')[0])
                for s in palette
            ],
            dtype=np.uint8,
        )
        colors = table[ids[tuple(coords.T)]]
        if mode == 'semantic':
            for node in nodes:
                b = node['bbox']
                use = USES.get(node.get('land_use')) or USES.get(node['kind'])
                if use:
                    colors[((points >= b[:3]) & (points <= b[3:])).all(1)] = use
        if mode == 'diff':
            colors[:] = colors.mean(1)[:, None] * 0.58
        project(points, colors)
    if mode == 'diff':
        heat = np.array([(0, 0, 0), (30, 225, 92), (243, 58, 64), (250, 200, 48)], np.uint8)
        for points, labels in _revision_changes(db, box, revision):
            project(points, heat[labels], True)
    image = Image.new('RGB', size, (32, 39, 48))
    image.paste(
        Image.fromarray(rgb).resize(
            (max(1, round(nw * scale)), max(1, round(nh * scale))), Image.Resampling.NEAREST
        ),
        (round(du), round(dv)),
    )
    if mode == 'semantic':
        draw = ImageDraw.Draw(image)
        for f in findings:
            b = f['bbox']
            if any(b[i] > box[i + 3] or b[i + 3] < box[i] for i in range(3)):
                continue
            color = (
                (250, 48, 65)
                if 'floating' in f['kind']
                else (245, 38, 221)
                if 'unauthorized' in f['kind']
                else (255, 125, 28)
                if f['kind'] in ('unregistered_barrier', 'bridge_unlanded', 'stair_join_mismatch', 'disconnected_ports')
                else None
            )
            if color:
                x, y = pixels(np.array([b[:3], b[3:]]))
                draw.rectangle((min(x), min(y), max(x), max(y)), outline=color, width=2)
    return image
