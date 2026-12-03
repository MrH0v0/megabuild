"""Read-only road airspace and functional access checks for voxel sources."""

from collections import Counter

from .anvil import MAX_Y
from .evidence import CoverageSummary, SkyPolicy, _integer, node_airspace_spec, node_endpoint_spec
from .geometry import box_bounds
from .scene import resolve_instance_candidates
from .walk import _find_endpoint_path, _StartBudget, _WalkMaterials, solid_block


def _roads(nodes):
    return (n for n in nodes if n['kind'] in ('road', 'street', 'bridge', 'promenade')
            or n.get('land_use') in ('road', 'promenade')
            or 'airspace' in n or 'airspace' in n.get('meta', {}))


def _surface(source, road, road_surfaces, solid, bounds=None):
    def is_solid(x, y, z):
        return solid(source.state(x, y, z))

    return _surface_cells(road, road_surfaces, is_solid, bounds)


def _surface_cells(road, road_surfaces, is_solid, bounds=None, budget=None):
    """Explicit masks describe curved/graded decks. A road bbox describes a rectangular deck."""
    if road_surfaces is not None and road['id'] in road_surfaces:
        points = road_surfaces[road['id']]
        # Endpoint checks deduplicate their bounded starts across all roads.
        points = map(tuple, budget.take(points)) if budget else sorted(set(map(tuple, points)))
        for point in points:
            if (bounds is None or all(bounds[i] <= point[i] <= bounds[i + 3] for i in range(3))):
                if is_solid(*point):
                    yield point
        return
    x0, y0, z0, x1, y1, z1 = road['bbox']
    if bounds:
        x0, z0 = max(x0, bounds[0]), max(z0, bounds[2])
        x1, z1 = min(x1, bounds[3]), min(z1, bounds[5])
    if z0 > z1:
        return
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            heights = range(y1, y0 - 1, -1)
            for y in budget.take(heights) if budget else heights:
                if is_solid(x, y, z):
                    if bounds is None or bounds[1] <= y <= bounds[4]:
                        yield x, y, z
                    break
            if budget and budget.truncated:
                return


def _sections(columns, road, foot, spec):
    x, _, z = foot
    b = road['bbox']
    along_x = b[3] - b[0] >= b[5] - b[2]
    center = (b[2] + b[5]) // 2 if along_x else (b[0] + b[3]) // 2
    stride = spec.sample_stride
    along = [(x + d, z) if along_x else (x, z + d) for d in (-stride, 0, stride)]
    across = [(x, center + d) if along_x else (center + d, z) for d in spec.cross_section_offsets]

    def profile(points):
        return [dict(road_xyz=p, first_solid_y=y) for key in points for p, y in columns.get(key, ())]

    return dict(along_axis='x' if along_x else 'z', along=profile(along), across=profile(across))


def check_roadway_airspace(source, nodes, *, road_surfaces=None, solid=solid_block):
    """Scan each deck cell to its first solid overhead, grouping violations per road and owner.

    road_surfaces optionally maps road ids to exact world XYZ floor cells. Section
    sampling only affects the report. Every registered surface cell is checked.
    """
    nodes = list(nodes)
    violations = []
    checked = permitted = affected = 0

    for road in _roads(nodes):
        spec = node_airspace_spec(road)
        allows_unnamed_cover = not spec.allowed_instances and spec.sky_policy in (SkyPolicy.PORTICO, SkyPolicy.ARCHWAY)
        columns, groups = {}, {}
        for foot in _surface(source, road, road_surfaces, solid):
            x, floor, z = foot
            checked += 1
            ceiling = next((y for y in range(floor + 1, min(MAX_Y, floor + spec.max_check_height) + 1)
                            if solid(source.state(x, y, z))), None)
            columns.setdefault((x, z), []).append((foot, ceiling))
            if ceiling is None:
                continue
            hit = x, ceiling, z
            owner = resolve_instance_candidates(nodes, hit)
            if ceiling - floor <= spec.min_clearance_y:
                reason = 'insufficient_clearance'
            elif allows_unnamed_cover or (
                owner.candidates and all(n in spec.allowed_instances for n in owner.candidates)
            ):
                permitted += 1
                continue
            elif spec.sky_policy == SkyPolicy.OPEN_SKY:
                reason = 'open_sky_obstruction'
            else:
                reason = 'unpermitted_cover'
            key = (owner.candidates, reason)
            if key not in groups:
                groups[key] = dict(road_id=road['id'], reason=reason, **owner.to_dict(),
                                   affected_cells=0, lowest_intrusion_y=ceiling, samples=[], foot=foot)
            group = groups[key]
            affected += 1
            group['affected_cells'] += 1
            if ceiling < group['lowest_intrusion_y']:
                group.update(lowest_intrusion_y=ceiling, foot=foot)
            if len(group['samples']) < 8:
                group['samples'].append(hit)
        for group in groups.values():
            group['sections'] = _sections(columns, road, group.pop('foot'), spec)
            violations.append(group)
    return dict(checked_cells=checked, permitted_cover_cells=permitted,
                affected_cells=affected, violations=violations)


def check_endpoint_access(source, nodes, bounds, *, road_surfaces=None, max_visited=200000):
    """Search from registered road cells in the local box to each declared functional endpoint.

    A purpose-only declaration uses its walk ports as goals. At least one walk port
    is expected per functional instance. Missing declarations and measured outcomes
    are independent: geometry can still reach a declared goal without a named port.
    """
    _integer(max_visited, 'max_visited', 1)
    bounds = box_bounds(bounds)
    nodes = list(nodes)
    starts = None
    instances, outcomes = [], Counter()
    missing = 0
    for node in nodes:
        spec = node_endpoint_spec(node)
        if not (spec.purpose or spec.expected_endpoints):
            continue
        ports = [port['xyz'] for port in node.get('ports', {}).values() if port.get('kind', 'walk') == 'walk']
        missing += int(not ports)
        goals = spec.expected_endpoints or ports
        if goals and starts is None:
            materials = _WalkMaterials(source)
            budget = _StartBudget(max_visited)
            starts = set()
            for road in _roads(nodes):
                starts.update(_surface_cells(road, road_surfaces, materials.is_solid, bounds, budget))
                if budget.truncated:
                    break
        results = []
        if goals and (starts or budget.truncated):
            for goal in goals:
                result = _find_endpoint_path(materials, starts, goal, bounds, max_visited, budget)
                results.append(dict(endpoint=goal, **result))
        entry = dict(instance_id=node['id'], purpose=spec.purpose, missing_ports=int(not ports), endpoints=results)
        if results:
            statuses = {r['status'] for r in results}
            status = next(s for s in ('unreachable', 'undetermined', 'reachable') if s in statuses)
            entry['status'] = status
            outcomes[status] += 1
        else:
            entry.update(status='untested', reason='no_endpoints' if not goals else 'no_registered_road')
        instances.append(entry)
    coverage = CoverageSummary(len(instances), sum(outcomes.values()), missing, **outcomes)
    return dict(coverage=coverage.to_dict(), instances=instances)
