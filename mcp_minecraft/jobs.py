"""Restartable, ordered Overworld block placement with durable chunk leases."""
from contextlib import closing, contextmanager, ExitStack
from itertools import chain
import json
from pathlib import Path
import re
import sqlite3
from threading import Lock, Thread
import time
from time import monotonic
from uuid import uuid4

import numpy as np

import mc
import worldfiles


BATCH_SIZE = 64
CANCEL_POLL_COMMANDS = 4
CANCEL_POLL_SECONDS = 0.005
BLOCK = re.compile(r'(?:[a-z0-9_.-]+:)?[a-z0-9_./-]+(?:\[[a-z0-9_]+=[a-z0-9_-]+(?:,[a-z0-9_]+=[a-z0-9_-]+)*\])?')
_slots = set()
_slots_guard = Lock()


def _checked_operations(operations):
    for i, operation in enumerate(operations):
        if not isinstance(operation, dict) or set(operation) - {'from', 'to', 'block'}:
            raise ValueError(f'operations[{i}] expects from, optional to, and block')
        first, last = operation.get('from'), operation.get('to', operation.get('from'))
        for point in (first, last):
            if (not isinstance(point, list) or len(point) != 3
                    or any(type(v) is not int or not -(1 << 31) <= v < 1 << 31 for v in point)
                    or any(not -30_000_000 <= point[d] < 30_000_000 for d in (0, 2))):
                raise ValueError(f'operations[{i}] expects absolute integer [x,y,z] coordinates')
        block = operation.get('block')
        if not isinstance(block, str) or len(block) > 1000 or not BLOCK.fullmatch(block):
            raise ValueError(f'operations[{i}].block expects a block ID with optional states')
        yield first, last, block


def _commands(operations):
    for first, last, block in _checked_operations(operations):
        (x1, x2), (y1, y2), (z1, z2) = (sorted(pair) for pair in zip(first, last))
        # Split at chunk boundaries, then at the Vanilla fill-volume limit.
        for cx in range(x1 >> 4, (x2 >> 4) + 1):
            x, end_x = max(x1, cx * 16), min(x2, cx * 16 + 15)
            for cz in range(z1 >> 4, (z2 >> 4) + 1):
                z, end_z = max(z1, cz * 16), min(z2, cz * 16 + 15)
                height = mc.MAX_FILL_BLOCKS // ((end_x - x + 1) * (end_z - z + 1))
                for y in range(y1, y2 + 1, height):
                    end_y = min(y + height - 1, y2)
                    if (x, y, z) == (end_x, end_y, end_z):
                        command = f'setblock {x} {y} {z} {block} strict'
                    else:
                        command = f'fill {x} {y} {z} {end_x} {end_y} {end_z} {block} strict'
                    yield command, cx, cz


def _enclosing_bounds(operations):
    corners = (point for first, last, _ in _checked_operations(operations) for point in (first, last))
    low = next(corners).copy()
    high = low.copy()
    for point in corners:
        for axis, value in enumerate(point):
            low[axis] = min(low[axis], value)
            high[axis] = max(high[axis], value)
    return low + high


def _runs(changes):
    start = 0
    for end in chain((int(i) + 1 for i in np.flatnonzero(changes)), (len(changes) + 1,)):
        yield start, end
        start = end


def _array_boxes(x0, y0, z0, ids, palette, skipped):
    """Merge identical adjacent planes and rows within each horizontal chunk."""
    width, _, depth = ids.shape
    for cx in range(x0 >> 4, ((x0 + width - 1) >> 4) + 1):
        left, right = max(x0, cx * 16), min(x0 + width, (cx + 1) * 16)
        for cz in range(z0 >> 4, ((z0 + depth - 1) >> 4) + 1):
            near, far = max(z0, cz * 16), min(z0 + depth, (cz + 1) * 16)
            tile = ids[left - x0:right - x0, :, near - z0:far - z0]
            for y, top in _runs(np.any(tile[:, 1:, :] != tile[:, :-1, :], axis=(0, 2))):
                plane = tile[:, y, :]
                for z, end_z in _runs(np.any(plane[:, 1:] != plane[:, :-1], axis=0)):
                    row = plane[:, z]
                    for x, end_x in _runs(row[1:] != row[:-1]):
                        index = int(row[x])
                        if index not in skipped:
                            yield {'from': [left + x, y0 + y, near + z],
                                   'to': [left + end_x - 1, y0 + top - 1, near + end_z - 1],
                                   'block': palette[index]}


