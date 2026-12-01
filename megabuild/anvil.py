"""Sparse Minecraft 26.3 chunks and atomic, payload-preserving Anvil updates."""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from numbers import Integral
import os
import gzip
from pathlib import Path
import re
import struct
from tempfile import NamedTemporaryFile
import time
import zlib

import numpy as np

from mcp_minecraft import mc

nbt = mc.nbt
worldfiles = mc.worldfiles
DATA_VERSION = 5023
MIN_SECTION, MAX_SECTION = -4, 126
MIN_Y, MAX_Y = MIN_SECTION * 16, MAX_SECTION * 16 + 15
SECTION_COUNT = MAX_SECTION - MIN_SECTION + 1
SECTION_SHAPE = (16, 16, 16)
AIR = 'minecraft:air'
UNSET = 65535
_AIR_NAMES = {AIR, 'minecraft:cave_air', 'minecraft:void_air'}
_STATE = re.compile(r'([a-z0-9_.-]+:)?([a-z0-9_./-]+)(?:\[([a-z0-9_]+=[a-z0-9_]+(?:,[a-z0-9_]+=[a-z0-9_]+)*)\])?')


def section_y(value):
    if not isinstance(value, Integral) or not MIN_SECTION <= value <= MAX_SECTION:
        raise ValueError(f'Section Y {value} outside [{MIN_SECTION}, {MAX_SECTION}]')
    return int(value)


def block_y(value):
    if not isinstance(value, Integral) or not MIN_Y <= value <= MAX_Y:
        raise ValueError(f'Block Y {value} outside [{MIN_Y}, {MAX_Y}]')
    return int(value)


_BOOL = {'true', 'false'}
_CARDINAL = {'north', 'east', 'south', 'west'}
_CONNECTIONS = dict.fromkeys(_CARDINAL, _BOOL)
_STATES = {
    '_stairs': dict(
        facing=_CARDINAL,
        half={'top', 'bottom'},
        waterlogged=_BOOL,
        shape={'straight', 'inner_left', 'inner_right', 'outer_left', 'outer_right'},
    ),
    '_slab': dict(type={'top', 'bottom', 'double'}, waterlogged=_BOOL),
    '_wall': dict(dict.fromkeys(_CARDINAL, {'none', 'low', 'tall'}), up=_BOOL, waterlogged=_BOOL),
    '_leaves': dict(distance=set('1234567'), persistent=_BOOL, waterlogged=_BOOL),
    '_log': dict(axis=set('xyz')),
    '_pillar': dict(axis=set('xyz')),
    'water': dict(level=set(map(str, range(16)))),
    'lava': dict(level=set(map(str, range(16)))),
    'jack_o_lantern': dict(facing=_CARDINAL),
    'lantern': dict(hanging=_BOOL, waterlogged=_BOOL),
}
for _suffix in ('_pane', '_fence', 'iron_bars'):
    _STATES[_suffix] = dict(_CONNECTIONS, waterlogged=_BOOL)


def _validate_properties(name, props):
    if not props:
        return
    for family, schema in _STATES.items():
        if (
            name == family
            or (family.startswith('_') and name.endswith(family))
            or (family == 'lantern' and (name in ('soul_lantern', 'copper_lantern') or name.endswith('_copper_lantern')))
        ):
            for key, value in props.items():
                if value not in schema.get(key, ()):
                    raise ValueError(f'Invalid block property {name}[{key}={value}]')
            return


@lru_cache(maxsize=8192)
def canonical_state(state):
    if not isinstance(state, str) or not (match := _STATE.fullmatch(state)):
        raise ValueError(f'Invalid block state {state!r}')
    namespace, name, pairs = match.groups()
    base = (namespace or 'minecraft:') + name
    props = dict(pair.split('=') for pair in pairs.split(',')) if pairs else {}
    if pairs and len(props) != pairs.count(',') + 1:
        raise ValueError(f'Duplicate property in block state {state!r}')
    if namespace in (None, 'minecraft:'):
        _validate_properties(name, props)
        _, props = mc.split_state(mc.normalize_block(mc.join_state(name, props)))
        if base in _AIR_NAMES:
            return AIR
    return mc.join_state(base, dict(sorted(props.items())))


class Palette:
    """Intern block states. ID 0 is air and 65535 is reserved for patch holes."""

    def __init__(self, states=()):
        self.states = [AIR]
        self._ids = {AIR: 0}
        for state in states:
            self.id(state)

    def id(self, state):
        return self.intern(canonical_state(state))

    def intern(self, state):
        """Intern an already canonical state."""
        index = self._ids.get(state)
        if index is None:
            index = len(self.states)
            if index >= UNSET:
                raise ValueError('World palette exceeds 65535 block states')
            self._ids[state] = index
            self.states.append(state)
        return index

    def __getitem__(self, index):
        return self.states[index]

    def __len__(self):
        return len(self.states)


