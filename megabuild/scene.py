"""Version-bound scene nodes and exact intersections of sparse layer writes."""

from collections import defaultdict
from dataclasses import asdict, dataclass, field
import json

import numpy as np

from .anvil import UNSET
from .evidence import AirspaceSpec, attribute_instance, node_airspace_spec, node_endpoint_spec
from .geometry import box_bounds
from .inspect import layer_sections

DIRECTIONS = dict(north=(0, -1), south=(0, 1), east=(1, 0), west=(-1, 0))


@dataclass
class SceneNode:
    id: str
    kind: str
    layer: str
    bbox: list
    protection: str = 'writable'
    land_use: str = ''
    ports: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    allowed_carvers: list = field(default_factory=list)
    clearances: list = field(default_factory=list)
    parent: str | None = None
    airspace: dict | AirspaceSpec | None = None
    purpose: str | None = None
    expected_endpoints: list | tuple | None = None
    parent_id: str | None = None
    shared_columns: list | tuple | None = None
    column_owner: str | None = None

    def record(self, bounds):
        if not all(isinstance(v, str) and v.strip() for v in (self.id, self.kind, self.layer)):
            raise ValueError('Scene nodes need an id, kind and layer')
        if self.protection not in ('locked', 'carve_only_registered', 'writable'):
            raise ValueError('Unknown scene protection')
        box = box_bounds(self.bbox)
        if any(box[i] < bounds[i] or box[i + 3] > bounds[i + 3] for i in range(3)):
            raise ValueError('Scene node outside site')
        for port in self.ports.values():
            point = port['xyz']
            if (
                len(point) != 3
                or any(type(n) != int for n in point)
                or port.get('facing') not in (*DIRECTIONS, None)
                or type(port.get('width', 1)) != int
                or port.get('width', 1) < 1
            ):
                raise ValueError('Invalid scene port')
        for volume in self.clearances:
            box_bounds(volume)
        record = asdict(self)
        for key in ('airspace', 'purpose', 'expected_endpoints', 'parent_id', 'shared_columns', 'column_owner'):
            if record[key] is None:
                del record[key]
        for key in ('parent_id', 'column_owner'):
            if key in record and not (isinstance(record[key], str) and record[key].strip()):
                raise ValueError(f'{key} must be a nonempty node id')
        if self.parent_id == self.id:
            raise ValueError('parent_id cannot refer to the node itself')
        if self.shared_columns is not None:
            list(_column_ranges(self.shared_columns, box))
        if 'airspace' in record:
            record['airspace'] = node_airspace_spec(record).to_dict()
        if 'purpose' in record or 'expected_endpoints' in record:
            declared = node_endpoint_spec(record).to_dict()
            record.update({key: value for key, value in declared.items() if key in record})
        return record


def _column_ranges(declarations, box):
    """Validate inclusive XZ pairs/rectangles or XYZ boxes in the node envelope."""
    if not isinstance(declarations, (list, tuple)):
        raise ValueError('shared_columns must be a sequence')
    for entry in declarations:
        if not isinstance(entry, (list, tuple)) or not all(type(n) is int for n in entry):
            raise ValueError('shared_columns requires integer coordinates')
        if len(entry) == 2:
            x0, z0 = x1, z1 = entry
        elif len(entry) == 4:
            x0, z0, x1, z1 = entry
        elif len(entry) == 6:
            x0, y0, z0, x1, y1, z1 = entry
            if not box[1] <= y0 <= y1 <= box[4]:
                raise ValueError('shared_columns Y range outside node')
        else:
            raise ValueError('shared_columns entries require 2, 4 or 6 coordinates')
        if not (box[0] <= x0 <= x1 <= box[3] and box[2] <= z0 <= z1 <= box[5]):
            raise ValueError('shared_columns XZ range outside node')
        yield x0, z0, x1, z1


class ColumnOwners(dict):
    """Map shared (x, z) columns to their single writer."""

    def is_read_only(self, node_id, x, z):
        return self.get((x, z), node_id) != node_id


