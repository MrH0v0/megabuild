"""Sparse prefab assets, lossless state transforms and terrain-aware assembly."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import file_digest
import json
import math
from numbers import Integral
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import numpy as np

from .anvil import UNSET, Palette, SparseSection, block_y, canonical_state, worldfiles
from .geometry import VoxelPatch
from .terrain import ground_skirt

_DIRECTIONS = ('north', 'east', 'south', 'west')
_RAIL_CORNERS = {'north_east', 'north_west', 'south_east', 'south_west'}
_COORDINATE = re.compile(r's_(-?\d+)_(-?\d+)_(-?\d+)')


def _steps(turns, mirror):
    if not isinstance(turns, Integral) or mirror not in (None, 'x', 'z'):
        raise ValueError('Use integer quarter turns and an optional x or z mirror')
    return int(turns % 4)


@lru_cache(maxsize=32768)
def transform_state(state, turns=0, mirror=None):
    """Rotate clockwise looking down +Y, then reflect along the selected axis."""
    turns = _steps(turns, mirror)
    state = canonical_state(state)
    base, mark, suffix = state.partition('[')
    if not mark:
        return state
    properties = dict(entry.split('=') for entry in suffix[:-1].split(','))
    flip = {'x': {'east': 'west', 'west': 'east'}, 'z': {'north': 'south', 'south': 'north'}}.get(mirror, {})

    def direction(value):
        if value not in _DIRECTIONS:
            return value
        result = _DIRECTIONS[(_DIRECTIONS.index(value) + turns) % 4]
        return flip.get(result, result)

    transformed = {}
    for key, value in properties.items():
        dest = direction(key)
        if key in ('facing', 'direction', 'horizontal_facing', 'cardinal_direction', 'vertical_direction'):
            value = direction(value)
        elif key == 'axis' and turns % 2 and value in ('x', 'z'):
            value = {'x': 'z', 'z': 'x'}[value]
        elif key == 'rotation' and value.isdigit() and 0 <= int(value) < 16:
            index = (int(value) + 4 * turns) % 16
            if mirror is not None:
                index = ((8 if mirror == 'z' else 0) - index) % 16
            value = str(index)
        elif key == 'orientation':
            value = '_'.join(map(direction, value.split('_')))
        elif key == 'shape':
            if value.startswith('ascending_'):
                value = 'ascending_' + direction(value.removeprefix('ascending_'))
            elif value in ('north_south', 'east_west') and turns % 2:
                value = 'east_west' if value == 'north_south' else 'north_south'
            elif value in _RAIL_CORNERS:
                order = ('north', 'south', 'east', 'west')
                value = '_'.join(sorted(map(direction, value.split('_')), key=order.index))
            elif mirror is not None and value in ('inner_left', 'inner_right', 'outer_left', 'outer_right'):
                side = {'left': 'right', 'right': 'left'}
                curve, hand = value.split('_')
                value = f'{curve}_{side[hand]}'
        elif mirror is not None and (key in ('hinge', 'side_chain') or (key == 'type' and base.endswith('chest'))):
            value = {'left': 'right', 'right': 'left'}.get(value, value)
        transformed[dest] = value
    return base + '[' + ','.join(f'{key}={value}' for key, value in sorted(transformed.items())) + ']'


def _point(point, turns, mirror):
    """Transform the block center about the origin's grid planes."""
    x, y, z = point
    x, z = ((x, z), (-z - 1, x), (-x - 1, -z - 1), (z, -x - 1))[turns]
    if mirror == 'x':
        x = -x - 1
    elif mirror == 'z':
        z = -z - 1
    return int(x), int(y), int(z)


def _move_features(features, convert):
    for item in features:
        moved = dict(item)
        moved['cells'] = [convert(p) for p in item['cells']]
        if 'clearance_spans' in item:
            moved['clearance_spans'] = [(convert(a), convert(b)) for a, b in item['clearance_spans']]
        if 'treads' in item:
            moved['treads'] = [(convert(a), convert(b)) for a, b in item['treads']]
        if 'landings' in item:
            moved['landings'] = [convert(p) for p in item['landings']]
        yield moved


def _coordinates(value):
    if len(value) != 3 or not all(isinstance(v, Integral) for v in value):
        raise ValueError('Prefab coordinates must be three integers')
    return tuple(map(int, value))


def voxel_recipe(patch):
    """Serialize an offline producer's patch as safe, declarative voxel data."""
    sections = []
    for part in patch:
        ids = part.ids.ravel()
        starts = np.r_[0, np.flatnonzero(ids[1:] != ids[:-1]) + 1]
        lengths = np.diff(np.r_[starts, ids.size])
        runs = [(int(n), -1 if ids[i] == UNSET else int(ids[i])) for i, n in zip(starts, lengths)]
        sections.append({'section': (part.cx, part.sy, part.cz), 'runs': runs})
    return {'voxels': {'palette': patch.palette.states, 'sections': sections,
                       'supports': [(x, y, z) for (x, z), y in patch.supports.items()],
                       'features': patch.features}}


