"""Extract, trial fit and reassemble a single scene node on a published LayerStore."""

from copy import deepcopy
from dataclasses import dataclass, field
import json
from pathlib import Path
import zlib

import numpy as np

from . import scene
from .access import _roads, _sections, _surface, check_endpoint_access
from .anvil import AIR, MAX_Y, MIN_Y, SECTION_SHAPE, UNSET, GeometryReader, canonical_state, worldfiles
from .evidence import SkyPolicy, node_airspace_spec, node_endpoint_spec
from .geometry import VoxelPatch, _check_palette_indices, section_boxes
from .inspect import layer_sections
from .prefab import _coordinates, patch_from_voxels, voxel_recipe
from .walk import solid_block
from .world_store import LayerStore


DEFAULT_MAX_CELLS = 1_048_576
_SAMPLE_LIMIT = 16


def _inside(point, box):
    return all(box[i] <= point[i] <= box[i + 3] for i in range(3))


@dataclass(frozen=True)
class PartKit:
    """Bounds, node records, ports and column claims use world coordinates.

    Exported voxels use local = world - origin_xyz, with block states unchanged.
    UNSET in an edit preserves the original cell. Use explicit air to carve.
    """

    world: Path
    base_revision: str
    node: dict
    core_bbox: tuple
    halo_bbox: tuple
    origin_xyz: tuple
    nodes: tuple
    read_only_columns: dict
    road_surfaces: dict
    _snapshot: VoxelPatch = field(repr=False)

    def to_local(self, xyz):
        return tuple(v - o for v, o in zip(_coordinates(xyz), self.origin_xyz))

    def to_world(self, xyz):
        return tuple(v + o for v, o in zip(_coordinates(xyz), self.origin_xyz))

    def export_patch(self):
        """Return a separately editable VoxelPatch including the read-only halo."""
        return deepcopy(self._snapshot)

    def to_dict(self):
        """Portable kit description, including a local-coordinate voxel recipe."""
        return json.loads(json.dumps(dict(
            world=str(self.world), base_revision=self.base_revision, node=self.node,
            core_bbox=self.core_bbox, halo_bbox=self.halo_bbox, origin_xyz=self.origin_xyz,
            nodes=self.nodes, read_only_columns=[[*xz, owner] for xz, owner in self.read_only_columns.items()],
            road_surfaces=self.road_surfaces, **voxel_recipe(self._snapshot),
        )))

    @classmethod
    def from_dict(cls, data):
        return cls(Path(data['world']), data['base_revision'], deepcopy(data['node']),
                   tuple(data['core_bbox']), tuple(data['halo_bbox']), tuple(data['origin_xyz']),
                   tuple(deepcopy(data['nodes'])), {(x, z): owner for x, z, owner in data['read_only_columns']},
                   {k: tuple(map(tuple, points)) for k, points in data['road_surfaces'].items()},
                   patch_from_voxels(data['voxels']))

    @property
    def ports(self):
        return {n['id']: n['ports'] for n in self.nodes if n['ports']}

    @property
    def protected_nodes(self):
        return tuple(n for n in self.nodes
                     if n['id'] != self.node['id'] and n['protection'] != 'writable'
                     and scene.intersects(self.halo_bbox, n['bbox']))

    @property
    def roads(self):
        return tuple(_roads(self.nodes))


def extract_part(store, node_id, *, halo=5, road_surfaces=None, max_cells=DEFAULT_MAX_CELLS):
    """Capture a node and its halo if their height-clipped volume fits max_cells."""
    with store.reading() as db:
        revision = store.check_published()
        if revision is None:
            raise ValueError('A published world revision is required')
        return _capture(store, db, revision, node_id, halo, road_surfaces, max_cells=max_cells)


def _capture_box(core, halo, max_cells):
    if type(halo) is not int or halo < 0:
        raise ValueError('halo must be a nonnegative integer')
    if type(max_cells) is not int or max_cells <= 0:
        raise ValueError('max_cells must be a positive integer')
    x, y, z, xx, yy, zz = core
    box = (x - halo, max(MIN_Y, y - halo), z - halo,
           xx + halo, min(MAX_Y, yy + halo), zz + halo)
    sx, sy, sz = (box[i + 3] - box[i] + 1 for i in range(3))
    if min(sx, sy, sz) <= 0:
        raise ValueError('Empty part capture box after clipping to world height')
    cells = sx * sy * sz
    if cells > max_cells:
        raise ValueError(f'Part capture {sx}x{sy}x{sz} requires {cells} cells, exceeding '
                         f'max_cells={max_cells}. Split the part or reduce the halo.')
    return box