@dataclass(frozen=True, slots=True)
class SparseSection:
    """A chunk-aligned 16³ patch, indexed in [x, y, z] order."""

    cx: int
    sy: int
    cz: int
    ids: np.ndarray

    def __post_init__(self):
        section_y(self.sy)
        if not all(isinstance(v, Integral) for v in (self.cx, self.cz)):
            raise ValueError('Chunk coordinates must be integers')
        if self.ids.shape != SECTION_SHAPE or self.ids.dtype != np.uint16:
            raise ValueError('Expected a 16×16×16 uint16 section')


def pack_indices(indices, bits):
    per_long = 64 // bits
    indices = np.asarray(indices, dtype=np.uint64).reshape(-1)
    words = (indices.size + per_long - 1) // per_long
    padded = np.zeros(words * per_long, dtype=np.uint64)
    padded[:indices.size] = indices
    shifts = np.arange(per_long, dtype=np.uint64) * bits
    packed = np.bitwise_or.reduce(padded.reshape(words, per_long) << shifts, axis=1)
    return nbt.LongArray(packed.view(np.int64).tolist())


def unpack_indices(words, bits, size=4096):
    per_long = 64 // bits
    if len(words) != (size + per_long - 1) // per_long:
        raise ValueError('Invalid section palette data length')
    packed = np.asarray(words, dtype=np.int64).view(np.uint64)
    shifts = np.arange(per_long, dtype=np.uint64) * bits
    return ((packed[:, None] >> shifts) & np.uint64((1 << bits) - 1)).reshape(-1)[:size]


@lru_cache(maxsize=8192)
def _state_tag(state):
    name, sep, pairs = state.partition('[')
    if not sep:
        return nbt.String(name)
    return nbt.Compound(id=nbt.String(name), properties=nbt.Compound(
        (key, nbt.String(value)) for key, value in (p.split('=') for p in pairs[:-1].split(','))))


_AIR_STATES = nbt.Compound(palette=nbt.List(nbt.TAG_STRING, [_state_tag(AIR)]))