def patch_from_voxels(spec):
    if not isinstance(spec, dict) or not spec.keys() <= {'boxes', 'blocks', 'palette', 'sections',
                                                        'supports', 'features'}:
        raise ValueError('Voxel recipes accept boxes, blocks, palette, sections, supports and features')
    patch = VoxelPatch()
    palette = spec.get('palette', ())
    remap = [patch.palette.id(state) for state in palette]
    for record in spec.get('sections', ()):
        key = _coordinates(record['section'])
        if key in patch.sections:
            raise ValueError(f'Duplicate voxel section {key}')
        runs = record['runs']
        if (any(type(n) is not int or type(i) is not int or n <= 0 or not -1 <= i < len(remap)
                for n, i in runs) or sum(n for n, _ in runs) != 4096):
            raise ValueError('Expected 4096 cells per section using valid palette indices or -1')
        ids = np.repeat(np.array([UNSET if i == -1 else remap[i] for _, i in runs], np.uint16),
                        [n for n, _ in runs]).reshape((16, 16, 16))
        section = SparseSection(*key, ids)
        patch.sections[key] = section.ids
    for box in spec.get('boxes', ()):
        patch.paint(box['bounds'], box['state'])
    for x, y, z, state in spec.get('blocks', ()):
        patch.put(*_coordinates((x, y, z)), state)
    for point in spec.get('supports', ()):
        x, y, z = _coordinates(point)
        if patch.state(x, y, z) in (None, 'minecraft:air'):
            raise ValueError('Prefab support points must refer to solid voxels')
        patch.support(x, y, z)
    patch.features.extend(spec.get('features', ()))
    return patch


@dataclass(slots=True)
class Prefab:
    patch: VoxelPatch
    anchor: tuple = (0, 0, 0)
    ports: dict = field(default_factory=dict)
    verified: bool = False
    renders: tuple = ()

    def __post_init__(self):
        self.anchor = _coordinates(self.anchor)
        self.ports = {name: _coordinates(point) for name, point in self.ports.items()}
        self.renders = tuple(map(str, self.renders))
        if self.verified and not self.renders:
            raise ValueError('Verified prefabs require at least one inspected render')

    def transformed(self, turns=0, mirror=None):
        turns = _steps(turns, mirror)

        def convert(point):
            return _point(point, turns, mirror)

        result = VoxelPatch()
        remap = np.full(UNSET + 1, UNSET, np.uint16)
        for index, state in enumerate(self.patch.palette.states):
            remap[index] = result.palette.id(transform_state(state, turns, mirror))
        for part in self.patch:
            x, y, z = part.cx * 16, part.sy * 16, part.cz * 16
            lo = tuple(map(min, zip(convert((x, y, z)), convert((x + 15, y, z + 15)))))
            ids = np.rot90(part.ids, turns, axes=(0, 2))
            if mirror is not None:
                ids = np.flip(ids, 0 if mirror == 'x' else 2)
            result.sections[lo[0] >> 4, part.sy, lo[2] >> 4] = remap[ids]
        for (x, z), y in self.patch.supports.items():
            result.support(*convert((x, y, z)))
        result.features.extend(_move_features(self.patch.features, convert))
        return Prefab(result, convert(self.anchor), {name: convert(p) for name, p in self.ports.items()},
                      self.verified, self.renders)

    @staticmethod
    def paths(directory, name):
        name = worldfiles.leaf_name(name, 'Prefab name')
        directory = Path(directory)
        return directory / f'{name}.mbprefab.npz', directory / f'{name}.json'

    def save(self, directory, name):
        archive, manifest = self.paths(directory, name)
        archive.parent.mkdir(parents=True, exist_ok=True)
        if archive.exists() or manifest.exists():
            raise FileExistsError(f'Prefab {name!r} already exists')
        with TemporaryDirectory(dir=archive.parent, prefix='.mbprefab-') as directory:
            staging = Path(directory) / archive.name
            blocks = {f's_{p.cx}_{p.sy}_{p.cz}': p.ids for p in self.patch}
            np.savez_compressed(staging, **blocks)
            with staging.open('rb') as source:
                digest = file_digest(source, 'sha256').hexdigest()
            summary = {
                'format': 1, 'name': name, 'voxel_sha256': digest,
                'palette': self.patch.palette.states, 'anchor': self.anchor, 'ports': self.ports,
                'supports': [(x, y, z) for (x, z), y in sorted(self.patch.supports.items())],
                'features': self.patch.features, 'bounds': self.patch.bounds(solid=True),
                'verified': self.verified, 'renders': self.renders,
            }
            staging.rename(archive)
            try:
                worldfiles.atomic_write(manifest, (json.dumps(summary, ensure_ascii=False, indent=2) + '\n').encode())
            except BaseException:
                archive.unlink()
                raise
        return archive, manifest

    @classmethod
    def load(cls, directory, name):
        archive, manifest = cls.paths(directory, name)
        summary = json.loads(manifest.read_text(encoding='utf-8'))
        if summary['format'] != 1 or summary['name'] != name:
            raise ValueError('Unsupported prefab manifest')
        with archive.open('rb') as source:
            if file_digest(source, 'sha256').hexdigest() != summary['voxel_sha256']:
                raise ValueError('Prefab manifest does not match voxel archive')
        patch = VoxelPatch(Palette(summary['palette']))
        if patch.palette.states != summary['palette']:
            raise ValueError('Prefab archive references a noncanonical or duplicate state')
        with np.load(archive, allow_pickle=False) as blocks:
            for name in blocks.files:
                match = _COORDINATE.fullmatch(name)
                if match is None:
                    raise ValueError(f'Malformed prefab section key {name!r}')
                key = tuple(map(int, match.groups()))
                section = SparseSection(*key, blocks[name])
                used = section.ids[section.ids != UNSET]
                if used.size and int(used.max()) >= len(patch.palette):
                    raise ValueError('Prefab references an unknown block state')
                patch.sections[key] = section.ids
        for x, y, z in summary['supports']:
            patch.support(x, y, z)
        patch.features.extend(summary['features'])
        return cls(patch, summary['anchor'], summary['ports'], summary['verified'], summary['renders'])