def _capture(store, db, revision, node_id, halo, road_surfaces, *, max_cells=DEFAULT_MAX_CELLS):
    records = scene.nodes(db)
    node = next((n for n in records if n['id'] == node_id), None)
    if node is None:
        raise ValueError(f'Unknown scene node {node_id!r}')
    core = tuple(node['bbox'])
    box = _capture_box(core, halo, max_cells)
    x, y, z = core[:3]
    # Keep even a full-height sandbox representable in VoxelPatch.
    origin = (x, max(box[4] - MAX_Y, min(y, box[1] - MIN_Y)), z)
    local_box = tuple(n - origin[i % 3] for i, n in enumerate(box))
    ids, states = GeometryReader(str(store.world.world)).box(*box)
    snapshot = VoxelPatch()
    table = np.array([snapshot.palette.id(s) for s in states], dtype=np.uint16)
    for key, local, clipped in section_boxes(local_box):
        source = tuple(slice(clipped[i] - local_box[i], clipped[i + 3] - local_box[i] + 1)
                       for i in range(3))
        snapshot._section(key)[local] = table[ids[source]]

    # Column ownership and road airspace can reach beyond the vertical halo.
    footprint = (box[0], MIN_Y, box[2], box[3], MAX_Y, box[5])
    nearby = tuple(n for n in records if scene.intersects(n['bbox'], footprint))
    owners = scene.resolve_column_owners(nearby)
    locked = {p: owner for p, owner in owners.items()
              if owners.is_read_only(node_id, *p) and _inside((p[0], y, p[1]), box)}
    masks = {r['id']: tuple(tuple(p) for p in road_surfaces[r['id']] if _inside(p, footprint))
             for r in _roads(nearby) if road_surfaces is not None and r['id'] in road_surfaces}
    return PartKit(store.world.world.resolve(), revision, node, core, box, origin, nearby,
                   locked, masks, snapshot)


def _changes(kit, edited):
    """Compare explicit local cells by state, including cells outside the snapshot."""
    snapshot = kit._snapshot
    states = {s: i for i, s in enumerate(snapshot.palette.states)}
    remap = np.full(UNSET + 1, -1, dtype=np.int32)
    edited_states = [canonical_state(state) for state in edited.palette.states]
    remap[:len(edited.palette)] = [states.get(s, -1) for s in edited_states]
    changes = {}
    for section in edited:
        key = (section.cx, section.sy, section.cz)
        ids = section.ids
        _check_palette_indices(ids, edited.palette)
        mask = ids != UNSET
        if key in snapshot.sections:
            mask &= remap[ids] != snapshot.sections[key]
        start = kit.to_world(tuple(k * 16 for k in key))
        for offset in np.argwhere(mask):
            xyz = tuple(int(d) + v for d, v in zip(offset, start))
            changes[xyz] = edited_states[ids[tuple(offset)]]
    return changes


@dataclass
class _HitGroup:
    hits: int = 0
    sections: dict = field(default_factory=dict)


class _FitDiagnostics:
    """Keep bounded examples and one occupancy bit per cell for exact spatial unions."""

    def __init__(self):
        self.groups = {}
        self.samples = []

    def add(self, reason, xyz, *, details=None, **ownership):
        key = (reason, tuple(ownership.items()))
        group = self.groups.get(key)
        if group is None:
            group = self.groups[key] = _HitGroup()
        group.hits += 1
        x, y, z = xyz
        section = x >> 4, y >> 4, z >> 4
        offset = ((x & 15) << 8) | ((y & 15) << 4) | (z & 15)
        group.sections[section] = group.sections.get(section, 0) | (1 << offset)
        if group.hits <= _SAMPLE_LIMIT:
            self.samples.append(dict(reason=reason, xyz=xyz, **ownership, **(details or {})))

    def report(self):
        union = {}
        groups = []
        total = 0
        for (reason, ownership), group in self.groups.items():
            for section, bits in group.sections.items():
                union[section] = union.get(section, 0) | bits
            total += group.hits
            groups.append(dict(reason=reason, **dict(ownership), hits=group.hits,
                               affected_cells=sum(bits.bit_count() for bits in group.sections.values()),
                               omitted=max(0, group.hits - _SAMPLE_LIMIT)))
        return dict(diagnostics=self.samples, diagnostic_summary=dict(
            hits=total, affected_cells=sum(bits.bit_count() for bits in union.values()),
            omitted=total - len(self.samples), groups=groups))


