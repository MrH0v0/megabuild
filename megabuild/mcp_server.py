"""Standalone stdio tool surface for the isolated offline megabuild workflow."""
from __future__ import annotations

import base64
from collections import defaultdict
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import time

from . import blockout as massing
from . import grammar, inspect, mesh_export, part_kit, scene, views, wireframe
from .anvil import DATA_VERSION, MAX_Y, MIN_Y, AnvilWorld, Palette, canonical_state, nbt, worldfiles
from .audit import audit, effective_terrain
from .chunky import DEFAULT_EXPOSURE, JAVA_DISCOVERY_ERRORS, ChunkyStatus, final_render, render_chunky, validate_exposure
from .geometry import VoxelPatch, box_bounds
from .prefab import Assembler, Prefab, patch_from_voxels
from .renderer import Light, Renderer, asset_turntable, camera_suite
from .terrain import Channel, ContourBench, TerrainField, Terrace
from .world_store import LayerStore
from lab.mega_runtime import AUDIT, IsolatedServer, is_audit_path, lab_config, new_run, peak_mib

PRIMITIVES = {name: getattr(grammar, name) for name in (
    'arch_vault', 'recessed_window', 'arcade_colonnade', 'spire_tower', 'rotunda_dome',
    'pitched_roof', 'grounded_stairway', 'foliage_cluster', 'waterfall', 'columned_portico',
    'bracket_balcony', 'gothic_parapet', 'ceremonial_arch', 'royal_dome', 'court_complex', 'water_court', 'garden_pergola', 'arcade_hall')}
_NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}')


def _name(name):
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError('Use 1 to 64 letters, digits, underscores or hyphens')
    return name


def _texture_jar():
    jar = Path(__file__).resolve().parents[1] / 'mcserver/lab/minecraft/versions/26.3/26.3.jar'
    return jar if jar.is_file() else None


def _bounds(bounds):
    bounds = box_bounds(bounds)
    if bounds[1] < MIN_Y or bounds[4] > MAX_Y:
        raise ValueError('Site bounds must fit Minecraft 26.3 height -64..2031')
    return bounds


def _inside(inner, outer):
    return all(outer[i] <= inner[i] <= inner[i + 3] <= outer[i + 3] for i in range(3))


def _json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    worldfiles.atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _folder(world_id):
    path = (AUDIT / _name(world_id)).resolve()
    if not is_audit_path(path, root=AUDIT, direct=True) or not (path / 'site.json').is_file():
        raise ValueError(f'Unknown megabuild world {world_id!r}')
    return path


def _world(folder):
    return folder / 'server' / 'world'


def _store(folder):
    return LayerStore(AnvilWorld(_world(folder)), folder / 'layers.sqlite3')


def _terrain(spec):
    if not isinstance(spec, dict):
        raise ValueError('Terrain requires a parameter object')
    options = dict(spec)
    options['bounds'] = _bounds(options['bounds'])
    options['terraces'] = [Terrace(**item) for item in options.get('terraces', ())]
    options['channels'] = [Channel(**item) for item in options.get('channels', ())]
    options['benches'] = [ContourBench(**item) for item in options.get('benches', ())]
    # These coordinates are first used by the streamed section generator.
    coordinates = [v for entry in (*options['terraces'], *options['benches']) for v in (entry.x, entry.z)]
    coordinates.extend(v for channel in options['channels'] for point in channel.path for v in point)
    if not all(isinstance(v, (int, float)) for v in coordinates):
        raise ValueError('Terrain coordinates must be numeric')
    return TerrainField(**options)


def _site_terrain(site, *, replacing=None):
    if 'terrain_layers' in site:
        fields = [_terrain(spec) for name, spec in site['terrain_layers'].items() if name != replacing]
        if site.get('base_terrain') is not None:
            fields.append(_terrain(site['base_terrain']))
        return effective_terrain(fields)
    return _terrain(site['terrain']) if site.get('terrain') is not None else None


def _part(spec):
    if not isinstance(spec, dict):
        raise ValueError('Primitive specification must be an object')
    if 'voxels' in spec:
        if 'primitive' in spec:
            raise ValueError('Each piece must specify either a primitive or voxels')
        return patch_from_voxels(spec['voxels'])
    kind = spec.get('primitive')
    options = dict(spec.get('params', {}))
    if kind not in PRIMITIVES or set(options) & {'terrain', 'palette'}:
        raise ValueError(f'Unsupported primitive or internal parameter {kind!r}')
    if isinstance(options.get('materials'), dict):
        options['materials'] = grammar.Masonry(**options['materials'])
    if isinstance(options.get('materials'), str):
        if options['materials'] not in grammar.MASONRY_PRESETS:
            raise ValueError('Unknown masonry preset')
        options['materials'] = grammar.MASONRY_PRESETS[options['materials']]
    try:
        return PRIMITIVES[kind](**options)
    except TypeError as exc:
        raise ValueError(f'Invalid parameters for {kind}: {exc}') from exc


