"""Versioned sparse layers composed into a Minecraft 26.3 overworld."""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from itertools import groupby
from pathlib import Path
import sqlite3
import zlib

import numpy as np

from .anvil import (AIR, SECTION_SHAPE, UNSET, AnvilWorld, ChunkBuffer, Palette, SparseSection,
                    canonical_state, mc, nbt)

_EMPTY_REVISION = sha256(b'').hexdigest()
_DIRECTIONS = (('north', 0, -1), ('east', 1, 0), ('south', 0, 1), ('west', -1, 0))
_SCHEMA = """
CREATE TABLE IF NOT EXISTS palette (id INTEGER PRIMARY KEY, state TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS versions (id INTEGER PRIMARY KEY, layer TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS layers (name TEXT PRIMARY KEY, version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS patches (
    version INTEGER NOT NULL, cx INTEGER NOT NULL, cz INTEGER NOT NULL, sy INTEGER NOT NULL,
    edges INTEGER NOT NULL, blocks BLOB NOT NULL,
    PRIMARY KEY (version, cx, cz, sy)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS patches_by_chunk ON patches (cx, cz, version, sy);
CREATE TABLE IF NOT EXISTS dirty (
    rx INTEGER NOT NULL, rz INTEGER NOT NULL, cx INTEGER NOT NULL, cz INTEGER NOT NULL,
    PRIMARY KEY (rx, rz, cz, cx)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS base (
    cx INTEGER NOT NULL, cz INTEGER NOT NULL, payload BLOB, PRIMARY KEY (cx, cz)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@lru_cache(maxsize=8192)
def _family(state):
    return mc.family(state) if state.startswith('minecraft:') else None


def _dirty_for_version(db, version):
    chunks = db.execute('SELECT cx, cz, edges FROM patches WHERE version = ?', (version,))
    keys = set()
    for cx, cz, edges in chunks:
        keys.add((cx, cz))
        for bit, (_, dx, dz) in enumerate(_DIRECTIONS):
            if edges & (1 << bit):
                keys.add((cx + dx, cz + dz))
    db.executemany('INSERT OR IGNORE INTO dirty VALUES (?, ?, ?, ?)',
                   ((cx >> 5, cz >> 5, cx, cz) for cx, cz in keys))


def _encode_patch(patch, remap):
    ids = patch.ids
    active = ids != UNSET
    if not active.any():
        return None
    if int(ids[active].max()) >= len(remap) - 1:
        raise ValueError('Layer patch contains an unknown block state ID')
    stored = np.full(SECTION_SHAPE, UNSET, dtype='<u2')
    stored[active] = remap[ids[active]]
    border = (active[:, :, 0], active[-1, :, :], active[:, :, -1], active[0, :, :])
    edges = sum(1 << bit for bit, face in enumerate(border) if face.any())
    return edges, zlib.compress(stored.tobytes(), 1)


def _states_equal(a, b):
    return a.keys() == b.keys() and all(np.array_equal(ids, b[sy]) for sy, ids in a.items())


class _Composition:
    def __init__(self, world, db, palette):
        self.world, self.db, self.palette = world, db, palette
        self.load = lru_cache(maxsize=96)(self._load)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.load.cache_clear()

    def _load(self, cx, cz):
        row = self.db.execute('SELECT payload FROM base WHERE cx = ? AND cz = ?', (cx, cz)).fetchone()
        raw = row[0] if row is not None else self.world.payload(cx, cz)
        chunk = (ChunkBuffer.from_nbt(nbt.decode_chunk(raw), self.palette) if raw is not None
                 else ChunkBuffer(cx, cz, self.palette))
        if (chunk.cx, chunk.cz) != (cx, cz):
            raise ValueError(f'Chunk stored in wrong slot ({cx}, {cz})')
        original_sections = chunk.sections.copy()
        rows = self.db.execute(
            'SELECT p.sy, p.blocks FROM patches p JOIN layers l ON p.version = l.version '
            'WHERE p.cx = ? AND p.cz = ? ORDER BY l.name, p.sy', (cx, cz))
        copied = set()
        for sy, packed in rows:
            if sy not in copied and sy in chunk.sections:
                chunk.sections[sy] = chunk.sections[sy].copy()
                copied.add(sy)
            ids = np.frombuffer(zlib.decompress(packed), dtype='<u2').reshape(SECTION_SHAPE)
            chunk.apply(SparseSection(cx, sy, cz, ids))
        return chunk, raw, original_sections

    def _get(self, chunk, x, y, z):
        cx, cz = x >> 4, z >> 4
        if (cx, cz) != (chunk.cx, chunk.cz):
            chunk, _, _ = self.load(cx, cz)
        return self.palette[chunk.get(x, y, z)]

    def _fix_connections(self, chunk, originals):
        count = 0
        # Connection states can add palette IDs while processing this chunk.
        families = np.array([_family(state) is not None for state in self.palette.states])
        for sy, ids in chunk.sections.items():
            # Newly interned states from adjacent chunks are never in this section.
            if not families[ids].any():
                continue
            for lx, ly, lz in np.argwhere(families[ids]):
                x, y, z = chunk.cx * 16 + int(lx), sy * 16 + int(ly), chunk.cz * 16 + int(lz)
                state = self.palette[ids[lx, ly, lz]]
                neighbours = {d: self._get(chunk, x + dx, y, z + dz) for d, dx, dz in _DIRECTIONS}
                fixed = canonical_state(mc.connected_state(state, neighbours, self._get(chunk, x, y + 1, z)))
                if fixed != state:
                    if ids is originals.get(sy):
                        ids = chunk.sections[sy] = ids.copy()
                    ids[lx, ly, lz] = self.palette.intern(fixed)
                    count += 1
        return count

    def payload(self, cx, cz):
        chunk, raw, originals = self.load(cx, cz)
        fixed = self._fix_connections(chunk, originals)
        non_air = sum(int(np.count_nonzero(ids)) for ids in chunk.sections.values())
        if _states_equal(originals, chunk.sections):
            return raw, non_air, fixed
        if chunk.original:
            for key in ('block_entities', 'block_ticks', 'fluid_ticks'):
                if chunk.original.get(key):
                    kept = nbt.List(nbt.TAG_COMPOUND)
                    for item in chunk.original[key]:
                        x, y, z = (item.get(k) for k in ('x', 'y', 'z'))
                        if None not in (x, y, z):
                            before = originals.get(y >> 4)
                            old = before[x & 15, y & 15, z & 15] if before is not None else 0
                            if old != chunk.get(x, y, z):
                                continue
                        kept.append(item)
                    chunk.original[key] = kept
        return chunk.payload(self.world.compression), non_air, fixed


class LayerStore:
    """Store immutable layer versions. Restage an earlier version to roll back a layer.

    Layers compose in lexicographic name order. A patch ID of zero carves air.
    UNSET keeps the lower layer or base chunk. Each commit touches dirty chunks
    only and publishes regions individually. A failed commit keeps its dirty
    journal and original base payloads for retry.
    """

    def __init__(self, world, database=None):
        self.world = world if isinstance(world, AnvilWorld) else AnvilWorld(world)
        self.database = Path(database) if database is not None else self.world.world / '.megabuild.sqlite3'

    @contextmanager
    def _open(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.database)
        try:
            db.executescript(_SCHEMA)
            with db:
                identity = str(self.world.world.resolve())
                db.execute("INSERT OR IGNORE INTO metadata VALUES ('world', ?)", (identity,))
                if db.execute("SELECT value FROM metadata WHERE key = 'world'").fetchone()[0] != identity:
                    raise ValueError('Layer database belongs to another world')
                db.execute('INSERT OR IGNORE INTO palette VALUES (0, ?)', (AIR,))
            yield db
        finally:
            db.close()

    @staticmethod
    def _palette(db):
        palette = Palette()
        for _, state in db.execute('SELECT id, state FROM palette ORDER BY id'):
            palette.intern(state)
        return palette

    @staticmethod
    def _select_version(db, name, version):
        row = db.execute('SELECT version FROM layers WHERE name = ?', (name,)).fetchone()
        if row is not None:
            if row[0] == version:
                return
            _dirty_for_version(db, row[0])
        _dirty_for_version(db, version)
        db.execute('INSERT OR REPLACE INTO layers VALUES (?, ?)', (name, version))

    def replace_layer(self, name, sections, palette):
        """Stream a new patch version into the layer store without changing region files."""
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise ValueError('Layer name must contain 1 to 128 characters')
        if not isinstance(palette, Palette):
            raise TypeError('Expected a Palette for layer section IDs')
        with self.world.edit(), self._open() as db, db:
            stored = self._palette(db)
            version = db.execute('INSERT INTO versions (layer) VALUES (?)', (name,)).lastrowid
            source_count = len(palette)
            remap = np.array([*(stored.id(s) for s in palette.states), UNSET], dtype=np.uint16)
            for patch in sections:
                # Procedural generators may intern new states while streaming.
                if len(palette) != source_count:
                    added = [stored.id(state) for state in palette.states[source_count:]]
                    remap = np.array([*remap[:-1], *added, UNSET], dtype=np.uint16)
                    source_count = len(palette)
                packed = _encode_patch(patch, remap)
                if packed is not None:
                    try:
                        db.execute('INSERT INTO patches VALUES (?, ?, ?, ?, ?, ?)',
                                   (version, int(patch.cx), int(patch.cz), int(patch.sy), *packed))
                    except sqlite3.IntegrityError as exc:
                        raise ValueError(f'Duplicate layer section ({patch.cx}, {patch.sy}, {patch.cz})') from exc
            db.executemany('INSERT OR IGNORE INTO palette VALUES (?, ?)', enumerate(stored.states))
            self._select_version(db, name, version)
        return version

    def rollback_layer(self, name, version):
        with self.world.edit(), self._open() as db, db:
            if db.execute('SELECT 1 FROM versions WHERE id = ? AND layer = ?', (version, name)).fetchone() is None:
                raise ValueError(f'Unknown layer version {name!r}/{version}')
            self._select_version(db, name, version)

    def commit(self):
        with self.world.edit() as editor, self._open() as db:
            rows = list(db.execute('SELECT rx, rz, cx, cz FROM dirty ORDER BY rx, rz, cz, cx'))
            previous = db.execute("SELECT value FROM metadata WHERE key = 'revision'").fetchone()
            revision = previous[0] if previous else _EMPTY_REVISION
            result = {'world_revision': revision, 'regions': 0, 'chunks': 0, 'non_air_voxels': 0,
                      'connections_fixed': 0}
            if not rows:
                return result

            # Persist the base before touching any region, including an absent slot.
            with db:
                for _, _, cx, cz in rows:
                    if db.execute('SELECT 1 FROM base WHERE cx = ? AND cz = ?', (cx, cz)).fetchone() is None:
                        db.execute('INSERT INTO base VALUES (?, ?, ?)', (cx, cz, self.world.payload(cx, cz)))
            with _Composition(self.world, db, self._palette(db)) as composition:
                for (rx, rz), group in groupby(rows, key=lambda row: row[:2]):
                    changes = {}
                    for _, _, cx, cz in group:
                        payload, non_air, fixed = composition.payload(cx, cz)
                        result['non_air_voxels'] += non_air
                        result['connections_fixed'] += fixed
                        if payload != self.world.payload(cx, cz):
                            changes[cx, cz] = payload
                    if changes:
                        editor.write_region(rx, rz, changes)
                        result['regions'] += 1
                        result['chunks'] += len(changes)
            # The revision identifies the active layer set and survives a retry
            # after the last region was already published.
            digest = sha256()
            for layer, version in db.execute('SELECT name, version FROM layers ORDER BY name'):
                digest.update(repr((layer, version)).encode('utf-8') + b'\0')
            result['world_revision'] = digest.hexdigest()
            with db:
                db.execute("INSERT OR REPLACE INTO metadata VALUES ('revision', ?)", (result['world_revision'],))
                db.execute('DELETE FROM dirty')
            return result