def _revision_failure(kit, revision, xyz, reason='stale_revision'):
    problems = _FitDiagnostics()
    problems.add(reason, xyz, details=dict(base_revision=kit.base_revision, world_revision=revision))
    return dict(passed=False, world_revision=revision, delta_count=0, **problems.report())


def _core_layers(db, core):
    """Only decode sections touching the core for ownership and bearing checks."""
    palette = LayerStore._palette(db)
    layers = {}
    for key, _, _ in section_boxes(core):
        cx, sy, cz = key
        for name, _, _, ids in layer_sections(db, cx, cz, sy):
            if name not in layers:
                layers[name] = VoxelPatch(palette)
            layers[name].sections[key] = ids
    return layers


class _Preview:
    def __init__(self, world):
        self.reader = GeometryReader(str(world))
        self.changes = {}

    def state(self, x, y, z):
        state = self.changes.get((x, y, z))
        return state if state is not None else self.reader.block(x, y, z) or AIR


def _preview_writes(kit, changes, layers, preview, problems):
    layer = kit.node['layer']
    protected = kit.protected_nodes
    upper = [(name, patch) for name, patch in layers.items() if name > layer]
    for xyz, state in changes.items():
        x, _, z = xyz
        if not _inside(xyz, kit.core_bbox):
            reason = 'read_only_halo' if _inside(xyz, kit.halo_bbox) else 'outside_sandbox'
            problems.add(reason, xyz)
            continue
        if (x, z) in kit.read_only_columns:
            problems.add('read_only_column', xyz, owner=kit.read_only_columns[x, z])
        for n in protected:
            if not _inside(xyz, n['bbox']) or n['layer'] not in layers:
                continue
            original = layers[n['layer']].state(*xyz)
            if original in (None, AIR, state):
                continue
            if (state == AIR and n['protection'] == 'carve_only_registered'
                    and (layer in n['allowed_carvers'] or any(_inside(xyz, b) for b in n['clearances']))):
                continue
            reason = 'unauthorized_carve' if state == AIR else 'unauthorized_overwrite'
            problems.add(reason, xyz, node_id=n['id'])
        for name, patch in upper:
            if patch.get(*xyz) != UNSET:
                problems.add('occluded_by_layer', xyz, layer=name)
                break
        else:
            preview.changes[xyz] = state


def _column_feet(kit, layers, changes):
    """Find the lowest remaining part solid in each XZ column, excluding terrain."""
    layer = kit.node['layer']
    part = layers.get(layer)
    upper = [patch for name, patch in layers.items() if name > layer]
    feet = {}

    def include(x, y, z):
        if (x, z) not in kit.read_only_columns:
            feet[x, z] = min(y, feet.get((x, z), y))

    if part is not None:
        solids = np.zeros(UNSET + 1, dtype=bool)
        solids[:len(part.palette)] = [solid_block(s) for s in part.palette.states]
        for key, local, clipped in section_boxes(kit.core_bbox):
            if key not in part.sections:
                continue
            mask = solids[part.sections[key][local]]
            for covering in upper:
                if key in covering.sections:
                    mask &= covering.sections[key][local] == UNSET
            for offset in np.argwhere(mask):
                xyz = tuple(clipped[i] + int(offset[i]) for i in range(3))
                if xyz not in changes:
                    include(*xyz)
    for xyz, state in changes.items():
        if solid_block(state):
            include(*xyz)
    return feet