def resolve_column_owners(nodes):
    """A declaration claims its columns for column_owner (defaulting to its own id)."""
    owners = ColumnOwners()
    for node in nodes:
        if isinstance(node, SceneNode):
            node = node.record(node.bbox)
        if 'shared_columns' not in node:
            continue
        writer = node.get('column_owner', node['id'])
        if not isinstance(writer, str) or not writer.strip():
            raise ValueError('column_owner must be a nonempty node id')
        for x0, z0, x1, z1 in _column_ranges(node['shared_columns'], node['bbox']):
            for x in range(x0, x1 + 1):
                for z in range(z0, z1 + 1):
                    previous = owners.setdefault((x, z), writer)
                    if previous != writer:
                        raise ValueError(f'Conflicting column_owner at {(x, z)}: {previous} and {writer}')
    return owners


def resolve_instance_candidates(nodes, xyz, writing_layers=()):
    return attribute_instance(xyz, nodes, writing_layers)


def intersects(a, b):
    return all(a[i] <= b[i + 3] and b[i] <= a[i + 3] for i in range(3))


def nodes(db, kind=None, layer=None, bbox=None):
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE name='scene_nodes'").fetchone():
        return []
    rows = db.execute(
        'SELECT n.data FROM scene_nodes n JOIN layers l ON l.version=n.version ORDER BY l.name,n.id'
    )
    return [
        n
        for (raw,) in rows
        for n in [json.loads(raw)]
        if (kind is None or n['kind'] == kind)
        and (layer is None or n['layer'] == layer)
        and (bbox is None or intersects(bbox, n['bbox']))
    ]


def save_nodes(db, version, layer, records, bounds):
    others = {n['id'] for n in nodes(db) if n['layer'] != layer}
    for entry in records:
        node = SceneNode(**dict(entry, layer=entry.get('layer', layer)))
        if node.layer != layer or node.id in others:
            raise ValueError('Scene node id or layer conflict')
        record = node.record(bounds)
        others.add(node.id)
        db.execute('INSERT INTO scene_nodes VALUES (?,?,?)', (version, node.id, json.dumps(record)))


def _section_slice(box, start):
    lo = [max(0, box[i] - start[i]) for i in range(3)]
    hi = [min(16, box[i + 3] - start[i] + 1) for i in range(3)]
    if all(a < b for a, b in zip(lo, hi)):
        return tuple(slice(a, b) for a, b in zip(lo, hi))


def _protection_masks(rules, start, culprit):
    covered = np.zeros((16, 16, 16), bool)
    forbidden = np.zeros_like(covered)
    for node, local in rules:
        if node.get('only', culprit) != culprit:
            continue
        covered[local] = True
        if node['protection'] == 'locked':
            forbidden[local] = True
        elif culprit not in node.get('allowed_carvers', ()):
            # A clearance exempts only this rule, never another overlapping lock.
            denied = np.ones_like(covered)
            for box in node.get('clearances', ()):
                clearance = _section_slice(box, start)
                if clearance is not None:
                    denied[clearance] = False
            forbidden[local] |= denied[local]
    return covered, forbidden


def _accumulate_conflict(groups, kind, origin, culprit, start, mask):
    count = int(np.count_nonzero(mask))
    if not count:
        return
    extents = [np.flatnonzero(mask.any(axis=axes)) for axes in ((1, 2), (0, 2), (0, 1))]
    low = [base + int(axis[0]) for base, axis in zip(start, extents)]
    high = [base + int(axis[-1]) for base, axis in zip(start, extents)]
    # C-order matches XYZ tuple order within a section. Merge its first 16 globally.
    offsets = np.unravel_index(np.flatnonzero(mask)[:16], mask.shape)
    samples = list(zip(*[(axis + base).tolist() for axis, base in zip(offsets, start)]))
    key = kind, origin, culprit
    if key not in groups:
        groups[key] = dict(kind=kind, origin_layer=origin, culprit_layer=culprit, voxel_count=count,
                           bbox=low + high, samples=samples)
    else:
        group = groups[key]
        group['voxel_count'] += count
        box = group['bbox']
        group['bbox'] = list(map(min, low, box[:3])) + list(map(max, high, box[3:]))
        group['samples'] = sorted(group['samples'] + samples)[:16]