class ChunkBuffer:
    """Retain occupied sections only. Preserve unrelated metadata on an existing chunk."""

    def __init__(self, cx, cz, palette=None, *, biome='minecraft:the_void'):
        self.cx, self.cz = cx, cz
        self.palette = palette if palette is not None else Palette()
        self.sections = {}
        self.biome = nbt.Compound(palette=nbt.List(nbt.TAG_STRING, [nbt.String(biome)]))
        self.original = None

    def get(self, x, y, z):
        if y < MIN_Y or y > MAX_Y or x >> 4 != self.cx or z >> 4 != self.cz:
            return 0
        section = self.sections.get(y >> 4)
        return int(section[x & 15, y & 15, z & 15]) if section is not None else 0

    def set_block(self, x, y, z, state):
        sy = block_y(y) >> 4
        if (x >> 4, z >> 4) != (self.cx, self.cz):
            raise ValueError(f'Block ({x}, {z}) is outside chunk ({self.cx}, {self.cz})')
        index = self.palette.id(state)
        section = self.sections.get(sy)
        if section is None:
            if not index:
                return
            section = self.sections[sy] = np.zeros(SECTION_SHAPE, dtype=np.uint16)
        section[x & 15, y & 15, z & 15] = index
        if not index and not section.any():
            del self.sections[sy]

    def apply(self, patch):
        if (patch.cx, patch.cz) != (self.cx, self.cz):
            raise ValueError('Patch belongs to another chunk')
        active = patch.ids != UNSET
        if not active.any():
            return
        if int(patch.ids[active].max()) >= len(self.palette):
            raise ValueError('Section contains an unknown block state ID')
        section = self.sections.get(patch.sy)
        if section is None or active.all():
            section = patch.ids.copy()
            section[~active] = 0
        else:
            np.copyto(section, patch.ids, where=active)
        if section.any():
            self.sections[patch.sy] = section
        else:
            self.sections.pop(patch.sy, None)

    @classmethod
    def from_nbt(cls, chunk, palette=None, *, normalize=False):
        if (chunk.get('DataVersion'), chunk.get('yPos')) != (DATA_VERSION, MIN_SECTION):
            raise ValueError('Existing chunk requires the Minecraft 26.3 Anvil format')
        out = cls(int(chunk['xPos']), int(chunk['zPos']), palette)
        out.original = chunk
        seen = set()
        for section in chunk.get('sections', ()):
            sy = section_y(section['Y'])
            if sy in seen:
                raise ValueError(f'Duplicate section Y {sy}')
            seen.add(sy)
            states = section.get('block_states')
            if states is None:
                continue
            indices, names = mc.decode_section(states, out.cx, out.cz, sy)
            remap = [0 if name in _AIR_NAMES else out.palette.id(name) if normalize else out.palette.intern(name)
                     for name in names]
            if not any(remap):
                continue
            ids = np.ascontiguousarray(np.asarray(remap, dtype=np.uint16)[indices.transpose(2, 0, 1)])
            if ids.any():
                out.sections[sy] = ids
        return out

    def _block_states(self, sy):
        ids = self.sections.get(sy)
        if ids is None:
            return _AIR_STATES
        flat = np.ascontiguousarray(ids.transpose(1, 2, 0)).reshape(-1)
        unique, inverse = np.unique(flat, return_inverse=True)
        tags = [_state_tag(self.palette[index]) for index in unique]
        if any(isinstance(tag, nbt.Compound) for tag in tags):
            # NbtOps wraps the strings to store both entries in a compound list.
            palette = nbt.List(nbt.TAG_COMPOUND,
                               [nbt.Compound({'': tag}) if isinstance(tag, str) else tag for tag in tags])
        else:
            palette = nbt.List(nbt.TAG_STRING, tags)
        states = nbt.Compound(palette=palette)
        if len(unique) > 1:
            states['data'] = pack_indices(inverse, max(4, (len(unique) - 1).bit_length()))
        return states

    def to_nbt(self):
        original = self.original or {}
        old_sections = {int(s['Y']): s for s in original.get('sections', ())}
        sections = nbt.List(nbt.TAG_COMPOUND)
        for sy in range(MIN_SECTION, MAX_SECTION + 1):
            old = old_sections.get(sy, {})
            sections.append(nbt.Compound(Y=nbt.Byte(section_y(sy)), block_states=self._block_states(sy),
                                         biomes=old.get('biomes', self.biome)))
        chunk = nbt.Compound(original)
        chunk.pop('Heightmaps', None)
        chunk.update(DataVersion=nbt.Int(DATA_VERSION), xPos=nbt.Int(self.cx), zPos=nbt.Int(self.cz),
                     yPos=nbt.Int(MIN_SECTION), Status=nbt.String('minecraft:full'), isLightOn=nbt.Byte(0),
                     LastUpdate=original.get('LastUpdate', nbt.Long(0)),
                     InhabitedTime=original.get('InhabitedTime', nbt.Long(0)), sections=sections)
        for key in ('block_entities', 'block_ticks', 'fluid_ticks'):
            chunk.setdefault(key, nbt.List(nbt.TAG_COMPOUND))
        chunk.setdefault('PostProcessing', nbt.List(nbt.TAG_LIST, [nbt.List(nbt.TAG_SHORT)] * SECTION_COUNT))
        chunk.setdefault('structures', nbt.Compound(References=nbt.Compound(), starts=nbt.Compound()))
        return chunk

    def payload(self, level=2):
        return b'\x02' + zlib.compress(nbt.dumps(self.to_nbt()), level)