def _check_support(kit, preview, layers, foundation, problems):
    additions = {}
    for (x, z), bottom in _column_feet(kit, layers, preview.changes).items():
        y = bottom - 1
        while y >= kit.core_bbox[1] and foundation and not solid_block(preview.state(x, y, z)):
            y -= 1
        if not solid_block(preview.state(x, y, z)):
            problems.add('unsupported_foot', (x, bottom, z), details=dict(gap_xyz=(x, bottom - 1, z)))
        else:
            for level in range(y + 1, bottom):
                additions[x, level, z] = foundation
    return additions


def _road_masks(kit, preview):
    # Preserve the road's original envelope for attribution and cross sections.
    # Limit deck sampling to the neighborhood, including decks below the halo.
    x, y, z, xx, yy, zz = kit.halo_bbox
    return {r['id']: tuple(_surface(preview, r, kit.road_surfaces, solid_block,
                                     (x, y - node_airspace_spec(r).max_check_height, z, xx, yy, zz)))
            for r in kit.roads}


def _fit_roadway_airspace(kit, preview, masks, problems):
    """Feed every intrusion to the fit before limiting the separate roadway report's examples."""
    checked = permitted = affected = 0
    violations = []
    for road in kit.roads:
        road_id = road['id']
        spec = node_airspace_spec(road)
        columns, groups = {}, {}
        # Match the canonical explicit-mask order for graded roads and tied lowest intrusions.
        for foot in sorted(masks[road_id]):
            x, floor, z = foot
            checked += 1
            ceiling = next((y for y in range(floor + 1, min(MAX_Y, floor + spec.max_check_height) + 1)
                            if solid_block(preview.state(x, y, z))), None)
            columns.setdefault((x, z), []).append((foot, ceiling))
            if ceiling is None:
                continue
            xyz = (x, ceiling, z)
            owner = scene.resolve_instance_candidates(kit.nodes, xyz)
            if ceiling - floor <= spec.min_clearance_y:
                reason = 'insufficient_clearance'
            elif ((owner.candidates and all(n in spec.allowed_instances for n in owner.candidates))
                  or (not spec.allowed_instances and spec.sky_policy in (SkyPolicy.PORTICO, SkyPolicy.ARCHWAY))):
                permitted += 1
                continue
            else:
                reason = 'open_sky_obstruction' if spec.sky_policy == SkyPolicy.OPEN_SKY else 'unpermitted_cover'

            problems.add(reason, xyz, road_id=road_id, candidates=owner.candidates)
            affected += 1
            key = reason, owner.candidates
            if key not in groups:
                groups[key] = dict(road_id=road_id, reason=reason, **owner.to_dict(),
                                   affected_cells=0, lowest_intrusion_y=ceiling, foot=foot, samples=[])
            group = groups[key]
            group['affected_cells'] += 1
            if ceiling < group['lowest_intrusion_y']:
                group.update(lowest_intrusion_y=ceiling, foot=foot)
            if len(group['samples']) < 8:
                group['samples'].append(xyz)
        for group in groups.values():
            group['sections'] = _sections(columns, road, group.pop('foot'), spec)
            violations.append(group)
    return dict(checked_cells=checked, permitted_cover_cells=permitted,
                affected_cells=affected, violations=violations)


def trial_fit_part(store, kit, edited, *, foundation=None):
    """Return world-coordinate diagnostics and a sparse delta; never stage a layer.

    foundation optionally names a solid material for vertical, in-core footings.
    Endpoint coverage is diagnostic. Road airspace violations reject the fit.
    """
    if foundation is not None:
        foundation = canonical_state(foundation)
        if not solid_block(foundation):
            raise ValueError('Foundation material must be solid')
    changes = _changes(kit, edited)
    anchor = next(iter(changes), kit.core_bbox[:3])
    with store.reading() as db:
        revision = store.check_published()
        if store.world.world.resolve() != kit.world:
            return _revision_failure(kit, revision, anchor, 'different_world')
        if revision != kit.base_revision:
            return _revision_failure(kit, revision, anchor)
        layers = _core_layers(db, kit.core_bbox)
        preview = _Preview(kit.world)
        problems = _FitDiagnostics()
        _preview_writes(kit, changes, layers, preview, problems)
        if not problems.groups:
            additions = _check_support(kit, preview, layers, foundation, problems)
            _preview_writes(kit, additions, layers, preview, problems)
        masks = _road_masks(kit, preview)
        roads = _fit_roadway_airspace(kit, preview, masks, problems)
        result = dict(world_revision=revision, passed=False, delta_count=0,
                      roadway_airspace=roads, **problems.report())
        spec = node_endpoint_spec(kit.node)
        if spec.purpose or spec.expected_endpoints:
            nodes = [r for r in kit.roads if r['id'] != kit.node['id']] + [kit.node]
            result['endpoint_access'] = check_endpoint_access(preview, nodes, kit.halo_bbox, road_surfaces=masks)
        if not problems.groups:
            # A footing may restore an explicitly removed block to its original state.
            delta = {p: s for p, s in preview.changes.items() if kit._snapshot.state(*kit.to_local(p)) != s}
            result.update(passed=True, delta_count=len(delta), delta=delta)
        return result


