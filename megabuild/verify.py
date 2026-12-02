"""Native Minecraft block predicates compare omitted default properties correctly."""

import time


def _matches(connection, xyz, predicate):
    deadline = time.monotonic() + 30
    x, y, z = xyz
    while True:
        reply = connection.command(f'execute if block {x} {y} {z} {predicate}')
        if 'not loaded' not in reply.lower() or time.monotonic() >= deadline:
            return reply
        time.sleep(0.15)


def verify(connection, samples):
    outcomes = []
    chunks = list(samples)
    for start in range(0, len(chunks), 5):
        loaded = []
        try:
            for cx, cz in chunks[start : start + 5]:
                reply = connection.command(f'forceload add {cx * 16} {cz * 16}')
                if not reply.lower().startswith('marked'):
                    raise RuntimeError(f'Minecraft failed to load sample chunk ({cx}, {cz})')
                loaded.append((cx, cz))
            for key in loaded:
                for xyz, state in samples[key].items():
                    name = state.partition('[')[0]
                    reply = _matches(connection, xyz, name)
                    type_match = reply.startswith('Test passed')
                    if type_match and name != state:
                        reply = _matches(connection, xyz, state)
                    matched = reply.startswith('Test passed')
                    outcomes.append(
                        dict(
                            xyz=list(xyz),
                            expected=state,
                            matched=matched,
                            response=reply,
                            type_match=type_match,
                            state_match=matched if name != state else None,
                        )
                    )
        finally:
            for cx, cz in loaded:
                connection.command(f'forceload remove {cx * 16} {cz * 16}')
    return outcomes


def delivery_evidence(source, nodes, bounds, road_surfaces, visibility_reports):
    """Combine independent measurements and locate only confirmed delivery defects."""
    from .access import check_endpoint_access, check_roadway_airspace
    from .evidence import normalize_visibility_report

    roads = check_roadway_airspace(source, nodes, road_surfaces=road_surfaces)
    endpoints = check_endpoint_access(source, nodes, bounds, road_surfaces=road_surfaces)
    boxes = {n['id']: n['bbox'] for n in nodes}
    defects = []
    for violation in roads['violations']:
        hit = violation['samples'][0]
        defects.append(('roadway_airspace', (*hit, *hit), violation))
    for entry in endpoints['instances']:
        for reason in ('missing_ports', 'unreachable'):
            if (reason == 'missing_ports' and entry['missing_ports']) or entry['status'] == reason:
                defects.append(('endpoint_reachability', boxes[entry['instance_id']],
                                dict(instance_id=entry['instance_id'], reason=reason)))
    metrics = []
    for report in visibility_reports:
        metric = normalize_visibility_report(report['visibility']).to_dict()
        metrics.append(dict(**metric, target_bounds=report['target_bounds'],
                            visible_pixels=report['visible_pixels'], projected_pixels=report['projected_pixels'],
                            replay=report['replay'], world_revision=report['world_revision']))
    scales = {key: dict(width=b[3] - b[0] + 1, depth=b[5] - b[2] + 1, height=b[4] - b[1] + 1)
              for key, b in boxes.items()}
    ratios = {n['id']: dict(parent=n['parent'], height_to_parent=scales[n['id']]['height'] /
                            scales[n['parent']]['height']) for n in nodes if n.get('parent') in scales}
    return dict(roadway_airspace=roads, endpoint_reachability=endpoints,
                decomposed_metrics=dict(absolute_scale=scales, component_ratios=ratios,
                                        target_visible_area=metrics)), defects