def _rewrite_region(path, rx, rz, changes, timestamp):
    """Rewrite one region without decoding any unchanged chunk. None deletes a slot."""
    path.parent.mkdir(parents=True, exist_ok=True)
    old_times = bytes(4096)
    old_slots = set()
    if path.exists():
        old_slots = {(rx * 32 + x, rz * 32 + z) for x, z in nbt.region_slots(path)}
        with path.open('rb') as source:
            source.seek(4096)
            old_times = source.read(4096)
        if len(old_times) != 4096:
            raise ValueError(f'Truncated region timestamps in {path}')
    header = bytearray(8192)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f'.{path.name}-', suffix='.partial', delete=False) as target:
            temporary = Path(target.name)
            target.write(header)
            sector = 2
            for cx, cz in sorted(old_slots | changes.keys(), key=lambda key: (key[1], key[0])):
                changed = (cx, cz) in changes
                payload = changes[cx, cz] if changed else nbt.chunk_payload(path, cx, cz)
                if payload is None:
                    continue
                if not payload:
                    raise ValueError(f'Empty chunk payload for ({cx}, {cz})')
                size = len(payload) + 4
                count = (size + 4095) // 4096
                if count > 255:
                    raise ValueError(f'Chunk ({cx}, {cz}) requires {count} sectors, maximum is 255')
                if sector >= 1 << 24:
                    raise ValueError(f'Region {path} exceeds Anvil sector address range')
                slot = ((cx & 31) + (cz & 31) * 32) * 4
                header[slot:slot + 4] = struct.pack('>I', sector << 8 | count)
                header[4096 + slot:4100 + slot] = (struct.pack('>I', timestamp) if changed
                                                   else old_times[slot:slot + 4])
                target.write(struct.pack('>I', len(payload)))
                target.write(payload)
                target.write(bytes(count * 4096 - size))
                sector += count
            target.seek(0)
            target.write(header)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class AnvilWorld:
    def __init__(self, world, *, instance_dir=None, compression=2):
        self.world = Path(world).absolute()
        self.instance_dir = Path(instance_dir) if instance_dir is not None else self.world.parent
        _, region = mc.dimension_region(self.world, 'minecraft:overworld')
        self.region_dir = Path(region)
        if self.region_dir == self.world / 'region':
            raise ValueError('Offline writes require the Minecraft 26.3 dimension region layout')
        if not isinstance(compression, int) or not 0 <= compression <= 9:
            raise ValueError('Compression level must be an integer from 0 to 9')
        self.compression = compression

    def region_path(self, rx, rz):
        return self.region_dir / f'r.{rx}.{rz}.mca'

    def payload(self, cx, cz):
        path = self.region_path(cx >> 5, cz >> 5)
        try:
            return nbt.chunk_payload(path, cx, cz)
        except FileNotFoundError:
            return None

    @contextmanager
    def edit(self):
        """Hold both platform locks continuously across a sequence of region updates."""
        with worldfiles.instance_lock(self.instance_dir):
            if not self.world.is_dir():
                raise ValueError(f'World directory does not exist: {self.world}')
            for path in (self.world, *self.world.parents, self.region_dir,
                         self.region_dir.parent, self.region_dir.parent.parent,
                         self.region_dir.parent.parent.parent):
                if worldfiles.is_link(path):
                    raise ValueError(f'Linked world path is unavailable: {path}')
            lock = self.world / 'session.lock'
            if not os.path.lexists(lock):
                try:
                    with lock.open('xb') as handle:
                        handle.write('☃'.encode())
                except FileExistsError:
                    pass
            with worldfiles.offline_world(self.world):
                editor = _WorldEdit(self)
                try:
                    yield editor
                finally:
                    editor._active = False


class _WorldEdit:
    def __init__(self, world):
        self._world = world
        self._active = True

    def write_region(self, rx, rz, changes: Mapping, *, timestamp=None):
        if not self._active:
            raise RuntimeError('Anvil world edit requires active instance and session locks')
        if any((cx >> 5, cz >> 5) != (rx, rz) for cx, cz in changes):
            raise ValueError('Chunk coordinates outside target region')
        path = self._world.region_path(rx, rz)
        if worldfiles.is_link(path):
            raise ValueError(f'Linked region path is unavailable: {path}')
        if changes:
            _rewrite_region(path, rx, rz, changes, int(time.time()) if timestamp is None else timestamp)


_NUMBER_SIZES = {nbt.TAG_BYTE: 1, nbt.TAG_SHORT: 2, nbt.TAG_INT: 4, nbt.TAG_LONG: 8,
                 nbt.TAG_FLOAT: 4, nbt.TAG_DOUBLE: 8}
_ARRAY_SIZES = {nbt.TAG_BYTE_ARRAY: 1, nbt.TAG_INT_ARRAY: 4, nbt.TAG_LONG_ARRAY: 8}
_EMPTY_BLOCK_STATES = nbt.dumps(_AIR_STATES)[3:]
_VOID_BIOME = nbt.Compound(palette=nbt.List(nbt.TAG_STRING, ['minecraft:the_void']))
_AIR_SECTION_TAIL = nbt.dumps(nbt.Compound(block_states=_AIR_STATES, biomes=_VOID_BIOME))[3:]
_AIR_SECTION_HEAD = nbt.dumps(nbt.Compound(Y=nbt.Byte(0)))[3:-2]
_NATIVE_AIR_SECTION = nbt.dumps(nbt.Compound(block_states=_AIR_STATES, biomes=_VOID_BIOME, Y=nbt.Byte(0)))[3:-2]
_LIT_AIR_HEAD = nbt.dumps(nbt.Compound(block_states=_AIR_STATES, SkyLight=nbt.ByteArray(bytes(2048))))[3:-2049]
_LIT_AIR_TAIL = nbt.dumps(nbt.Compound(biomes=_VOID_BIOME, Y=nbt.Byte(0)))[3:-2]
_READ_TYPES = {fmt: struct.Struct('>' + fmt) for fmt in ('b', 'B', 'h', 'H', 'i', 'q', 'f', 'd')}