def _layer_patch(db, name):
    patch = VoxelPatch(LayerStore._palette(db))
    rows = db.execute('SELECT p.cx,p.sy,p.cz,p.blocks FROM layers l JOIN patches p ON p.version=l.version '
                      'WHERE l.name=?', (name,))
    for cx, sy, cz, packed in rows:
        patch.sections[cx, sy, cz] = np.frombuffer(zlib.decompress(packed), '<u2').reshape(SECTION_SHAPE).copy()
    return patch


def _publish_site(path, data):
    worldfiles.atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


def assemble_part(store, kit, edited, *, foundation=None, site_path=None):
    """Trial fit, then publish the full sparse target layer with only its delta applied.

    site_path defaults to site.json beside the project layer database.
    """
    result = trial_fit_part(store, kit, edited, foundation=foundation)
    if not result['passed'] or not result['delta_count']:
        return result
    changes = result['delta']
    layer = kit.node['layer']
    site_path = Path(site_path) if site_path is not None else store.database.parent / 'site.json'
    with store.reading() as db:
        revision = store.check_published()
        if revision != kit.base_revision:
            return _revision_failure(kit, revision, next(iter(changes)))
        patch = _layer_patch(db, layer)
        for xyz, state in changes.items():
            patch.put(*xyz, state)
        terrain = json.loads(site_path.read_text(encoding='utf-8')).get('terrain_layers', {}).get(layer)

    class RevisionChanged(Exception):
        pass

    def sections():
        # commit_site consumes this stream inside its existing exclusive world lock.
        # A publication since the read must abort the staging transaction.
        current = store.check_published()
        if current != kit.base_revision:
            raise RevisionChanged(current)
        yield from patch

    try:
        commit = store.commit_site(site_path, _publish_site, name=layer, sections=sections(),
                                   palette=patch.palette, terrain=terrain, features=None, rollback=None)
    except RevisionChanged as changed:
        return _revision_failure(kit, changed.args[0], next(iter(changes)))
    return dict(result, world_revision=commit['world_revision'], layer_version=commit['layer_version'])


def fit_from_dict(store, data, voxels=None, *, foundation=None, dry_run=True, max_cells=DEFAULT_MAX_CELLS):
    """Fit local edits against the published baseline and its authoritative ownership."""
    if type(dry_run) is not bool:
        raise ValueError('dry_run must be a boolean')
    halo = data['core_bbox'][0] - data['halo_bbox'][0]
    with store.reading() as db:
        revision = store.check_published()
        different_world = Path(data['world']) != store.world.world.resolve()
        if different_world or revision != data['base_revision']:
            _capture_box(data['core_bbox'], halo, max_cells)
            kit = PartKit.from_dict(data)
            edited = kit._snapshot if voxels is None else patch_from_voxels(voxels)
            xyz = next(iter(_changes(kit, edited)), kit.core_bbox[:3])
            return _revision_failure(kit, revision, xyz, 'different_world' if different_world else 'stale_revision')
        baseline = _capture(store, db, revision, data['node']['id'], halo, data['road_surfaces'],
                            max_cells=max_cells)
    edited = patch_from_voxels(data['voxels'] if voxels is None else voxels)
    operation = trial_fit_part if dry_run else assemble_part
    result = operation(store, baseline, edited, foundation=foundation)
    if 'delta' in result:
        result['delta'] = [[*xyz, state] for xyz, state in result['delta'].items()]
    return result
