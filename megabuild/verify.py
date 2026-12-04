"""Native Minecraft block predicates compare omitted default properties correctly."""

from contextlib import ExitStack
from math import isfinite
import time


class VerificationResults(list):
    """Native readbacks in finalize-samples.json order, including unchecked samples."""

    @property
    def unverified_count(self):
        return sum(row['unverified'] for row in self)


def _matches(connection, xyz, predicate, deadline, poll_interval):
    x, y, z = xyz
    while time.monotonic() < deadline:
        reply = connection.command(f'execute if block {x} {y} {z} {predicate}')
        if 'not loaded' not in reply.lower():
            return reply
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(poll_interval, remaining))
    return None


def verify(connection, samples, timeout=30, poll_interval=0.15):
    if not isfinite(timeout) or timeout < 0 or not isfinite(poll_interval) or poll_interval <= 0:
        raise ValueError('Expected a finite nonnegative timeout and a finite positive poll_interval')
    deadline = time.monotonic() + timeout
    outcomes = VerificationResults()
    chunks = list(samples)
    for start in range(0, len(chunks), 5):
        batch = chunks[start : start + 5]
        releases = ExitStack()
        try:
            for cx, cz in batch:
                if time.monotonic() >= deadline:
                    break
                reply = connection.command(f'forceload add {cx * 16} {cz * 16}')
                if not reply.lower().startswith('marked'):
                    raise RuntimeError(f'Minecraft failed to load sample chunk ({cx}, {cz})')
                releases.callback(connection.command, f'forceload remove {cx * 16} {cz * 16}')
            for key in batch:
                ready = True
                for xyz, state in samples[key].items():
                    name = state.partition('[')[0]
                    reply = _matches(connection, xyz, name, deadline, poll_interval) if ready else None
                    type_match = reply is not None and reply.startswith('Test passed')
                    if type_match and name != state:
                        reply = _matches(connection, xyz, state, deadline, poll_interval)
                    ready = reply is not None
                    matched = ready and reply.startswith('Test passed')
                    outcomes.append(
                        dict(
                            xyz=list(xyz),
                            expected=state,
                            matched=matched,
                            response=reply if ready else 'Sample unverified before the shared deadline',
                            type_match=ready and type_match,
                            state_match=matched if name != state else None,
                            unverified=not ready,
                        )
                    )
        finally:
            releases.close()
    return outcomes


def component_parent(node):
    """Resolve the current or legacy parent field, ignoring a selected self-reference."""
    for field in ('parent_id', 'parent'):
        parent = node.get(field)
        if isinstance(parent, str) and parent.strip():
            return parent if parent != node['id'] else None
    return None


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
        if entry['missing_ports']:
            defects.append(('endpoint_reachability', boxes[entry['instance_id']],
                            dict(instance_id=entry['instance_id'], reason='missing_ports')))
        if entry['status'] in ('unreachable', 'untested'):
            detail = dict(instance_id=entry['instance_id'], reason=entry['status'])
            if entry.get('reason'):
                detail['detail'] = entry['reason']
            defects.append(('endpoint_reachability', boxes[entry['instance_id']], detail))
    metrics = []
    for report in visibility_reports:
        metric = normalize_visibility_report(report['visibility']).to_dict()
        metrics.append(dict(**metric, target_bounds=report['target_bounds'],
                            visible_pixels=report['visible_pixels'], projected_pixels=report['projected_pixels'],
                            replay=report['replay'], world_revision=report['world_revision']))
    scales = {key: dict(width=b[3] - b[0] + 1, depth=b[5] - b[2] + 1, height=b[4] - b[1] + 1)
              for key, b in boxes.items()}
    ratios = {}
    for node in nodes:
        parent = component_parent(node)
        if parent in scales:
            child = node['id']
            ratios[child] = dict(parent=parent, height_to_parent=scales[child]['height'] / scales[parent]['height'])
    return dict(roadway_airspace=roads, endpoint_reachability=endpoints,
                decomposed_metrics=dict(absolute_scale=scales, component_ratios=ratios,
                                        target_visible_area=metrics)), defects