class MegaBuild:
    def __init__(self):
        self.cached = None

    def init(self, name, bounds):
        bounds = _bounds(bounds)
        run = new_run(_name(name)[:28])
        server = IsolatedServer(run)
        server.prepare()
        with server.running():
            pass
        meta = nbt.load_file(server.world / 'level.dat')[1]['Data']
        if meta.get('DataVersion') != DATA_VERSION or 'file/lab-height' not in meta['DataPacks']['Enabled']:
            raise ValueError('Native 26.3 high-world creation failed')
        _json(run / 'site.json', {'bounds': bounds, 'features': {}, 'terrain': None, 'revisions': {}})
        revision = _store(run).commit()['world_revision']
        return {'world_id': run.name, 'bounds': bounds, 'world': str(server.world), 'run': str(run),
                'data_version': DATA_VERSION, 'world_revision': revision}

    def save_prefab(self, world_id, name, recipe, anchor=None, ports=None):
        folder = _folder(world_id)
        if isinstance(recipe, dict):
            patch = _part(recipe)
        elif isinstance(recipe, list) and recipe:
            combined = Assembler()
            for piece in recipe:
                part = Prefab(_part(piece), tuple(piece.get('anchor', (0, 0, 0))))
                old_supports = len(combined.patch.features)
                combined.place(part, piece.get('at', (0, 0, 0)), turns=piece.get('turns', 0),
                               mirror=piece.get('mirror'), strategy=piece.get('strategy', 'carve_air'), grounded=False)
                # Individual features remain auditable after assembly; inferred feet belong to the result.
                for item in combined.patch.features[old_supports:]:
                    item.setdefault('name', piece.get('name', piece.get('primitive', 'custom_voxels')))
            patch = combined.patch
        else:
            raise ValueError('Prefab recipe must contain one or more architectural primitives')
        prefab = Prefab(patch, tuple(anchor or (0, 0, 0)), ports or {})
        files = prefab.save(folder / 'prefabs', _name(name))
        return {'name': name, 'bounds': patch.bounds(solid=True), 'verified': False, 'files': list(map(str, files))}

    def inspect_prefab(self, world_id, name, *, accept=False, size=360):
        folder = _folder(world_id)
        directory = folder / 'prefabs'
        prefab = Prefab.load(directory, _name(name))
        bounds = prefab.patch.bounds(solid=True)
        if bounds is None:
            raise ValueError('Cannot inspect an empty prefab')
        report = audit(prefab.patch, bounds, facade_span=None, support_y=bounds[1])
        if accept:
            path = folder / 'prefab-renders' / f'{name}.png'
            if not path.is_file() or not report['passed']:
                raise ValueError('Accept only after inspecting a saved turntable with a passing geometry audit')
            _, manifest = Prefab.paths(directory, name)
            record = _read(manifest)
            record.update(verified=True, renders=[str(path)])
            _json(manifest, record)
        else:
            if not isinstance(size, int) or not 160 <= size <= 900:
                raise ValueError('Turntable tile size must be 160–900 pixels')
            path = folder / 'prefab-renders' / f'{name}.png'
            path.parent.mkdir(exist_ok=True)
            picture = asset_turntable(Renderer(prefab.patch, bounds, client_jar=_texture_jar()), size=size)
            picture.save(path)
        return {'name': name, 'verified': accept or prefab.verified, 'audit': report, 'image': str(path)}, path

    def list_prefabs(self, world_id):
        directory = _folder(world_id) / 'prefabs'
        return [{k: record[k] for k in ('name', 'bounds', 'anchor', 'ports', 'verified', 'renders')}
                for manifest in sorted(directory.glob('*.json')) for record in (_read(manifest),)
                if (directory / f"{record['name']}.mbprefab.npz").is_file()]

    def calibrate_wireframe(self, world_id, spec, *, world_anchors=None, holdouts=None, name='wireframe'):
        folder = _folder(world_id)
        path = folder / 'renders' / f'{_name(name)}.png'
        store = _store(folder)
        with store.reading() as db:
            revision = store.check_published()
            nodes = scene.nodes(db)

        def view(options):
            if not isinstance(options, dict):
                raise ValueError('Expected a calibration spec with projection, camera and viewport')
            if options.get('world_revision') not in (None, revision):
                raise ValueError('Calibration world_revision differs from published scene')
            return wireframe.CalibrationSpec(**dict(options, world_revision=revision))

        main = view(spec)
        sides = {key: view(options) for key, options in (holdouts or {}).items()}
        report = wireframe.evaluate_views(main, sides, world_anchors or {})
        segments = [wireframe.Segment(n['land_use'] or n['kind'], a, b)
                    for n in nodes for a, b in massing.extract_blockout_wireframe([n])]
        path.parent.mkdir(exist_ok=True)
        wireframe.render_wireframe_overlay(main, segments, world_anchors, output_path=path)
        return dict(report, image=str(path))

    def extract_part(self, world_id, node_id, *, halo=5, road_surfaces=None):
        return part_kit.extract_part(_store(_folder(world_id)), node_id, halo=halo,
                                     road_surfaces=road_surfaces).to_dict()

    def trial_fit_part(self, world_id, kit, *, voxels=None, foundation=None):
        return self.assemble_part(world_id, kit, voxels=voxels, foundation=foundation, dry_run=True)

    def assemble_part(self, world_id, kit, *, voxels=None, foundation=None, dry_run=True):
        result = part_kit.fit_from_dict(_store(_folder(world_id)), kit, voxels,
                                        foundation=foundation, dry_run=dry_run)
        if 'layer_version' in result:
            self.cached = None
        return result

    def scene(self, world_id, op, *, node=None, id=None, kind=None, layer=None, bbox=None, voxels=None,
              road_surfaces=None, spec=None, world_anchors=None, holdouts=None, name='wireframe', halo=5,
              kit=None, foundation=None, dry_run=True):
        if op == 'calibrate_wireframe':
            return self.calibrate_wireframe(world_id, spec, world_anchors=world_anchors, holdouts=holdouts, name=name)
        if op == 'extract_part':
            return self.extract_part(world_id, id, halo=halo, road_surfaces=road_surfaces)
        if op == 'trial_fit_part':
            return self.trial_fit_part(world_id, kit, voxels=voxels, foundation=foundation)
        if op == 'assemble_part':
            return self.assemble_part(world_id, kit, voxels=voxels, foundation=foundation, dry_run=dry_run)
        if op == 'roadway_airspace':
            return self.probe(world_id, op, road_surfaces=road_surfaces, node=node, voxels=voxels)
        if op == 'endpoint_reachability':
            return self.probe(world_id, op, bounds=bbox, road_surfaces=road_surfaces)
        folder = _folder(world_id)
        store = _store(folder)
        if op in ('list', 'check_overlaps'):
            with store.reading() as db:
                if op == 'list':
                    return {'nodes': scene.nodes(db, kind, layer, bbox)}
                if voxels is not None and not layer:
                    raise ValueError('Overlap preview requires a candidate layer')
                candidate = (layer, patch_from_voxels(voxels)) if voxels is not None else None
                return scene.conflicts(db, candidate=candidate)
        if op not in ('upsert', 'remove'):
            raise ValueError('Unknown scene operation')
        if op == 'upsert':
            layer = node['layer']
        elif layer is None:
            with store.reading() as db:
                matches = [n for n in scene.nodes(db) if n['id'] == id]
            if not matches:
                raise ValueError(f'Unknown scene node {id!r}')
            layer = matches[0]['layer']
        return store.commit_site(
            folder / 'site.json',
            _json,
            name=layer,
            sections=None,
            palette=None,
            terrain=None,
            features=None,
            rollback=None,
            scene_edit=(op, node if op == 'upsert' else id),
        )

    def probe(self, world_id, op, **options):
        folder = _folder(world_id)
        store = _store(folder)
        with store.reading() as db:
            return inspect.Probe(store.world.world, db, _read(folder / 'site.json')['bounds']).query(
                op, options
            )

    def layer_commit(self, world_id, *, layer=None, terrain=None, placements=None, features=None, rollback=None, drop=False, nodes=None, blockout=None):
        primary = [value is not None for value in (terrain, placements, rollback)]
        if blockout is not None:
            if nodes is not None or not isinstance(blockout, list):
                raise ValueError('Blockout accepts a list of scene node envelopes')
            layer = layer or '05_blockout'
        primary.extend((drop, blockout is not None))
        if drop and features is not None:
            raise ValueError('Cannot set features when dropping a layer')
        if sum(primary) > 1 or (any(primary) and layer is None):
            raise ValueError('Terrain, placements and rollback each require a layer and are mutually exclusive')
        if layer is not None:
            _name(layer)
        if features is not None and (layer is None or not isinstance(features, list)):
            raise ValueError('Registered features require a named layer and a list')
        if rollback is not None and (type(rollback) is not int or not 0 < rollback < 2**63):
            raise ValueError('Rollback requires a positive integer layer version')
        if placements is not None and not isinstance(placements, list):
            raise ValueError('Placements must be a list')
        # Reject non-JSON metadata before a generator or a rollback can stage any changes.
        try:
            json.dumps((features, terrain), ensure_ascii=False, allow_nan=False).encode('utf-8')
        except (TypeError, ValueError) as exc:
            raise ValueError('Features and terrain must be JSON serializable') from exc
        folder = _folder(world_id)
        site_path = folder / 'site.json'
        site = _read(site_path)
        bounds = tuple(site['bounds'])
        store = _store(folder)
        sections = palette = None
        if blockout is not None:
            patch, nodes = massing.build(blockout, bounds, layer)
            sections, palette = patch, patch.palette
        elif terrain is not None:
            land = _terrain(terrain)
            if not _inside(land.bounds, bounds):
                raise ValueError('Terrain bounds are outside the declared site')
            palette = Palette()
            sections = land.sections(palette)
        elif placements is not None:
            assembler = Assembler(_site_terrain(site, replacing=layer))
            for spec in placements:
                asset = Prefab.load(folder / 'prefabs', _name(spec['name']))
                if not asset.verified:
                    raise ValueError(f"Review and accept prefab {spec['name']} before site placement")
                options = {key: spec[key] for key in ('turns', 'mirror', 'palette_swap', 'strategy', 'grounded', 'cut')
                           if key in spec}
                ports = assembler.place(asset, spec['at'], **options)
                if 'node' in spec:
                    if nodes is None:
                        nodes = []
                    record = dict(spec['node'])
                    node_ports = dict(record.get('ports', {}))
                    for key, xyz in ports.items():
                        node_ports[key] = {**node_ports.get(key, {}), 'xyz': xyz}
                    record['ports'] = node_ports
                    nodes = [*nodes, record]
            for patch in (assembler.patch, assembler.foundations):
                if (occupied := patch.bounds()) is not None and not _inside(occupied, bounds):
                    raise ValueError('Assembly would edit outside the declared site')
            combined = assembler.foundations
            for part in assembler.patch:
                combined.write((part.cx * 16, part.sy * 16, part.cz * 16), part.ids, 'carve_air')
            sections, palette = combined, assembler.patch.palette
            if features is None:
                features = assembler.patch.features
        elif rollback is not None:
            store.check_version(layer, rollback)
        self.cached = None
        started = time.perf_counter()
        result = store.commit_site(site_path, _json, name=layer, sections=sections, palette=palette,
                                   terrain=terrain, features=features, rollback=rollback, drop=drop, nodes=nodes)
        return {**result, 'commit_seconds': round(time.perf_counter() - started, 3)}

    def audit(self, world_id, *, intents=(), facade_span=28, support_y=None, layer_pairs=(), walk_mask=(), headroom=4,
              road_surfaces=None, search_bounds=None, land_use_masks=None, visibility_targets=(),
              min_cavity_depth=6, min_overhang_area=64, max_overhang_warnings=30):
        folder = _folder(world_id)
        started = time.perf_counter()
        store = _store(folder)
        with store.reading() as db:
            revision = store.check_published()
            site = _read(folder / 'site.json')
            probe = inspect.Probe(_world(folder), db, site['bounds'])
            result = audit(
                _world(folder),
                site['bounds'],
                visibility_reports=[probe.inspect_view_target(**target) for target in visibility_targets],
                road_surfaces=road_surfaces, search_bounds=search_bounds, land_use_masks=land_use_masks,
                site=site['bounds'],
                terrain=_site_terrain(site),
                support_y=support_y,
                nodes=scene.nodes(db),
                walk_mask=walk_mask,
                headroom=headroom,
                overlaps=scene.conflicts(db, layer_pairs=layer_pairs)['events'],
                intents=intents,
                facade_span=facade_span,
                min_cavity_depth=min_cavity_depth,
                min_overhang_area=min_overhang_area,
                max_overhang_warnings=max_overhang_warnings,
                features=[entry for group in site.get('features', {}).values() for entry in group],
            )
        result['site_digest'] = sha256(json.dumps(site, sort_keys=True).encode()).hexdigest()
        result['world_revision'] = revision
        path = folder / 'audit.json'
        result.update(seconds=round(time.perf_counter() - started, 3), report=str(path), peak_mib=round(peak_mib(), 2))
        _json(path, result)
        return result

    def render(
        self,
        world_id,
        *,
        name,
        view='perspective',
        bounds=None,
        camera=None,
        width=None,
        height=None,
        quality='draft',
        use_chunky=False,
        spp=24,
        sun=None,
        exposure=DEFAULT_EXPOSURE,
        mode='material',
        slice_at=None,
        slab_thickness=1,
        revision=None,
        auto_frame=False,
        frame_target=None,
        azimuth=135,
        elevation=24,
        margin=0.12,
        validate_camera=True,
        camera_mode=None,
        candidates=None,
    ):
        folder = _folder(world_id)
        name = _name(name)
        width = (480 if quality == 'preview' else 1600) if width is None else width
        height = (270 if quality == 'preview' else 900) if height is None else height
        if quality not in ('draft', 'final', 'preview'):
            raise ValueError('Quality must be draft, preview or final')
        if any(type(n) is not int or not 1 <= n <= 4096 for n in (width, height)):
            raise ValueError('Requested render dimensions must be between 1 and 4096')
        if not isinstance(spp, int) or not 1 <= spp <= 128:
            raise ValueError('Chunky sample count must be an integer from 1 to 128')
        exposure = validate_exposure(exposure)
        declared = tuple(_read(folder / 'site.json')['bounds'])
        box = _bounds(bounds) if bounds is not None else declared
        if not _inside(box, declared):
            raise ValueError('Render bounds must be within the declared site')
        options = dict(sun or {})
        if quality == 'preview':
            options.update(shadows=False, ambient_occlusion=False)
        light = Light(**options)
        start = time.perf_counter()
        world = _world(folder)
        store = _store(folder)
        with store.reading() as db:
            published = store.check_published()
            key = (world_id, box, light, published)
            nodes = scene.nodes(db)
            ranked = None
            target = None
            envelope = None
            if frame_target is not None:
                target = views.target_bounds(frame_target, nodes)
                if _inside(target, box):
                    envelope = views.occupied_envelope(world, target)
            elif view == 'perspective' or auto_frame:
                envelope = views.occupied_envelope(world, box)
                if envelope is not None:
                    lo = envelope.min(axis=0).astype(int)
                    hi = envelope.max(axis=0).astype(int) - 1
                    target = [*lo.tolist(), *hi.tolist()]
            if candidates is not None:
                probe = inspect.Probe(world, db, declared)
                ranked = probe.rank_camera_candidates(frame_target or box, candidates, viewport=(width, height),
                                                      camera_mode=camera_mode or 'free_camera')
                if not ranked or not ranked[0]['valid']:
                    raise ValueError('No valid camera candidate')
                camera = ranked[0]['camera']
            elif frame_target is not None or auto_frame:
                if target is not None and not _inside(target, box):
                    raise ValueError('Frame target outside render bounds')
                camera = views.auto_frame(target or box, width, height, azimuth, elevation, margin,
                                          (camera or {}).get('fov', 50), points=envelope)
            camera = camera or camera_suite(box)['southeast']
            if camera_mode is not None and ranked is None:
                camera = dict(camera, camera_mode=camera_mode)
            if view == 'perspective' and validate_camera:
                views.validate_camera(inspect.Probe(world,db,declared), camera,width,height)
            if view == 'perspective':
                warning = views.check_framing(camera, (width, height), target,
                                              frame_target if isinstance(frame_target, str) else None,
                                              points=envelope)
                if warning and frame_target is not None and envelope is None and views.occupied_bounds(world, box, fallback_to_box=False) is None:
                    warning = None
            locked = None
            if published and view == 'perspective':
                locked = views.lock_camera(camera, (width, height), published)
            ssaa = 2 if quality == 'final' else 1
            info = {'engine': 'megabuild', 'ssaa': ssaa, 'chunky': None}
            chunky = None
            if view == 'perspective' and quality == 'final' and use_chunky:
                self.cached = None
                out = folder / 'chunky' / f'{name}-{time.time_ns()}'
                try:
                    lab = lab_config()
                    java, client_jar = lab.java, lab.CLIENT_JAR
                except JAVA_DISCOVERY_ERRORS as exc:
                    chunky = ChunkyStatus(False, f'Java unavailable: {exc}')
                else:
                    chunky = render_chunky(world, box, camera, out, java=java, client_jar=client_jar,
                                           width=width, height=height, spp=spp, light=light, exposure=exposure)
            index_start = time.perf_counter()
            if view.startswith('section_') or mode != 'material':
                index_seconds = 0
                previous_audit = folder / 'audit.json'
                findings = _read(previous_audit) if mode == 'semantic' and previous_audit.is_file() else {}
                overlay = ()
                if findings.get('world_revision') == published and findings:
                    site_digest = sha256(
                        json.dumps(_read(folder / 'site.json'), sort_keys=True).encode()
                    ).hexdigest()
                    if findings.get('site_digest') == site_digest:
                        overlay = findings['errors']
                picture = views.diagnostic(
                    world,
                    db,
                    nodes,
                    box,
                    view,
                    mode,
                    (width, height),
                    slice_at,
                    slab_thickness,
                    revision,
                    overlay,
                )
            elif chunky is not None and chunky.enabled:
                index_seconds = 0
                picture, info = final_render(None, camera, width=width, height=height, chunky=chunky)
            else:
                cached = self.cached
                if cached is None or cached[0] != key:
                    renderer = Renderer(world, box, client_jar=_texture_jar(), light=light)
                    self.cached = key, renderer
                else:
                    renderer = cached[1]
                index_seconds = time.perf_counter() - index_start
                elevation_view = 'top' if view == 'plan' else view
                if quality=='preview':
                    picture, info['sample_pixels'] = renderer.preview(elevation_view, camera, width=width, height=height)
                elif view == 'perspective' and quality == 'final':
                    picture, info = final_render(renderer, camera, width=width, height=height, chunky=chunky)
                elif view == 'perspective':
                    picture = renderer.perspective(camera, width=width, height=height)
                else:
                    picture = renderer.elevation(elevation_view, width=width, height=height, ssaa=ssaa)
        path = folder / 'renders' / f'{name}.png'
        path.parent.mkdir(exist_ok=True)
        buffer = io.BytesIO()
        picture.save(buffer, 'PNG')
        worldfiles.atomic_write(path, buffer.getvalue())
        report = {**info, 'image': str(path), 'view': view, 'bounds': box, 'pixels': picture.size, 'mode': mode, 'world_revision': published,
                  'index_seconds': round(index_seconds, 3), 'seconds': round(time.perf_counter() - start, 3),
                  'peak_mib': round(peak_mib(), 2)}
        if view == 'perspective':
            report['camera'] = camera
            report['framing_warning'] = warning
            if locked:
                report['locked_camera'] = locked
            if ranked is not None:
                report['candidates'] = ranked
        if info['engine'] == 'chunky':
            report['exposure'] = exposure
        _json(path.with_suffix('.json'), report)
        return report, path

    def export_mesh(self, world_id, name, *, bounds=None, node=None):
        folder = _folder(world_id)
        store = _store(folder)
        with store.reading() as db:
            declared = _read(folder / 'site.json')['bounds']
            if node is not None:
                if bounds is not None:
                    raise ValueError('Choose a node or a bounding box')
                targets = [n['bbox'] for n in scene.nodes(db) if n['id'] == node]
                if not targets:
                    raise ValueError(f'Unknown mesh target {node!r}')
                bounds = targets[0]
            box = _bounds(bounds if bounds is not None else declared)
            if not _inside(box, declared):
                raise ValueError('Mesh bounds outside site')
            return mesh_export.export(store.world.world, box, folder / 'exports', _name(name))

    def finalize(self, world_id, export_name, *, spawn=None, checks=()):
        lab = lab_config()
        folder = _folder(world_id)
        site = _read(folder / 'site.json')
        output = folder / 'exports' / _name(export_name)
        if output.exists():
            raise FileExistsError(output)
        if spawn is not None:
            spawn = tuple(spawn)
            if (len(spawn) != 3 or any(type(axis) is not int for axis in spawn)
                    or not _inside((*spawn, *spawn), site['bounds'])):
                raise ValueError('Spawn requires three coordinates within the site')
        from .verify import verify

        samples = defaultdict(dict)
        if not isinstance(checks, (list, tuple)) or len(checks) > 2_000:
            raise ValueError('Use up to 2000 native readback checks')
        for check in checks:
            position = tuple(check['xyz'])
            if len(position) != 3 or any(type(axis) is not int for axis in position):
                raise ValueError('Readback checks require integer XYZ coordinates')
            if not _inside((*position, *position), site['bounds']):
                raise ValueError('Readback point is outside the site')
            samples[position[0] >> 4, position[2] >> 4][position] = canonical_state(check['state'])
        with worldfiles.instance_lock(_world(folder).parent):
            runtime = IsolatedServer(folder, existing=True)
            _store(folder).check_published()
            if output.exists():
                raise FileExistsError(output)
            if spawn is not None:
                runtime.set_spawn(spawn)
            start = time.perf_counter()
            with runtime.running() as connection:
                cold = time.perf_counter()
                outcomes = verify(connection, samples)
            errors, lines = runtime.log_errors()
            good = sum(result['matched'] for result in outcomes)
            report = {
                'version': lab.VERSION,
                'data_version': DATA_VERSION,
                'cold_start_seconds': round(cold - start, 3),
                'validation_seconds': round(time.perf_counter() - start, 3),
                'samples': len(outcomes),
                'matches': good,
                'game_port': runtime.game_port,
                'rcon_port': runtime.rcon_port,
                'type_matches': sum(row['type_match'] for row in outcomes),
                'state_matches': sum(row['state_match'] is True for row in outcomes),
                'state_samples': sum(row['state_match'] is not None for row in outcomes),
                'log_error_count': errors,
                'log_error_first_lines': lines,
            }
            _json(folder / 'finalize-samples.json', outcomes)
            _json(folder / 'finalize-report.json', report)
            if errors or good != len(outcomes):
                raise ValueError('Native cold verification failed. See finalize-report.json and finalize-samples.json.')
            self.cached = None
            output.parent.mkdir(exist_ok=True)
            export_copy(runtime.world, output)
        report['export'] = str(output)
        _json(folder / 'finalize-report.json', report)
        return report