def _world_id(create=False):
    world = Path(mc.world_dir()).resolve()
    marker = world / worldfiles.JOB_WORLD_MARKER
    if not (world / 'level.dat').is_file() or worldfiles.is_link(marker):
        raise ValueError('The job needs an initialized world with an ordinary identity file')
    if create and not marker.exists():
        worldfiles.atomic_write(marker, uuid4().hex.encode('ascii'))
    if not marker.is_file():
        raise ValueError('Job world identity is missing')
    token = marker.read_text(encoding='ascii')
    if not re.fullmatch(r'[0-9a-f]{32}', token):
        raise ValueError('Job world identity is invalid')
    stat = world.stat()
    return json.dumps([str(world), stat.st_dev, stat.st_ino, token])


class Jobs:
    """Create, observe, cancel and resume an immutable block placement plan."""

    def __init__(self):
        self.root = Path(mc.SERVER_DIR).resolve() / '.mcb-jobs'
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS job (
                    id TEXT PRIMARY KEY, world TEXT NOT NULL, total INTEGER NOT NULL DEFAULT 0,
                    checkpoint INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'ready',
                    cancel INTEGER NOT NULL DEFAULT 0, cancel_revision INTEGER NOT NULL DEFAULT 0,
                    lease TEXT, pending_until INTEGER,
                    error TEXT, created REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS command (
                    job_id TEXT NOT NULL, seq INTEGER NOT NULL, text TEXT NOT NULL,
                    cx INTEGER NOT NULL, cz INTEGER NOT NULL, PRIMARY KEY (job_id, seq)
                );
                CREATE TABLE IF NOT EXISTS write_precondition (
                    job_id TEXT PRIMARY KEY, bounds TEXT NOT NULL, revision TEXT NOT NULL
                );
            """)

    def _connect(self):
        db = sqlite3.connect(self.root / 'jobs.sqlite3', timeout=5)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA synchronous=FULL')
        return db

    @staticmethod
    def _read(db, job_id):
        if not isinstance(job_id, str) or not re.fullmatch(r'[0-9a-f]{32}', job_id):
            raise ValueError('Invalid job ID')
        row = db.execute('SELECT * FROM job WHERE id=?', (job_id,)).fetchone()
        if row is None:
            raise ValueError(f'Unknown job {job_id}')
        return row

    @contextmanager
    def _slot(self, job_id):
        lock = self.root / f'{job_id}.lock'
        with _slots_guard:
            if lock in _slots:
                raise worldfiles.WorldBusyError('Job is already running')
            _slots.add(lock)
        try:
            with lock.open('a+b') as handle, ExitStack() as stack:
                try:
                    stack.enter_context(worldfiles.file_lock(handle, shared=False))
                except OSError as exc:
                    raise worldfiles.WorldBusyError('Job is already running') from exc
                yield
        finally:
            with _slots_guard:
                _slots.remove(lock)

    def start(self, operations, *, expected_revision=None):
        if not isinstance(operations, list) or not operations:
            raise ValueError('Provide a nonempty list of block operations')
        bounds = None
        if expected_revision is not None:
            mc.validate_revision(expected_revision)
            bounds = _enclosing_bounds(operations)
        return self._submit(_commands(operations), 1_000_000, bounds, expected_revision)

    def start_array(self, x, y, z, ids, palette, *, skip_air=True, expected_revision=None):
        """Compile an immutable strict placement plan from a NumPy tile."""
        ids, palette, skipped = mc._array_inputs(ids, palette, skip_air)
        boxes = _array_boxes(x, y, z, ids, palette, skipped)
        bounds = None
        if expected_revision is not None:
            mc.validate_revision(expected_revision)
            w, h, d = ids.shape
            bounds = (x, y, z, x + w - 1, y + h - 1, z + d - 1)
        return self._submit(_commands(boxes), ids.size, bounds, expected_revision)

    def _submit(self, commands, limit, bounds, expected_revision):
        job_id = uuid4().hex
        with worldfiles.instance_lock(mc.SERVER_DIR), closing(self._connect()) as db, db:
            world = _world_id(create=True)
            db.execute('INSERT INTO job (id, world, created) VALUES (?, ?, ?)', (job_id, world, time.time()))
            total = 0
            for total, command in enumerate(commands, 1):
                if total > limit:
                    raise ValueError(f'Job exceeds {limit:,} placement commands. Divide it into jobs.')
                db.execute('INSERT INTO command VALUES (?, ?, ?, ?, ?)', (job_id, total - 1, *command))
            db.execute('UPDATE job SET total=? WHERE id=?', (total, job_id))
            if total and expected_revision is not None:
                db.execute('INSERT INTO write_precondition VALUES (?, ?, ?)',
                           (job_id, json.dumps(bounds), expected_revision))
        return self.resume(job_id)

    def status(self, job_id):
        with closing(self._connect()) as db:
            row = self._read(db, job_id)
            state = row['state']
            if state != 'ready':
                try:
                    with self._slot(job_id):
                        row = self._read(db, job_id)
                        state = 'interrupted' if row['state'] == 'running' else row['state']
                except worldfiles.WorldBusyError:
                    state = 'cancelling' if row['cancel'] and state != 'completed' else 'running'
            return {'job_id': job_id, 'state': state, 'checkpoint': row['checkpoint'],
                    'total_commands': row['total'], 'pending_until': row['pending_until'],
                    'ticket_cleanup_pending': row['lease'] is not None, 'error': row['error']}

    def list(self):
        with closing(self._connect()) as db:
            ids = [row[0] for row in db.execute('SELECT id FROM job ORDER BY created DESC LIMIT 20')]
        return [self.status(job_id) for job_id in ids]

    def resume(self, job_id):
        return self._launch(job_id, cancel=False)

    def cancel(self, job_id):
        with closing(self._connect()) as db, db:
            self._read(db, job_id)
            db.execute('UPDATE job SET cancel=1, cancel_revision=cancel_revision+1 WHERE id=? AND state != ?',
                       (job_id, 'completed'))
        try:
            return self._launch(job_id, cancel=True)
        except worldfiles.WorldBusyError:
            return self.status(job_id)

    def _launch(self, job_id, *, cancel):
        with closing(self._connect()) as db:
            revision = self._read(db, job_id)['cancel_revision']
        with ExitStack() as slot:
            slot.enter_context(self._slot(job_id))
            launch = False
            with closing(self._connect()) as db, db:
                row = self._read(db, job_id)
                if row['state'] != 'completed':
                    if cancel and row['lease'] is None:
                        db.execute("UPDATE job SET state='cancelled', cancel=1, error=NULL WHERE id=?", (job_id,))
                    else:
                        db.execute("UPDATE job SET state='running', error=NULL, "
                                   "cancel=CASE WHEN cancel_revision=? THEN ? ELSE cancel END WHERE id=?",
                                   (revision, int(cancel), job_id))
                        launch = True
            if launch:
                held = slot.pop_all()
                try:
                    Thread(target=self._run, args=(job_id, held), name=f'mcb-job-{job_id[:8]}', daemon=True).start()
                except BaseException:
                    held.close()
                    raise
        return self.status(job_id)

    def _run(self, job_id, slot):
        with slot, closing(self._connect()) as db:
            try:
                with worldfiles.instance_lock(mc.SERVER_DIR), ExitStack() as placement:
                    self._place(db, job_id, placement)
            except mc.RconLinkError as exc:
                # A dropped or restarted transport is recoverable: keep the lease and checkpoint.
                with db:
                    db.execute("UPDATE job SET state='interrupted', error=? WHERE id=?", (str(exc), job_id))
            except Exception as exc:
                with db:
                    db.execute("UPDATE job SET state='failed', error=? WHERE id=?", (str(exc), job_id))

    @staticmethod
    def _settle(db, job_id, next_command, *, keep=(), connection=None, retain_pending=False):
        row = Jobs._read(db, job_id)
        if row['lease'] is None:
            return
        leased = {tuple(chunk) for chunk in json.loads(row['lease'])}
        released = leased.difference(keep)
        retained = leased.intersection(keep)
        with ExitStack() as connections:
            r = connection if connection is not None else connections.enter_context(closing(mc.rcon()))
            mc.flush_world(r)
            if released:
                for cx, cz in sorted(released & mc.forced_chunks(r)):
                    mc.loaded_area._force(r, 'remove', cx, cz, cx, cz)
                if released & mc.forced_chunks(r):
                    raise mc.RconError('Job ticket cleanup incomplete. Resume or cancel to retry.')
                mc.flush_world(r)
        with db:
            db.execute('UPDATE job SET checkpoint=?, lease=?, pending_until=? WHERE id=?',
                       (next_command, json.dumps(sorted(retained)) if retained else None,
                        row['pending_until'] if retain_pending else None, job_id))

    def _place(self, db, job_id, placement):
        row = self._read(db, job_id)
        if row['world'] != _world_id():
            raise ValueError('The current world differs from this job’s original world')
        other = db.execute('SELECT id FROM job WHERE world=? AND lease IS NOT NULL AND id!=?',
                           (row['world'], job_id)).fetchone()
        if other:
            raise ValueError(f'Resume or cancel job {other["id"]} to recover its tickets first')
        self._settle(db, job_id, row['checkpoint'], retain_pending=True)
        precondition = db.execute('SELECT bounds, revision FROM write_precondition WHERE job_id=?', (job_id,)).fetchone()
        ready = set()
        r = None

        while True:
            row = self._read(db, job_id)
            if row['checkpoint'] == row['total'] or row['cancel']:
                self._settle(db, job_id, row['checkpoint'], connection=r, retain_pending=True)
                state = 'completed' if row['checkpoint'] == row['total'] else 'cancelled'
                with db:
                    db.execute('UPDATE job SET state=? WHERE id=?', (state, job_id))
                return
            if precondition is not None:
                mc.require_world_revision(json.loads(precondition['bounds']), precondition['revision'])
            first = row['checkpoint']
            batch = db.execute('SELECT * FROM command WHERE job_id=? AND seq>=? ORDER BY seq LIMIT ?',
                               (job_id, first, BATCH_SIZE + 1)).fetchall()
            keep = set()
            if len(batch) > BATCH_SIZE:
                following = batch.pop()
                keep.add((following['cx'], following['cz']))
            chunks = {(command['cx'], command['cz']) for command in batch}
            missing = chunks - ready
            leased = {tuple(chunk) for chunk in json.loads(row['lease'] or '[]')}

            def record(regions):
                new = leased | {(x, z) for x, z, _, _ in regions}
                with db:
                    db.execute('UPDATE job SET lease=?, pending_until=? WHERE id=?',
                               (json.dumps(sorted(new)), first + len(batch), job_id))

            next_command = first
            failed = True

            def cancelled():
                return self._read(db, job_id)['cancel']

            try:
                if missing:
                    area = mc.loaded_area(*((x * 16, z * 16, x * 16, z * 16) for x, z in missing))
                    area._load_chunks(remember=record, cancelled=cancelled)
                else:
                    record(())
                if r is None:
                    r = placement.enter_context(closing(mc.rcon()))
                next_poll = 0
                poll_deadline = 0.0
                for index, command in enumerate(batch):
                    line = command['text']
                    now = monotonic()
                    if index == next_poll or now >= poll_deadline or line.startswith('fill '):
                        if cancelled():
                            break
                        next_poll = index + CANCEL_POLL_COMMANDS
                        poll_deadline = now + CANCEL_POLL_SECONDS
                    if precondition is not None:
                        # Once placement can be sent, recovery must use the saved
                        # plan instead of comparing against the pre-job blocks.
                        with db:
                            db.execute('DELETE FROM write_precondition WHERE job_id=?', (job_id,))
                        precondition = None
                    reply = r.command(line)
                    if reply.startswith('Could not set the block') and line.startswith('setblock '):
                        _, x, y, z, block, _ = line.split()
                        verified = r.command(f'execute if block {x} {y} {z} {block}')
                        if not verified.startswith('Test passed'):
                            raise mc.RconError(f'{line}: {reply}')
                    elif not reply.startswith(('Successfully filled ', 'No blocks were filled', 'Changed the block')):
                        raise mc.RconError(f'{line}: {reply or "no RCON result"}')
                    next_command += 1
                failed = False
            finally:
                # Only carry a ready ticket if the next ordered batch starts
                # there. Cancellation, errors and recovery settle the whole lease.
                ready = chunks & keep if not failed and next_command == first + len(batch) else set()
                if failed:
                    placement.close()
                self._settle(db, job_id, next_command, keep=ready, connection=None if failed else r,
                             retain_pending=failed)