def conflicts(db, *, candidate=None, layer_pairs=()):
    """Stream intersections per section. A candidate replaces its layer only for this preview."""
    if db is None:
        return {'events': [], 'registered_carve': 0}
    protected = defaultdict(list)
    for node in nodes(db):
        if node['protection'] != 'writable':
            protected[node['layer']].append(node)
    for origin, culprit in layer_pairs or ():
        box = db.execute(
            'SELECT min(cx),min(sy),min(cz),max(cx),max(sy),max(cz) FROM patches p '
            'JOIN layers l ON l.version=p.version WHERE l.name=?', (origin,)
        ).fetchone()
        if box[0] is not None:
            protected[origin].append(dict(bbox=[n * 16 + (15 if i >= 3 else 0) for i, n in enumerate(box)],
                                          protection='locked', only=culprit))
    if candidate and protected:
        name, patch = candidate
        # Unknown candidate solids compare unequal to every stored ID. UNSET remains a hole.
        table = np.full(UNSET + 1, UNSET + 1, np.int32)
        table[UNSET] = UNSET
        for i, state in enumerate(patch.palette.states):
            row = db.execute('SELECT id FROM palette WHERE state=?', (state,)).fetchone()
            if row:
                table[i] = row[0]

    groups = {}
    for origin, rules in protected.items():
        if candidate and name == origin:
            keys = patch.sections
        else:
            boxes = [rule['bbox'] for rule in rules]
            limits = [(min(b[i] for b in boxes) >> 4, max(b[i + 3] for b in boxes) >> 4) for i in range(3)]
            keys = db.execute(
                'SELECT p.cx,p.sy,p.cz FROM patches p JOIN layers l ON l.version=p.version '
                'WHERE l.name=? AND p.cx BETWEEN ? AND ? AND p.sy BETWEEN ? AND ? AND p.cz BETWEEN ? AND ?',
                (origin, *limits[0], *limits[1], *limits[2]))
        for cx, sy, cz in keys:
            start = cx * 16, sy * 16, cz * 16
            local_rules = [(r, local) for r in rules if (local := _section_slice(r['bbox'], start)) is not None]
            if not local_rules:
                continue
            stack = {layer: ids for layer, _, _, ids in layer_sections(db, cx, cz, sy)}
            if candidate:
                stack.pop(name, None)
                ids = patch.sections.get((cx, sy, cz))
                if ids is not None:
                    stack[name] = table[ids]
            original = stack[origin]
            solid = (original != UNSET) & (original != 0)
            for culprit, new in stack.items():
                if culprit <= origin:
                    continue
                changed = solid & (new != UNSET) & (new != original)
                if not changed.any():
                    continue
                covered, forbidden = _protection_masks(local_rules, start, culprit)
                changed &= covered
                carve = changed & (new == 0)
                _accumulate_conflict(groups, 'registered_carve', origin, culprit, start, carve & ~forbidden)
                _accumulate_conflict(groups, 'unauthorized_carve', origin, culprit, start, carve & forbidden)
                _accumulate_conflict(groups, 'unauthorized_overwrite', origin, culprit, start, changed & (new != 0))
    findings = sorted(groups.values(), key=lambda g: (g['origin_layer'], g['culprit_layer'], g['samples'][0]))
    return dict(
        events=findings,
        registered_carve=sum(f['voxel_count'] for f in findings if f['kind'] == 'registered_carve'),
    )


def enforce(db, changed):
    resolve_column_owners(nodes(db))
    hits = [
        f
        for f in conflicts(db)['events']
        if changed in (f['origin_layer'], f['culprit_layer']) and f['kind'] != 'registered_carve'
    ]
    if hits:
        raise ValueError(json.dumps(hits))