class Assembler:
    """Attach sparse prefabs to named anchors and assemble their foundations."""

    def __init__(self, terrain=None, palette=None, protect_mask=None):
        self.protect_mask = protect_mask
        self.avoided_voxels = 0
        self.terrain = terrain
        self.patch = VoxelPatch(palette)
        self.foundations = VoxelPatch(self.patch.palette)

    @staticmethod
    def _offset(part, delta):
        return part.cx * 16 + delta[0], part.sy * 16 + delta[1], part.cz * 16 + delta[2]

    def _write(self, destination, origin, values, strategy):
        if self.protect_mask is not None:
            axes = tuple(slice(start, start + size) for start, size in zip(origin, values.shape))
            mask = (values != UNSET) & self.protect_mask(*np.ogrid[axes])
            self.avoided_voxels += int(mask.sum())
            values = np.where(mask, UNSET, values).astype(np.uint16, copy=False)
        destination.write(origin, values, strategy)

    def place_with_report(self, prefab, at, **options):
        before = self.avoided_voxels
        ports = self.place(prefab, at, **options)
        return dict(ports=ports, avoided_voxels=self.avoided_voxels - before)

    def cut_stairway(self, start, end, width, *, headroom=4, shoulder=2, materials=None, ceiling_clamp=None):
        from .grammar import WHITE, grounded_stairway
        from .terrain import cut_stair_clearance

        if self.terrain is None:
            raise ValueError('Stairway cuts require a terrain field')
        flight = grounded_stairway(
            start, end, width, materials=materials or WHITE, palette=self.patch.palette
        )
        for part in ground_skirt(flight, self.terrain):
            key = part.cx, part.sy, part.cz
            # An earlier deck or explicitly carved tunnel takes precedence over new fill.
            previous = self.patch.sections.get(key)
            ids = np.where(previous == UNSET, part.ids, UNSET) if previous is not None else part.ids
            flight.write(self._offset(part,(0,0,0)),ids,'keep_solid')
        cut_stair_clearance(
            flight,
            self.terrain,
            flight.features[0],
            headroom=headroom,
            shoulder=shoulder,
            retaining=(materials or WHITE).rib,
            existing=self.patch,
            ceiling_clamp=ceiling_clamp,
        )
        return self.place(Prefab(flight), (0, 0, 0), strategy='carve_air', grounded=False)

    def place(self, prefab, at, *, turns=0, mirror=None, palette_swap=None,
              strategy='overwrite', grounded=True, base_materials=('stone_bricks', 'andesite', 'cobblestone'),
              cut=None):
        if strategy not in ('overwrite', 'keep_solid', 'carve_air'):
            raise ValueError(f'Unknown patch conflict strategy {strategy!r}')
        x, y, z = at
        if y is None:
            land = self.terrain.ground_at(x, z) if self.terrain is not None else None
            if land is None:
                raise ValueError(f'No terrain at prefab anchor ({x}, {z})')
            y = land + 1
        at = _coordinates((x, y, z))
        if turns or mirror is not None:
            prefab = prefab.transformed(turns, mirror)
        if cut is not None and (self.terrain is None or not isinstance(cut, dict)
                                or not cut.keys() <= {'headroom', 'shoulder', 'retaining', 'ceiling_clamp'}
                                or not any(f['kind'] == 'stairs' and 'treads' in f for f in prefab.patch.features)):
            raise ValueError('Road cuts require terrain and a prefab with registered stair cross-sections')
        delta = tuple(a - b for a, b in zip(at, prefab.anchor))

        def move(point):
            return tuple(p + offset for p, offset in zip(point, delta))

        bounds = prefab.patch.bounds()
        if bounds is not None:
            block_y(bounds[1] + delta[1])
            block_y(bounds[4] + delta[1])
        if grounded and self.terrain is not None:
            supports = VoxelPatch(self.patch.palette)
            contacts = {(x + delta[0], z + delta[2]): y + delta[1]
                        for (x, z), y in prefab.patch.inferred_supports().items()}
            if prefab.patch.supports:
                supports.supports.update(contacts)
                layer = ground_skirt(supports, self.terrain, base_materials)
            else:
                layer = ground_skirt(supports, self.terrain, base_materials, contacts=contacts)
            for part in layer:
                self._write(self.foundations, self._offset(part,(0,0,0)), part.ids, 'keep_solid')

        replacements = {canonical_state(key): canonical_state(value) for key, value in (palette_swap or {}).items()}
        mapping = np.full(UNSET + 1, UNSET, np.uint16)
        for index, state in enumerate(prefab.patch.palette.states):
            mapping[index] = self.patch.palette.id(replacements.get(state, state))
        for part in prefab.patch:
            # At the height cap, section padding may lie outside the legal world after translation.
            active = part.ids != UNSET
            if not active.any():
                continue
            levels = np.flatnonzero(active.any(axis=(0, 2)))
            lx, ly, lz = self._offset(part, delta)
            first, last = int(levels[0]), int(levels[-1])
            values = mapping[part.ids[:, first : last + 1, :]]
            self._write(self.patch, (lx,ly+first,lz), values, strategy)
        features = list(_move_features(prefab.patch.features, move))
        if cut is not None:
            from .terrain import cut_stair_clearance

            for feature in features:
                if feature['kind'] == 'stairs':
                    excavation = VoxelPatch(self.patch.palette)
                    cut_stair_clearance(excavation, self.terrain, feature, existing=self.patch, **cut)
                    for part in excavation:
                        self._write(self.patch, self._offset(part,(0,0,0)), part.ids, 'carve_air')
        self.patch.features.extend(features)
        return {name: move(point) for name, point in prefab.ports.items()}

    def grid(self, prefab, start, *, columns, rows, spacing, **options):
        x, y, z = start
        dx, dz = spacing
        return [self.place(prefab, (x + i * dx, y, z + j * dz), **options)
                for j in range(rows) for i in range(columns)]

    def arc(self, prefab, center, *, radius, angles, count, face_inward=False, **options):
        x, y, z = center
        result = []
        for theta in np.radians(np.linspace(angles[0], angles[1], count)):
            turns = round((theta + math.pi / 2 + (math.pi if face_inward else 0)) / (math.pi / 2)) % 4
            result.append(self.place(prefab, (round(x + radius * math.cos(theta)), y,
                                              round(z + radius * math.sin(theta))), turns=turns, **options))
        return result

    def curve(self, prefab, points, *, spacing, **options):
        points = np.asarray(points, dtype=float)
        if points.ndim != 2 or points.shape[1] != 3 or len(points) < 2 or spacing <= 0:
            raise ValueError('Curve placement needs at least two XYZ points and positive spacing')
        segments = np.diff(points, axis=0)
        distances = np.linalg.norm(segments[:, (0, 2)], axis=1)
        if (distances == 0).any():
            raise ValueError('Adjacent curve points must differ horizontally')
        lengths = np.r_[0, np.cumsum(distances)]
        result = []
        for distance in np.arange(0, lengths[-1] + 1e-9, spacing):
            i = min(len(segments) - 1, int(np.searchsorted(lengths, distance, side='right') - 1))
            t = (distance - lengths[i]) / distances[i]
            turns = round(math.atan2(segments[i, 0], -segments[i, 2]) / (math.pi / 2)) % 4
            at = tuple(map(int, np.rint(points[i] + t * segments[i])))
            result.append(self.place(prefab, at, turns=turns, **options))
        return result