class _GeometryTags(nbt._R):
    """Read block-state tags and skip lighting, biomes, entity and world metadata."""

    def u(self, fmt):
        parser = _READ_TYPES[fmt]
        if self.p + parser.size > len(self.b):
            raise ValueError("Truncated geometry NBT")
        value = parser.unpack_from(self.b, self.p)[0]
        self.p += parser.size
        return value

    def tags(self):
        while tag := self.u('B'):
            yield tag, self.take(self.u('H'))

    def skip_bytes(self, size):
        if size < 0 or self.p + size > len(self.b):
            raise ValueError('Truncated geometry NBT')
        self.p += size

    def skip(self, tag):
        if tag in _NUMBER_SIZES:
            self.skip_bytes(_NUMBER_SIZES[tag])
        elif tag in _ARRAY_SIZES:
            self.skip_bytes(self.u('i') * _ARRAY_SIZES[tag])
        elif tag == nbt.TAG_STRING:
            self.skip_bytes(self.u('H'))
        elif tag == nbt.TAG_LIST:
            item, count = self.u('B'), self.u('i')
            if item in _NUMBER_SIZES:
                self.skip_bytes(count * _NUMBER_SIZES[item])
            else:
                if count < 0:
                    raise ValueError('Negative geometry NBT list length')
                for _ in range(count):
                    self.skip(item)
        elif tag == nbt.TAG_COMPOUND:
            for item, _ in self.tags():
                self.skip(item)
        else:
            raise ValueError(f'Unexpected geometry NBT tag {tag}')

    def skip_air_section(self):
        pos = self.p
        if self.b.startswith(_AIR_SECTION_HEAD, pos):
            after_y = pos + len(_AIR_SECTION_HEAD) + 1
            if self.b.startswith(_AIR_SECTION_TAIL, after_y):
                self.p = after_y + len(_AIR_SECTION_TAIL)
                return True
        elif self.b.startswith(_NATIVE_AIR_SECTION, pos):
            after = pos + len(_NATIVE_AIR_SECTION) + 2
            if after <= len(self.b) and self.b[after - 1] == 0:
                self.p = after
                return True
        elif self.b.startswith(_LIT_AIR_HEAD, pos):
            after_light = pos + len(_LIT_AIR_HEAD) + 2048
            after = after_light + len(_LIT_AIR_TAIL) + 2
            if (self.b.startswith(_LIT_AIR_TAIL, after_light) and after <= len(self.b)
                    and self.b[after - 1] == 0):
                self.p = after
                return True
        return False

    def chunk(self):
        if self.u('B') != nbt.TAG_COMPOUND:
            raise ValueError('Expected a compound chunk root')
        self.skip_bytes(self.u('H'))
        result = {'sections': []}
        for tag, name in self.tags():
            if tag == nbt.TAG_INT and name == b'yPos':
                result['yPos'] = self.u('i')
            elif tag == nbt.TAG_LIST and name == b'sections':
                item, count = self.u('B'), self.u('i')
                if count < 0 or (count and item != nbt.TAG_COMPOUND):
                    raise ValueError('Invalid chunk section list')
                for _ in range(count):
                    if self.skip_air_section():
                        continue
                    y, states = None, None
                    for part, key in self.tags():
                        if part == nbt.TAG_BYTE and key == b'Y':
                            y = self.u('b')
                        elif part == nbt.TAG_COMPOUND and key == b'block_states':
                            if self.b.startswith(_EMPTY_BLOCK_STATES, self.p):
                                self.p += len(_EMPTY_BLOCK_STATES)
                            else:
                                states = self.payload(part)
                        else:
                            self.skip(part)
                    if states is not None:
                        if y is None:
                            raise ValueError('Chunk section has no Y position')
                        result['sections'].append({'Y': y, 'block_states': states})
            else:
                self.skip(tag)
        return result


class GeometryReader(mc.WorldReader):
    """The legacy reader's sparse iterator with a block-only disk decoder."""

    def _read_chunk(self, path, cx, cz):
        try:
            payload = nbt.chunk_payload(path, cx, cz)
        except FileNotFoundError:
            return None
        if payload is None:
            return None
        compression = payload[0]
        if compression == 2:
            data = zlib.decompress(payload[1:])
        elif compression == 1:
            data = gzip.decompress(payload[1:])
        elif compression == 3:
            data = payload[1:]
        else:
            raise ValueError(f'Unsupported geometry chunk compression {compression}')
        return _GeometryTags(data).chunk()
