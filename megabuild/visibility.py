"""Texture-free measurements and replayable inspection of a published perspective view."""

from collections import Counter
from hashlib import sha256

import numpy as np

from . import renderer
from .evidence import VisibilityReport, attribute_instance
from .scene import DIRECTIONS, nodes
from .verify import component_parent
from .views import check_framing, lock_camera, occupied_envelope, target_bounds


MAX_INSTANCE_MAP_PIXELS = 65536


def _check_instance_map_budget(viewport):
    width, height = viewport
    pixels = width * height
    if pixels > MAX_INSTANCE_MAP_PIXELS:
        raise ValueError(f'Instance map requests {pixels} pixels, exceeding the budget of {MAX_INSTANCE_MAP_PIXELS}. '
                         'Scale down both viewport dimensions proportionally or disable include_instance_map.')


def _largest_component(mask):
    """Four-connected pixel area. Join overlapping horizontal runs in consecutive rows."""
    parents, areas = [], []

    def root(i):
        while i != parents[i]:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    previous = []
    for row in mask:
        edges = np.flatnonzero(np.diff(row, prepend=False, append=False))
        current = []
        cursor = 0
        for left, right in edges.reshape(-1, 2):
            label = len(parents)
            parents.append(label)
            areas.append(int(right - left))
            while cursor < len(previous) and previous[cursor][1] <= left:
                cursor += 1
            i = cursor
            while i < len(previous) and previous[i][0] < right:
                other = root(previous[i][2])
                if other != label:
                    areas[label] += areas[other]
                    parents[other] = label
                i += 1
            current.append((left, right, label))
        previous = current
    return max(areas, default=0)


def _sample_pixel(mask):
    """Pick an actual silhouette pixel nearest its image-box center, including disjoint shapes."""
    y, x = np.nonzero(mask)
    if not len(x):
        return None
    distance = (2 * x - x.min() - x.max()) ** 2 + (2 * y - y.min() - y.max()) ** 2
    i = distance.argmin()
    return [int(x[i]), int(y[i])]


