"""Versioned sparse layers composed into a Minecraft 26.3 overworld."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing, contextmanager
from functools import lru_cache
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import sqlite3
import zlib

import numpy as np

from . import scene
from .anvil import (AIR, SECTION_SHAPE, UNSET, AnvilWorld, ChunkBuffer, Palette, SparseSection,
                    canonical_state, mc, nbt)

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
CREATE TABLE IF NOT EXISTS version_site (version INTEGER PRIMARY KEY, description TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feature_overrides (layer TEXT PRIMARY KEY, features TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS before_publish (cx INTEGER, cz INTEGER, payload BLOB, PRIMARY KEY(cx, cz));
CREATE TABLE IF NOT EXISTS scene_nodes (version INTEGER, id TEXT, data TEXT NOT NULL,
    PRIMARY KEY(version,id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS publications (id INTEGER PRIMARY KEY, revision TEXT NOT NULL, summary TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deltas (publication INTEGER, cx INTEGER, sy INTEGER, cz INTEGER, changes BLOB,
    PRIMARY KEY(publication,cx,sy,cz)) WITHOUT ROWID;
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


def _record_diff(db, publication, chunk, old, summary):
    empty = np.zeros(SECTION_SHAPE, dtype=np.uint16)
    count = 0
    for sy in old.keys() | chunk.sections.keys():
        before, after = old.get(sy, empty), chunk.sections.get(sy, empty)
        changed = np.flatnonzero(before != after)
        if not changed.size:
            continue
        previous, current = before.flat[changed], after.flat[changed]
        rows = np.column_stack((changed, previous, current)).astype('<u2')
        db.execute(
            'INSERT INTO deltas VALUES (?,?,?,?,?)',
            (publication, chunk.cx, sy, chunk.cz, zlib.compress(rows.tobytes(), 1)),
        )
        added, removed = int((previous == 0).sum()), int((current == 0).sum())
        summary['added_voxels'] += added
        summary['removed_voxels'] += removed
        summary['replaced_voxels'] += len(changed) - added - removed
        coordinates = np.asarray(np.unravel_index(changed, SECTION_SHAPE)).T + (
            chunk.cx * 16,
            sy * 16,
            chunk.cz * 16,
        )
        lo, hi = coordinates.min(axis=0), coordinates.max(axis=0)
        if summary['bbox'] is not None:
            lo = np.minimum(lo, summary['bbox'][:3])
            hi = np.maximum(hi, summary['bbox'][3:])
        summary['bbox'] = np.concatenate((lo, hi)).tolist()
        count += len(changed)
    if count:
        summary['changed_chunks'] += 1
        summary['top_chunks'].append([chunk.cx, chunk.cz, count])
        summary['top_chunks'].sort(key=lambda row: (-row[2], row[0], row[1]))
        del summary['top_chunks'][20:]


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
        db.execute("INSERT OR REPLACE INTO metadata VALUES ('layers_pending', '1')")
        db.execute('DELETE FROM feature_overrides WHERE layer = ?', (name,))
        _dirty_for_version(db, version)
        db.execute('INSERT OR REPLACE INTO layers VALUES (?, ?)', (name, version))

    def replace_layer(self, name, sections, palette):
        """Stream a new patch version into the layer store without changing region files."""
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise ValueError('Layer name must contain 1 to 128 characters')
        if not isinstance(palette, Palette):
            raise TypeError('Expected a Palette for layer section IDs')
        with self.world.edit(), self._open() as db, db:
            version = self._replace_layer(db, name, sections, palette)
            scene.enforce(db, name)
            return version

    def _replace_layer(self, db, name, sections, palette):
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
        previous = db.execute('SELECT version FROM layers WHERE name=?', (name,)).fetchone()
        if previous:
            db.execute(
                'INSERT INTO scene_nodes SELECT ?,id,data FROM scene_nodes WHERE version=?',
                (version, previous[0]),
            )
        self._select_version(db, name, version)
        return version

    @staticmethod
    def _drop(db, name):
        row = db.execute('SELECT version FROM layers WHERE name=?', (name,)).fetchone()
        if row is None:
            raise ValueError(f'Unknown active layer {name!r}')
        _dirty_for_version(db, row[0])
        db.execute("INSERT OR REPLACE INTO metadata VALUES ('layers_pending', '1')")
        db.execute('DELETE FROM layers WHERE name=?', (name,))
        db.execute('DELETE FROM feature_overrides WHERE layer=?', (name,))

    def drop_layer(self, name):
        with self.world.edit(), self._open() as db, db:
            self._drop(db, name)

    def _rollback_version(self, db, name, version):
        if db.execute('SELECT 1 FROM versions WHERE id = ? AND layer = ?', (version, name)).fetchone() is None:
            raise ValueError(f'Unknown layer version {name!r}/{version}')
        # Drive the lookup from active versions so inactive history is never scanned.
        conflicts = db.execute(
            'SELECT a.id, l.name FROM layers l CROSS JOIN scene_nodes a ON a.version=l.version '
            'JOIN scene_nodes c ON c.version=? AND c.id=a.id WHERE l.name<>?', (version, name),
        )
        samples = conflicts.fetchmany(10)
        if samples:
            total = len(samples) + sum(1 for _ in conflicts)
            detail = ', '.join(f'{key!r} in {layer!r}' for key, layer in samples)
            raise ValueError(f'Cannot roll back {name!r}/{version}: {total} scene node ID conflicts: {detail}')
        self._select_version(db, name, version)

    def rollback_layer(self, name, version):
        with self.world.edit(), self._open() as db, db:
            db.execute('BEGIN')
            self._rollback_version(db, name, version)
            scene.enforce(db, name)

    def _lookup(self, query, args=()):
        if self.database.is_file():
            with closing(sqlite3.connect(self.database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
                return db.execute(query, args).fetchone()

    def check_version(self, name, version):
        """Reject an unknown immutable version without creating a store or taking a write lock."""
        if not self._lookup('SELECT 1 FROM versions WHERE layer = ? AND id = ?', (name, version)):
            raise ValueError(f'Unknown layer version {name!r}/{version}')

    def check_published(self):
        if self._lookup(
            "SELECT 1 FROM metadata WHERE key IN ('site_pending','layers_pending')"
        ) or self._lookup('SELECT 1 FROM dirty LIMIT 1'):
            raise ValueError('Site publication was interrupted. Retry layer_commit(world_id) before auditing.')

        row = self._lookup("SELECT value FROM metadata WHERE key='revision'")
        return row[0] if row else None

    @contextmanager
    def reading(self):
        from .anvil import worldfiles

        with (
            worldfiles.instance_lock(self.world.instance_dir, shared=True),
            worldfiles.offline_world(self.world.world),
        ):
            self.check_published()
            if self.database.exists():
                with closing(sqlite3.connect(self.database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
                    yield db
            else:
                yield None

    @staticmethod
    def _import_site(db, site):
        """Seed version descriptions once from worlds created before they were journaled."""
        if db.execute("SELECT 1 FROM metadata WHERE key = 'site_imported'").fetchone():
            return
        history = site.get('revisions', {})
        for records in history.values():
            db.executemany('INSERT INTO version_site VALUES (?, ?)',
                           ((version, json.dumps(record)) for version, record in records.items()))
        for name, version in db.execute('SELECT name, version FROM layers'):
            record = history.get(name, {}).get(str(version))
            current = site.get('features', {}).get(name, [])
            if record and current != record['features']:
                db.execute('INSERT INTO feature_overrides VALUES (?, ?)', (name, json.dumps(current)))
        db.execute("INSERT INTO metadata VALUES ('site_imported', '1')")

    @staticmethod
    def _project_site(db, site):
        history = {name: dict(records) for name, records in site.get('revisions', {}).items()}
        terrain_layers = {}
        # Some legacy offline builders supplied terrain without a version history.
        base = site.get('base_terrain')
        if 'terrain_layers' not in site and site.get('terrain') is not None and not any(
                r['terrain'] == site['terrain'] for records in history.values() for r in records.values()):
            base = site['terrain']
        for name, version, data in db.execute(
                'SELECT v.layer, v.id, s.description FROM versions v JOIN version_site s ON s.version = v.id'):
            history.setdefault(name, {})[str(version)] = json.loads(data)
        features = {k: v for k, v in site.get('features', {}).items() if k not in history}
        for name, version in db.execute('SELECT name, version FROM layers ORDER BY name'):
            if name in history:
                record = history[name].get(str(version), {})
                features[name] = record.get('features', [])
                if record.get('terrain') is not None:
                    terrain_layers[name] = record['terrain']
        for name, data in db.execute('SELECT layer, features FROM feature_overrides'):
            features[name] = json.loads(data)
        result = dict(site)
        if history:
            result.update(revisions=history, terrain_layers=terrain_layers,
                          terrain=next(iter(terrain_layers.values()), base))
            if base is not None:
                result['base_terrain'] = base
        if features or history:
            result['features'] = features
        return result

    def commit_site(self, site_path, publish, *, name, sections, palette, terrain, features, rollback, drop=False, nodes=None, scene_edit=None):
        """Stage geometry and its description together, then publish under the same world lock."""
        with self.world.edit() as editor, self._open() as db:
            site = json.loads(site_path.read_text(encoding='utf-8'))
            version = None
            with db:
                self._import_site(db, site)
                db.execute("INSERT OR IGNORE INTO metadata VALUES ('site_pending', '1')")
                if scene_edit is not None:
                    current = db.execute('SELECT version FROM layers WHERE name=?', (name,)).fetchone()
                    if current is None:
                        raise ValueError('Scene node requires an active layer')
                    previous = current[0]
                    version = db.execute('INSERT INTO versions (layer) VALUES (?)', (name,)).lastrowid
                    db.execute(
                        'INSERT INTO patches SELECT ?,cx,cz,sy,edges,blocks FROM patches WHERE version=?',
                        (version, previous),
                    )
                    description = self._project_site(db, site)
                    record = dict(
                        features=description.get('features', {}).get(name, []),
                        terrain=description.get('terrain_layers', {}).get(name),
                    )
                    db.execute('INSERT INTO version_site VALUES (?,?)', (version, json.dumps(record)))
                    old_nodes = scene.nodes(db, layer=name)
                    op, value = scene_edit
                    key = value['id'] if op == 'upsert' else value
                    nodes = [n for n in old_nodes if n['id'] != key]
                    if op == 'upsert':
                        nodes.append(value)
                    elif len(nodes) == len(old_nodes):
                        raise ValueError(f'Unknown scene node {key!r}')
                    db.execute('UPDATE layers SET version=? WHERE name=?', (version, name))
                elif drop:
                    self._drop(db, name)
                elif sections is not None:
                    if features is None:
                        features = self._project_site(db, site).get('features', {}).get(name, [])
                    version = self._replace_layer(db, name, sections, palette)
                    record = {'features': features, 'terrain': terrain}
                    db.execute('INSERT INTO version_site VALUES (?, ?)', (version, json.dumps(record)))
                else:
                    if rollback is not None:
                        self._rollback_version(db, name, rollback)
                        db.execute('DELETE FROM feature_overrides WHERE layer = ?', (name,))
                    if features is not None:
                        db.execute('INSERT OR REPLACE INTO feature_overrides VALUES (?, ?)',
                                   (name, json.dumps(features)))
                if nodes is not None:
                    if version is None:
                        raise ValueError('Scene nodes require a new layer version')
                    db.execute('DELETE FROM scene_nodes WHERE version=?', (version,))
                    scene.save_nodes(db, version, name, nodes, site['bounds'])
                if name is not None and not drop:
                    scene.enforce(db, name)
            result = self._commit_regions(editor, db)
            projected = self._project_site(db, site)
            if projected != site:
                publish(site_path, projected)
            with db:
                db.execute("DELETE FROM metadata WHERE key = 'site_pending'")
            return {**result, 'layer_version': version}

    def commit(self):
        with self.world.edit() as editor, self._open() as db:
            return self._commit_regions(editor, db)

    def _commit_regions(self, editor, db):
        rows = list(db.execute('SELECT rx, rz, cx, cz FROM dirty ORDER BY rx, rz, cz, cx'))
        # Include versions with no patches, which have no dirty chunks to flush.
        digest = sha256()
        for layer, version in db.execute('SELECT name, version FROM layers ORDER BY name'):
            digest.update(repr((layer, version)).encode('utf-8') + b'\0')
        result = {'world_revision': digest.hexdigest(), 'regions': 0, 'chunks': 0, 'non_air_voxels': 0,
                  'connections_fixed': 0}
        result['diff'] = diff = dict(
            bbox=None, added_voxels=0, removed_voxels=0, replaced_voxels=0, changed_chunks=0, top_chunks=[]
        )
        previous = db.execute("SELECT value FROM metadata WHERE key = 'revision'").fetchone()
        if previous and not db.execute('SELECT 1 FROM publications LIMIT 1').fetchone():
            with db:
                db.execute('INSERT INTO publications (revision,summary) VALUES (?,?)',(previous[0],json.dumps(diff)))
        if not rows:
            if previous == (result['world_revision'],):
                with db:
                    db.execute("DELETE FROM metadata WHERE key='layers_pending'")
                return result

        # Persist the base before touching any region, including an absent slot.
        with db:
            for _, _, cx, cz in rows:
                db.execute('INSERT OR IGNORE INTO before_publish VALUES (?, ?, ?)', (cx, cz, self.world.payload(cx, cz)))
                if db.execute('SELECT 1 FROM base WHERE cx = ? AND cz = ?', (cx, cz)).fetchone() is None:
                    db.execute('INSERT INTO base VALUES (?, ?, ?)', (cx, cz, self.world.payload(cx, cz)))
        publication = db.execute('SELECT coalesce(max(id), 0) + 1 FROM publications').fetchone()[0]
        palette = self._palette(db)
        with _Composition(self.world, db, palette) as composition:
            for (rx, rz), group in groupby(rows, key=lambda row: row[:2]):
                changes = {}
                for _, _, cx, cz in group:
                    payload, non_air, fixed = composition.payload(cx, cz)
                    (before,) = db.execute(
                        'SELECT payload FROM before_publish WHERE cx=? AND cz=?', (cx, cz)
                    ).fetchone()
                    if payload != before:
                        chunk, _, _ = composition.load(cx, cz)
                        old = (
                            ChunkBuffer.from_nbt(nbt.decode_chunk(before), palette).sections if before else {}
                        )
                        _record_diff(db, publication, chunk, old, diff)
                    result['non_air_voxels'] += non_air
                    result['connections_fixed'] += fixed
                    if payload != self.world.payload(cx, cz):
                        changes[cx, cz] = payload
                if changes:
                    editor.write_region(rx, rz, changes)
                    result['regions'] += 1
                    result['chunks'] += len(changes)
        with db:
            db.execute("INSERT OR REPLACE INTO metadata VALUES ('revision', ?)", (result['world_revision'],))
            db.executemany('INSERT OR IGNORE INTO palette VALUES (?, ?)', enumerate(palette.states))
            db.execute(
                'INSERT INTO publications VALUES (?, ?, ?)',
                (publication, result['world_revision'], json.dumps(diff)),
            )
            db.execute("DELETE FROM metadata WHERE key='layers_pending'")
            db.execute('DELETE FROM before_publish')
            db.execute('DELETE FROM dirty')
        return result
