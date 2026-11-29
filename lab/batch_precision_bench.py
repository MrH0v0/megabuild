"""Measure and verify million-voxel durable NumPy writes on disposable vanilla worlds."""

import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import mkdtemp
from threading import local
from time import perf_counter
from unittest.mock import patch

import numpy as np

from batch_recovery_probe import ORIGIN, PALETTE, SEED
from job_recovery_probe import tickets, vanilla
from maintainer_probe import EVIDENCE, INSTALL, ROOT, VERSION, available_ports


SHAPE = (128, 64, 128)
CASES = {'8x4x8': (8, 4, 8), '4x2x4': (4, 2, 4), 'random': (1, 1, 1)}


def make_tile(cell, shape):
    rng = np.random.default_rng(SEED)
    ids = rng.integers(len(PALETTE), size=tuple(n // c for n, c in zip(shape, cell)), dtype=np.uint8)
    for axis, size in enumerate(cell):
        ids = np.repeat(ids, size, axis=axis)
    return ids


def readback(mc, expected):
    # Include a one-block border to detect unintended writes outside the tile.
    end = tuple(base + size for base, size in zip(ORIGIN, expected.shape))
    values, names = mc.WorldReader().box(*(base - 1 for base in ORIGIN), *end)
    palette = {name: index for index, name in enumerate(PALETTE)}
    palette['minecraft:air'] = -1
    actual = np.array([palette.get(name, -2) for name in names], dtype=np.int8)[values]
    interior = actual[1:-1, 1:-1, 1:-1]
    mismatches = int(np.count_nonzero(interior != expected))
    border_written = int(np.count_nonzero(actual != -1) - np.count_nonzero(interior != -1))
    return {
        'matched_voxels': int(expected.size) - mismatches,
        'mismatched_voxels': mismatches,
        'border_non_air': border_written,
        'matched_fraction': 1 - mismatches / expected.size,
        'expected_sha256': sha256(expected.tobytes()).hexdigest(),
        'readback_sha256': sha256(interior.tobytes()).hexdigest(),
    }


@contextmanager
def time_job(mc, jobs, directory, *, detail, profile_save=False):
    """Observe production calls only in this process and keep phase timings disjoint."""
    seconds, counts = Counter(), Counter()
    info = {'seconds': seconds, 'counts': counts, 'save_samples': []}
    resume, place = jobs.Jobs.resume, jobs.Jobs._place
    load, settle = mc.loaded_area._load_chunks, jobs.Jobs._settle
    connect, status = mc.rcon, jobs.Jobs.status
    auth = mc.Rcon.__init__
    scope = local()
    detail_seconds, detail_counts = Counter(), Counter()
    info.update(detail_seconds=detail_seconds, detail_counts=detail_counts)
    phase = None
    flushed = False
    last_progress = perf_counter()

    def measured(key, function, *args, **kwargs):
        if not getattr(scope, 'worker', False):
            return function(*args, **kwargs)
        if key == 'sqlite_read':
            key = getattr(scope, 'cancel_read', None) or key
        started = perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            detail_seconds[key] += perf_counter() - started
            detail_counts[key] += 1

    class Cursor(sqlite3.Cursor):
        def fetchone(self):
            return measured('sqlite_read', super().fetchone)

        def fetchall(self):
            return measured('sqlite_read', super().fetchall)

    class Connection(sqlite3.Connection):
        def execute(self, sql, *args):
            key = {'SELECT': 'sqlite_read', 'INSERT': 'sqlite_write',
                   'UPDATE': 'sqlite_write'}.get(sql.split(None, 1)[0])
            execute = self.cursor(factory=Cursor).execute
            return measured(key, execute, sql, *args) if key else execute(sql, *args)

        def __exit__(self, exc_type, *args):
            if exc_type is None and self.in_transaction:
                return measured('sqlite_commit', super().__exit__, exc_type, *args)
            return super().__exit__(exc_type, *args)

    def open_db(*args, **kwargs):
        return original_connect(*args, factory=Connection, **kwargs)

    def timed_auth(connection, *args, **kwargs):
        key = {'load': 'rcon_handshake_load', 'settle': 'rcon_handshake_settle'}.get(
            phase, 'rcon_handshake_placement')
        measured(key, auth, connection, *args, **kwargs)

    def trace_read(read):
        def observed(*args):
            if not getattr(scope, 'worker', False) or sys._getframe(1).f_code.co_name != 'cancelled':
                return read(*args)
            key = 'sqlite_cancel_load' if phase == 'load' else 'sqlite_cancel_command'
            scope.cancel_read = key
            try:
                result = read(*args)
                detail_counts[key + '_queries'] += 1
                return result
            finally:
                scope.cancel_read = None
        return staticmethod(observed)

    def start_array(manager, *args, **kwargs):
        info['plan_start'] = perf_counter()
        return original_start(manager, *args, **kwargs)

    def timed_resume(manager, job_id):
        seconds['plan'] = perf_counter() - info.pop('plan_start')
        return resume(manager, job_id)

    def timed_place(manager, db, job_id, placement):
        started = perf_counter()
        scope.worker = True
        try:
            return place(manager, db, job_id, placement)
        finally:
            scope.worker = False
            seconds['worker'] = perf_counter() - started

    def timed_load(area, **kwargs):
        nonlocal phase
        started = perf_counter()
        phase = 'load'
        try:
            return load(area, **kwargs)
        finally:
            phase = None
            counts['load'] += 1
            seconds['load'] += perf_counter() - started

    def timed_settle(*args, **kwargs):
        nonlocal phase, flushed
        phase, flushed = 'settle', False
        try:
            return settle(*args, **kwargs)
        finally:
            phase = None

    def timed_connect():
        connection = connect()
        send = connection.command

        def timed_command(line):
            nonlocal flushed
            if line.startswith(('fill ', 'setblock ')):
                key = 'write'
            elif line.startswith('execute if block '):
                key = 'write_verify'
            elif line == 'save-all flush' and phase == 'settle':
                key = 'save_tickets' if flushed else 'save_geometry'
                flushed = True
            elif line.startswith('forceload ') and phase == 'settle':
                key = 'ticket_cleanup'
            else:
                return send(line)
            started = perf_counter()
            try:
                return send(line)
            finally:
                duration = perf_counter() - started
                seconds[key] += duration
                counts[key] += 1
                if profile_save and key in ('save_geometry', 'save_tickets'):
                    info['save_samples'].append((key, duration))

        connection.command = timed_command
        return connection

    def progress(manager, job_id):
        nonlocal last_progress
        result = status(manager, job_id)
        now = perf_counter()
        if now - last_progress >= 30:
            row = {'wall_since_last_snapshot_s': round(now - last_progress, 2),
                   'checkpoint': result['checkpoint'], 'total_commands': result['total_commands'],
                   'phase_seconds': {key: round(value, 3) for key, value in seconds.copy().items()},
                   'phase_counts': dict(counts.copy())}
            with (directory / 'progress.jsonl').open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(row) + '\n')
            print(json.dumps(row), flush=True)
            last_progress = now
        return result

    original_start = jobs.Jobs.start_array
    original_connect = sqlite3.connect
    with ExitStack() as stack:
        stack.enter_context(patch.object(jobs.Jobs, 'start_array', start_array))
        stack.enter_context(patch.object(jobs.Jobs, 'resume', timed_resume))
        stack.enter_context(patch.object(jobs.Jobs, '_place', timed_place))
        stack.enter_context(patch.object(jobs.Jobs, '_settle', staticmethod(timed_settle)))
        stack.enter_context(patch.object(jobs.Jobs, 'status', progress))
        stack.enter_context(patch.object(mc.loaded_area, '_load_chunks', timed_load))
        stack.enter_context(patch.object(mc, 'rcon', timed_connect))
        if detail:
            stack.enter_context(patch.object(mc.Rcon, '__init__', timed_auth))
            stack.enter_context(patch.object(sqlite3, 'connect', open_db))
            stack.enter_context(patch.object(jobs.Jobs, '_read', trace_read(jobs.Jobs._read)))
        yield info


def run_case(name, shape, destination, java, jar, eula, lab, batch, jobs, *, profile_save=False):
    directory = destination / name
    directory.mkdir()
    server = directory / 'server'
    server.mkdir()
    (server / 'jvm-temp').mkdir()
    (server / 'eula.txt').write_bytes(eula)
    mc = lab.mc
    mc.SERVER_DIR, lab.STATE = str(server), directory
    game, rcon = available_ports()
    props = mc.ensure_server_dir()
    props.update({'server-port': str(game), 'rcon.port': str(rcon), 'view-distance': '3',
                  'simulation-distance': '3', 'level-seed': str(SEED),
                  'enable-query': 'false', 'enable-management-server': 'false'})
    mc.write_props(props)

    expected = make_tile(CASES[name], shape)
    tile, palette = directory / 'tile.npy', directory / 'palette.json'
    np.save(tile, expected)
    palette.write_text(json.dumps(PALETTE), encoding='utf-8')
    baseline = {(ORIGIN[0] >> 4, ORIGIN[2] >> 4), (0, 0)}
    if profile_save:
        from save_flush_profile import prepare, summarize

        jvm_option, jfr, recording = prepare(java, directory)
    print(f'Starting {name} in {directory}', flush=True)
    with vanilla(mc, java, jar, directory, 'vanilla', jvm_options=(jvm_option,) if profile_save else ()):
        for x, z in sorted(baseline):
            assert mc.cmd(f'forceload add {x * 16} {z * 16}').startswith('Marked')
        assert tickets(mc) == baseline
        with time_job(mc, jobs, directory, detail=shape != SHAPE, profile_save=profile_save) as timing:
            started = perf_counter()
            code = batch.main([str(tile), str(palette), *map(str, ORIGIN), '--durable'])
            cli_seconds = perf_counter() - started
        final, = jobs.Jobs().list()
        assert code == 0 and final['state'] == 'completed', final
        assert final['checkpoint'] == final['total_commands'] == timing['counts']['write'], final
        assert not final['ticket_cleanup_pending'] and final['pending_until'] is None, final
        final_tickets = tickets(mc)
        # Read the actual Anvil files before stop can flush any other changes.
        started = perf_counter()
        accuracy = readback(mc, expected)
        readback_seconds = perf_counter() - started

    with vanilla(mc, java, jar, directory, 'restart'):
        restarted_tickets = tickets(mc)
        restarted_accuracy = readback(mc, expected)
    phases = ('plan', 'load', 'write', 'write_verify', 'save_geometry', 'save_tickets', 'ticket_cleanup')
    seconds, counts = timing['seconds'], timing['counts']
    seconds['worker_other'] = seconds['worker'] - sum(seconds[key] for key in phases[1:])
    report = {
        'case': name, 'version': VERSION, 'numpy': np.__version__, 'shape': expected.shape, 'origin': ORIGIN,
        'seed': SEED, 'cell': CASES[name], 'batch_size': jobs.BATCH_SIZE,
        'material_counts': dict(zip(PALETTE, np.bincount(expected.ravel(), minlength=len(PALETTE)).tolist())),
        'seconds': {key: round(seconds[key], 6) for key in (*phases, 'worker', 'worker_other')},
        'counts': {key: counts[key] for key in phases if key != 'plan'},
        'worker_detail_seconds': {key: round(value, 6) for key, value in timing['detail_seconds'].items()},
        'worker_detail_counts': dict(timing['detail_counts']),
        'cli_seconds': round(cli_seconds, 6), 'readback_seconds': round(readback_seconds, 6),
        'job': final, 'initial_tickets': sorted(baseline), 'final_tickets': sorted(final_tickets),
        'restarted_tickets': sorted(restarted_tickets), 'accuracy': accuracy,
        'restarted_accuracy': restarted_accuracy,
    }
    if profile_save:
        report['save_profile'] = summarize(jfr, recording, timing['save_samples'])
    (directory / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report), flush=True)
    assert accuracy['mismatched_voxels'] == accuracy['border_non_air'] == 0, accuracy
    assert restarted_accuracy == accuracy, restarted_accuracy
    assert final_tickets == restarted_tickets == baseline, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--java', type=Path, default=next(iter(sorted(INSTALL.glob('java25/*/bin/java.exe'))), None))
    parser.add_argument('--jar', type=Path, default=INSTALL / f'server-{VERSION}.jar')
    parser.add_argument('--eula', type=Path, default=INSTALL / 'toolchain-audit/instance/server/eula.txt')
    parser.add_argument('--case', nargs='+', choices=CASES, default=list(CASES))
    parser.add_argument('--short', action='store_true', help='measure 65,536 voxels over eight chunks')
    parser.add_argument('--profile-save', action='store_true', help='record Vanilla save phases with Java 25 JFR')
    args = parser.parse_args()
    if args.profile_save and not args.short:
        parser.error('--profile-save requires --short')
    if args.java is None:
        parser.error('Supply the Java executable with --java')
    eula = args.eula.read_bytes()
    if b'eula=true' not in eula.splitlines():
        parser.error('--eula must refer to an accepted local EULA')

    os.environ.update(MC_LAB_INSTANCE='main', LAB_MCB_SOURCE=str(ROOT))
    # The JVM runs from each disposable server directory. Keep native extraction
    # there too, including when the system-wide temp directory is restricted.
    java_options = os.environ.get('JDK_JAVA_OPTIONS', '')
    os.environ['JDK_JAVA_OPTIONS'] = f'{java_options} -Djava.io.tmpdir=jvm-temp -Djna.tmpdir=jvm-temp'
    import lab
    import batch
    import jobs

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    destination = Path(mkdtemp(prefix='batch-precision-', dir=EVIDENCE))
    print(f'Evidence in {destination}', flush=True)
    shape = (64, 32, 32) if args.short else SHAPE
    for name in args.case:
        run_case(name, shape, destination, args.java.resolve(), args.jar.resolve(), eula, lab, batch, jobs,
                 profile_save=args.profile_save)


if __name__ == '__main__':
    main()