def export_copy(world, output):
    from tempfile import TemporaryDirectory
    from .anvil import mc

    with TemporaryDirectory(dir=output.parent, prefix='.staging-') as temporary:
        stage = Path(temporary) / 'world'
        worldfiles.copy_world(world, stage)
        mc._checked_level(stage)
        if output.exists():
            raise FileExistsError(output)
        stage.rename(output)


def main():
    from mcp_minecraft import mcp_server as rpc

    rpc.TOOLS.clear()
    rpc.SERVER_INFO = {'name': 'megabuild', 'version': '1.0.0'}
    rpc.INSTRUCTIONS = (
        'Minecraft 26.3 offline V3.0 construction workbench. Read docs/MEGABUILD-HANDOFF.md first: '
        'stage parametric blockouts and calibrate perspective/ortho wireframes, register road airspace, '
        'functional endpoints and shared column owners, extract integer-translated part kits with read-only halos, '
        'dry-run trial_fit_part before single-part delta assembly, inspect with player_eye cameras and pixel rays, '
        'audit geometry/airspace/reachability/multi-mask land use, then render and cold-export an isolated world.'
    )
    app = MegaBuild()
    obj, string, integer = {'type': 'object'}, {'type': 'string'}, {'type': 'integer'}
    boolean = {'type': 'boolean'}
    array = {'type': 'array'}
    bounds = {'type': 'array', 'items': integer, 'minItems': 6, 'maxItems': 6}
    world = {'world_id': string}
    calibration = {
        'type': 'object', 'required': ['projection', 'camera', 'viewport'],
        'properties': {
            'projection': {'enum': ['perspective', 'ortho']}, 'camera': obj,
            'viewport': {**array, 'items': integer, 'minItems': 2, 'maxItems': 2},
            'ortho_width': {'type': ['number', 'null']}, 'anchors': obj, 'known_spans': obj,
            'depth_intervals': obj, 'reference_image_path': {'type': ['string', 'null']},
            'world_revision': {'type': ['string', 'null']},
        },
    }

    def register(name, label, fn, fields, required, image=False):
        def call(**kwargs):
            try:
                data = fn(**kwargs)
            except (KeyError, TypeError, RuntimeError) as exc:
                raise rpc.ToolError(str(exc)) from exc
            if image:
                report, file = data
                content = {'type': 'image', 'mimeType': 'image/png',
                           'data': base64.b64encode(file.read_bytes()).decode('ascii')}
                return [*rpc.text(report), content]
            return rpc.text(data)
        rpc.tool(name, label, fields, required)(call)

    register('mega_world_init', 'Create an isolated high-world worksite and empty layer store.', app.init,
             {'name': string, 'bounds': bounds}, ('name', 'bounds'))
    register('mega_prefab_save', 'Create a sparse asset from architectural primitives or declarative voxel geometry.',
             app.save_prefab, {**world, 'name': string, 'recipe': {'oneOf': [obj, array]}, 'anchor': array,
                               'ports': obj}, ('world_id', 'name', 'recipe'))
    register('mega_prefab_inspect', 'Audit and render a four-angle asset turntable. Accept after reviewing it.',
             app.inspect_prefab, {**world, 'name': string, 'accept': boolean, 'size': integer},
             ('world_id', 'name'), image=True)
    register('mega_prefab_list', 'List the site asset library and verification status.', app.list_prefabs,
             world, ('world_id',))
    register(
        'mega_layer_commit',
        'Compose staged layers into atomic Minecraft 26.3 region updates.',
        app.layer_commit,
        {
            **world,
            'layer': string,
            'terrain': obj,
            'placements': array,
            'features': array,
            'rollback': integer,
            'drop': boolean,
            'nodes': array,
            'blockout': array,
        },
        ('world_id',),
    )
    register(
        'mega_scene',
        'List or edit scene nodes, check overlaps, preview roadway_airspace or query endpoint_reachability. '
        'Use calibrate_wireframe with a view spec, extract_part with a node id, then trial_fit_part or '
        'assemble_part with the returned kit and optional local voxels. Assembly defaults to dry_run.',
        app.scene,
        {
            **world,
            'op': string,
            'node': obj,
            'id': string,
            'kind': string,
            'layer': string,
            'bbox': bounds,
            'voxels': obj,
            'road_surfaces': obj,
            'spec': calibration,
            'world_anchors': {'type': ['object', 'null'], 'description': 'Landmark ID to world XYZ.'},
            'holdouts': {**obj, 'additionalProperties': calibration},
            'name': {**string, 'description': 'Base name for the overlay PNG.'},
            'halo': {**integer, 'minimum': 0, 'default': 5},
            'kit': {**obj, 'description': 'PartKit returned by extract_part.'},
            'foundation': string,
            'dry_run': {**boolean, 'default': True},
        },
        ('world_id', 'op'),
    )
    register(
        'mega_probe',
        'Inspect geometry and layer writes. Operations include roadway_airspace, endpoint_reachability, '
        'validate_camera, rank_camera_candidates, inspect_view_target and inspect_pixel.',
        app.probe,
        {
            **world,
            'op': string,
            'x': integer,
            'z': integer,
            'y0': integer,
            'y1': integer,
            'xyz': array,
            'bounds': bounds,
            'eye': array,
            'target': {'oneOf': [string, array]},
            'camera': obj,
            'camera_mode': string,
            'viewport': array,
            'candidates': array,
            'world_revision': string,
            'fov': {'type': 'number'},
            'pixel': array,
            'road_direction': {'oneOf': [string, array]},
            'include_instance_map': boolean,
            'component_ratios': obj,
            'voxels': obj,
            'node': obj,
            'road_surfaces': obj,
            'stride': integer,
            'max_distance': {'type': 'number'},
            'stop_at_target': boolean,
        },
        ('world_id', 'op'),
    )
    register(
        'mega_audit',
        'Find world bounds defects, unsupported geometry and obstructed openings.',
        app.audit,
        {
            **world,
            'intents': array,
            'facade_span': integer,
            'min_cavity_depth': {**integer, 'minimum': 1},
            'min_overhang_area': {**integer, 'minimum': 1},
            'max_overhang_warnings': {**integer, 'minimum': 0},
            'support_y': integer,
            'layer_pairs': array,
            'walk_mask': array,
            'headroom': integer,
            'road_surfaces': obj,
            'search_bounds': bounds,
            'land_use_masks': {**obj, 'description': 'Optional site, walled and named wards masks. Each mask '
                              'accepts inclusive [x0,z0,x1,z1] or an object with cells of [x,z]. '
                              'Pass {} to measure the entire site.'},
            'visibility_targets': {**array, 'description': 'Targets to measure, each with a locked camera '
                                   'and target (node ID or XYZ bounds).'},
        },
        ('world_id',),
    )
    register(
        'mega_render',
        'Render a saved scene in warm sun and cool shade. Final mode supports 2× or Chunky.',
        app.render,
        {
            **world,
            'name': string,
            'view': string,
            'bounds': bounds,
            'camera': obj,
            'width': integer,
            'height': integer,
            'quality': string,
            'use_chunky': boolean,
            'mode': string,
            'slice_at': integer,
            'slab_thickness': integer,
            'revision': string,
            'frame_target': {'oneOf': [string, bounds]},
            'azimuth': {'type': 'number'},
            'elevation': {'type': 'number'},
            'margin': {'type': 'number'},
            'auto_frame': boolean,
            'validate_camera': boolean,
            'camera_mode': string,
            'candidates': array,
            'spp': integer,
            'sun': obj,
            'exposure': {'type': 'number', 'exclusiveMinimum': 0},
        },
        ('world_id', 'name'),
        image=True,
    )
    register(
        'mega_export_mesh',
        'Export exposed voxel faces to a greedy-meshed OBJ and material library.',
        app.export_mesh,
        {**world, 'name': string, 'bounds': bounds, 'node': string},
        ('world_id', 'name'),
    )
    register('mega_world_finalize', 'Cold-boot a saved worksite, check blocks and export the playable world.',
             app.finalize, {**world, 'export_name': string, 'spawn': array, 'checks': array}, ('world_id', 'export_name'))
    rpc.main()


if __name__ == '__main__':
    main()