def _bands(camera):
    width, height = camera['viewport']
    rows = max(1, 16384 // width)
    for first in range(0, height, rows):
        last = min(first + rows, height)
        eye, rays = renderer.perspective_rays(camera, width, height, first=first, last=last)
        yield first, last, eye, rays


class ViewGeometry:
    """Reuse one sparse geometry index across cameras while the caller holds the worksite read lock."""

    def __init__(self, probe, world_revision=None):
        row = probe.db.execute("SELECT value FROM metadata WHERE key='revision'").fetchone() if probe.db else None
        if row is None:
            raise ValueError('No published world_revision for this view')
        if world_revision is not None and row[0] != world_revision:
            raise ValueError('Requested world_revision differs from the published world')
        self.world_revision = row[0]
        self.probe = probe
        self.nodes = nodes(probe.db)
        self.scene = renderer.Scene(probe.reader, probe.bounds)
        self.optics = renderer.OpticalGeometry(self.scene.palette)

    def target_bounds(self, target):
        return target_bounds(target, self.nodes)

    def provenance(self, xyz):
        writes = self.probe.layer_of(xyz)['writes']
        layers = [entry['layer'] for entry in writes]
        instance = attribute_instance(xyz, self.nodes, layers).to_dict()
        return dict(writes=writes, writing_layers=layers, instance=instance)

    def measure(self, camera, bounds, component_ratios=None):
        """Visible / unobstructed target silhouette in this viewport; empty bbox cells contribute nothing."""
        width, height = camera['viewport']
        lo, hi = np.array(bounds[:3]), np.array(bounds[3:]) + 1
        maximum = camera.get('max_distance', np.inf)
        silhouette = np.zeros((height, width), bool)
        visible = np.zeros_like(silhouette)
        blockers, passes = Counter(), Counter()
        for first, last, eye, rays in _bands(camera):
            # Trace the contents of the target box in isolation to obtain the denominator.
            ids, depths, _ = renderer._trace(self.scene, self.optics, eye, rays, maximum, bounds=bounds)
            selected = np.flatnonzero(ids)
            silhouette[first:last].reshape(-1)[selected] = True
            reached = np.zeros(len(selected), bool)
            pass_pixels = {}
            limits = np.minimum(maximum, depths[selected] + 4 * renderer._EPS)
            for indices, ids, cells, _ in renderer._optical_packets(self.scene, self.optics, eye, rays[selected], limits):
                in_front = ~reached[indices]
                indices, ids, cells = indices[in_front], ids[in_front], cells[in_front]
                inside = ((cells >= lo) & (cells < hi)).all(axis=1)
                reached[indices[inside]] = True
                solid = ~self.optics.translucent[ids]
                blocked = ~inside & solid
                if blocked.any():
                    observations, counts = np.unique(np.column_stack((cells[blocked], ids[blocked])),
                                                     axis=0, return_counts=True)
                    blockers.update({tuple(point): int(n) for point, n in zip(observations, counts)})
                through = ~inside & ~solid
                for state in np.unique(ids[through]):
                    if state not in pass_pixels:
                        pass_pixels[state] = np.zeros(len(selected), bool)
                    pass_pixels[state][indices[through & (ids == state)]] = True
            visible[first:last].reshape(-1)[selected] = reached
            passes.update({self.scene.palette[s]: int(mask.sum()) for s, mask in pass_pixels.items()})

        projected, seen = int(silhouette.sum()), int(visible.sum())
        frame = normalized = occluder = None
        if seen:
            y, x = np.nonzero(visible)
            frame = [int(x.min()), int(y.min()), int(x.max()), int(y.max())]
            # Pixel bounds are inclusive; normalized edges enclose each whole pixel.
            normalized = [frame[0] / width, frame[1] / height, (frame[2] + 1) / width, (frame[3] + 1) / height]
        if blockers:
            # First opaque hit on each blocked ray. Report the most frequent voxel with stable ties.
            point = min(blockers, key=lambda key: (-blockers[key], key))
            xyz = [int(v) for v in point[:3]]
            occluder = dict(world_xyz=xyz, state=self.scene.palette[point[3]], pixels=blockers[point],
                            **self.provenance(xyz))
        sx, sy, sz = map(int, hi - lo)
        report = VisibilityReport(
            absolute_scale=dict(width=sx, depth=sz, height=sy), component_ratios=component_ratios or {},
            target_visible_ratio=seen / projected if projected else 0.,
            largest_contiguous_pixels=_largest_component(visible),
            frame_bbox=frame, first_solid_occluder=occluder,
            translucent_passes=[dict(state=s, pixels=n) for s, n in sorted(passes.items())],
        )
        return dict(visibility=report.to_dict(), viewport=[width, height], frame_bbox_normalized=normalized,
                    projected_pixels=projected, visible_pixels=seen,
                    sample_pixel=_sample_pixel(visible if seen else silhouette))

    def instance_map(self, camera):
        """Indexed colors for the first surface of each pixel, including sky and ambiguous ownership."""
        _check_instance_map_budget(camera['viewport'])
        width, height = camera['viewport']
        image = np.zeros((height, width), np.int32)
        palette = [dict(color=[0, 0, 0], attribution='sky', candidates=[])]
        labels = {}
        for first, last, eye, rays in _bands(camera):
            cells = np.empty((len(rays), 3), np.int32)
            ids, _, _ = renderer._trace(self.scene, self.optics, eye, rays, camera.get('max_distance', np.inf),
                                        hit_cells=cells)
            points, inverse = np.unique(cells[ids != 0], axis=0, return_inverse=True)
            indices = []
            for point in points:
                owner = attribute_instance(point.tolist(), self.nodes)
                key = owner.candidates
                if key not in labels:
                    labels[key] = len(palette)
                    color = sha256('\0'.join(key).encode()).digest()[:3] if key else (128, 128, 128)
                    palette.append(dict(color=list(color), attribution=owner.attribution, candidates=list(key)))
                indices.append(labels[key])
            image[first:last].reshape(-1)[ids != 0] = np.asarray(indices, dtype=int)[inverse]
        return dict(viewport=[width, height], palette=palette, indices=image.tolist())

    def sections(self, xyz, camera, road_direction, candidates):
        """Two local vertical slices. Prefer registered road ports, then its box's long axis."""
        direction = road_direction
        source = 'road_direction'
        if direction is None:
            routes = ('road', 'bridge', 'promenade', 'stair', 'stairs', 'path')
            for node in self.nodes:
                if node['id'] not in candidates or node['kind'] not in routes:
                    continue
                source = node['id']
                for port in node.get('ports', {}).values():
                    if port.get('facing') in DIRECTIONS:
                        direction = DIRECTIONS[port['facing']]
                        break
                if direction is None:
                    b = node['bbox']
                    direction = (1, 0) if b[3] - b[0] > b[5] - b[2] else (0, 1)
                break
        if direction is None:
            source = 'camera_heading'
            heading = np.subtract(camera['target'], camera['eye'])[[0, 2]]
            direction = heading if np.any(heading) else (0, 1)
        axis = np.asarray(direction, dtype=float)
        if axis.shape != (2,) or not np.isfinite(axis).all() or not axis.any():
            raise ValueError('Expected a nonzero horizontal road_direction [dx, dz]')
        axis = axis / np.abs(axis).max()
        x, y, z = xyz
        low, high = max(self.probe.bounds[1], y - 2), min(self.probe.bounds[4], y + 2)

        def section(vector):
            columns = []
            for offset in range(-2, 3):
                dx, dz = map(int, np.rint(offset * vector))
                runs = []
                for level in range(low, high + 1):
                    state = self.probe.state(x + dx, level, z + dz)
                    if runs and runs[-1][2] == state:
                        runs[-1][1] = level
                    else:
                        runs.append([level, level, state])
                columns.append(dict(x=x + dx, z=z + dz, runs=runs))
            return dict(direction=vector.tolist(), columns=columns)

        perpendicular = np.array([-axis[1], axis[0]])
        return dict(origin=xyz, direction_source=source, along=section(axis), across=section(perpendicular))

    def pixel(self, camera, pixel, road_direction):
        eye, rays = renderer.perspective_rays(camera, *camera['viewport'], pixels=[pixel])
        ray, = renderer.trace_rays(self.scene, self.optics, eye, rays, camera.get('max_distance', np.inf))
        # first_hit is the same observation as the first translucent hit or the solid hit.
        hits = list(ray['translucent_hits'])
        if ray['solid_hit'] is not None:
            hits.append(ray['solid_hit'])
        for hit in hits:
            xyz = hit['world_xyz']
            hit.update(self.provenance(xyz))
            hit['sections'] = self.sections(xyz, camera, road_direction, hit['instance']['candidates'])
        return dict(pixel=list(map(int, pixel)), **ray)


def inspect_pixel(probe, camera, pixel, *, road_direction=None, include_instance_map=False):
    """Inspect the first surface, each translucent voxel, and the first opaque surface on one ray."""
    geometry = ViewGeometry(probe, camera['world_revision'])
    camera = lock_camera(camera, camera['viewport'], geometry.world_revision)
    if include_instance_map:
        _check_instance_map_budget(camera['viewport'])
    result = geometry.pixel(camera, pixel, road_direction)
    options = dict(camera=camera, pixel=result['pixel'], road_direction=road_direction,
                   include_instance_map=include_instance_map)
    if include_instance_map:
        result['instance_map'] = geometry.instance_map(camera)
    return dict(**result, world_revision=geometry.world_revision, replay=dict(op='inspect_pixel', options=options))


def inspect_view_target(probe, camera, target, *, road_direction=None, include_instance_map=False,
                        component_ratios=None):
    """Measure a box or node and inspect a representative visible pixel, or its blocker if fully hidden."""
    geometry = ViewGeometry(probe, camera['world_revision'])
    camera = lock_camera(camera, camera['viewport'], geometry.world_revision)
    if include_instance_map:
        _check_instance_map_budget(camera['viewport'])
    bounds = geometry.target_bounds(target)
    ratios = dict(component_ratios or {})
    if isinstance(target, str):
        for node in geometry.nodes:
            if component_parent(node) == target:
                b = node['bbox']
                ratio = (b[4] - b[1] + 1) / (bounds[4] - bounds[1] + 1)
                ratios.setdefault(node['id'] + '.height_to_target_height', ratio)
    result = geometry.measure(camera, bounds, ratios)
    envelope = occupied_envelope(probe.reader, bounds) if geometry.scene.populated else None
    result['framing_warning'] = check_framing(camera, camera['viewport'], bounds if geometry.scene.populated else None,
                                              target if isinstance(target, str) else None, points=envelope)
    pixel = result['sample_pixel']
    sample = geometry.pixel(camera, pixel, road_direction) if pixel is not None else None
    if sample:
        chain = [*sample['translucent_hits'], sample['solid_hit']]
        sample['target_hit'] = next((
            hit for hit in chain if hit and all(lo <= v <= hi for lo, v, hi in
                                                zip(bounds[:3], hit['world_xyz'], bounds[3:]))
        ), None)
    if include_instance_map:
        result['instance_map'] = geometry.instance_map(camera)
    options = dict(camera=camera, target=target if isinstance(target, str) else list(bounds),
                   road_direction=road_direction, include_instance_map=include_instance_map,
                   component_ratios=component_ratios)
    return dict(**result, target_bounds=list(bounds), sample=sample, world_revision=geometry.world_revision,
                replay=dict(op='inspect_view_target', options=options))
