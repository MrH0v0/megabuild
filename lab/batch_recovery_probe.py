"""Crash and resume the batch CLI while filling an isolated mixed-material world."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp
import time

import numpy as np

from job_recovery_probe import tickets, vanilla, wait_for
from maintainer_probe import EVIDENCE, INSTALL, ROOT, VERSION, available_ports


ORIGIN = (-3840, 80, 3840)
CUTOFF = 1057
SEED = 2031
PALETTE = ['minecraft:' + name for name in (
    'stone', 'quartz_block', 'red_concrete', 'amethyst_block', 'orange_concrete',
    'cyan_concrete', 'gold_block', 'deepslate',
)]

RUN_BATCH = """
from contextlib import contextmanager
import json, os, runpy, sys, time
from pathlib import Path
from types import SimpleNamespace

root, evidence = map(Path, sys.argv[1:3])
label, cutoff = sys.argv[3], int(sys.argv[4])
sys.path.insert(0, str(root / 'mcp_minecraft'))
import mc

@contextmanager
def lifecycle_lock():
    with (Path(mc.SERVER_DIR) / 'probe-lifecycle.lock').open('a+b') as handle:
        with mc.worldfiles.file_lock(handle, shared=False):
            yield

sys.modules['lab'] = SimpleNamespace(mc=mc, MIN_Y=-64, MAX_Y=319, lifecycle_lock=lifecycle_lock)
save_boundary = {'before-save': 'before', 'after-save': 'after'}.get(label)
if label in ('initial', 'resume', 'checkpoint-complete') or save_boundary:
    original = mc.rcon
    count = 0
    last_flushed = 0
    stage = (save_boundary or label == 'checkpoint-complete') and os.environ.get('MCB_PROBE_STAGE_SAVES') == '1'
    receipt = None if label == 'checkpoint-complete' else (
        evidence / f'{label}-placements.jsonl').open('w', encoding='utf-8', buffering=1)
    seconds = dict()
    counts = dict()

    def pause(marker):
        (evidence / marker).touch()
        while True:
            time.sleep(.1)

    def record_timing(key, elapsed):
        if label == 'checkpoint-complete':
            seconds[key] = seconds.get(key, 0.0) + elapsed
            counts[key] = counts.get(key, 0) + 1

    def instrumented():
        connection = original()
        send = connection.command

        def traced(line):
            global count, last_flushed
            boundary = save_boundary and count == cutoff and line == 'save-all flush'
            if boundary and save_boundary == 'before':
                pause(f'{label}.fault-ready')
            if stage and line == 'save-all flush' and count > last_flushed:
                start = time.perf_counter()
                result = send('save-all')
                assert 'Saved the game' in result, result
                record_timing('stage_geometry', time.perf_counter() - start)
            start = time.perf_counter()
            reply = send(line)
            elapsed = time.perf_counter() - start
            if boundary and save_boundary == 'after':
                assert 'Saved the game' in reply, reply
                pause(f'{label}.fault-ready')
            if receipt is not None and line.startswith(('forceload add ', 'forceload remove ')):
                with (evidence / f'{label}-tickets.jsonl').open('a', encoding='utf-8') as out:
                    out.write(json.dumps([line, reply]) + '\\n')
            if line.startswith(('fill ', 'setblock ')) and line.endswith(' strict'):
                count += 1
                if receipt is not None:
                    receipt.write(json.dumps([line, reply]) + '\\n')
                if not save_boundary and count == cutoff:
                    pause('fault-ready')
                key = 'placement'
            elif line == 'save-all flush':
                key = 'save_geometry' if count > last_flushed else 'save_tickets_or_recovery'
                last_flushed = count
            elif line.startswith('forceload '):
                key = 'ticket_commands'
            else:
                key = 'other_rcon'
            record_timing(key, elapsed)
            if label == 'checkpoint-complete' and key == 'placement' and count % 65536 == 0:
                with (evidence / 'checkpoint-progress.jsonl').open('a', encoding='utf-8') as out:
                    out.write(json.dumps({'placements': count, 'seconds': seconds}) + '\\n')
            return reply

        connection.command = traced
        return connection

    mc.rcon = instrumented

script = str(root / 'lab/batch.py')
sys.argv = [script, *sys.argv[5:]]
try:
    runpy.run_path(script, run_name='__main__')
finally:
    if label == 'checkpoint-complete':
        (evidence / 'checkpoint-complete-timings.json').write_text(
            json.dumps({'seconds': seconds, 'count': counts}), encoding='utf-8')
"""


def launch(directory, label, args, cutoff=0):
    with (directory / f'{label}.stdout').open('w', encoding='utf-8') as out, \
            (directory / f'{label}.stderr').open('w', encoding='utf-8') as err:
        proc = subprocess.Popen(
            [sys.executable, '-X', 'utf8', '-u', '-c', RUN_BATCH, str(ROOT), str(directory),
             label, str(cutoff), *map(str, args)], stdout=out, stderr=err,
        )
    return proc


def finish(proc, directory, label, timeout=120):
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=15)
        raise
    if code:
        detail = (directory / f'{label}.stderr').read_text(encoding='utf-8')
        message = (directory / f'{label}.stdout').read_text(encoding='utf-8')
        raise RuntimeError(f'{label} exited with {code}: {message[-1500:]} {detail[-1500:]}')
    return (directory / f'{label}.stdout').read_text(encoding='utf-8')


def stop_at_fault(directory, args):
    started = time.perf_counter()
    proc = launch(directory, 'initial', [*args, '--durable'], CUTOFF)
    try:
        output = directory / 'initial.stdout'

        def submitted():
            if proc.poll() is not None:
                finish(proc, directory, 'initial')
                raise AssertionError('The durable CLI finished before the requested interruption')
            data = output.read_text(encoding='utf-8')
            return json.loads(data.splitlines()[0]) if '\n' in data else None

        initial = wait_for(submitted, 40, 'durable job ID')
        submit_seconds = time.perf_counter() - started
        wait_for(lambda: submitted() and (directory / 'fault-ready').exists(), 120, 'acknowledged fault boundary')
        return initial, submit_seconds, time.perf_counter() - started
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=15)


def receipts(directory, label):
    return [json.loads(line) for line in (directory / f'{label}-placements.jsonl').read_text().splitlines()]


def readback(mc, origin, expected, palette):
    end = tuple(a + size - 1 for a, size in zip(origin, expected.shape))
    values, names = mc.WorldReader().box(*origin, *end)
    indexes = {name: i for i, name in enumerate(palette)}
    indexes.setdefault('minecraft:air', -1)
    actual = np.array([indexes.get(name, -2) for name in names], dtype=np.int16)[values]
    mismatched = np.count_nonzero(actual != expected)
    assert not mismatched, f'{mismatched:,} voxels differ at {origin}'


def expected_prefix(shape, confirmed):
    expected = np.full(shape, -1, dtype=np.int16)
    for line, response in confirmed:
        command, *coords, material, strict = line.split()
        assert strict == 'strict' and response.startswith(('Successfully filled', 'Changed the block'))
        first = tuple(map(int, coords[:3]))
        last = tuple(map(int, coords[3:])) if command == 'fill' else first
        assert command in ('fill', 'setblock')
        relative = tuple(slice(a - base, b - base + 1) for a, b, base in zip(first, last, ORIGIN))
        assert all(0 <= span.start < span.stop <= size for span, size in zip(relative, shape))
        expected[relative] = PALETTE.index(material)
    return expected


def run(java, jar, eula, *, kill_server=False, random_short=False, guard=False):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    directory = Path(mkdtemp(prefix='batch-recovery-', dir=EVIDENCE))
    assert 'eula=true' in eula.read_text(encoding='utf-8').splitlines()
    with TemporaryDirectory(prefix='world-', dir=directory) as temp:
        server = Path(temp) / 'server'
        server.mkdir()
        (server / 'eula.txt').write_bytes(eula.read_bytes())
        os.environ.update(MC_DIR=str(Path(temp) / 'game'), MC_SERVER_DIR=str(server), MC_VERSION=VERSION,
                          MC_FLUSH_BEFORE_UNLOAD='1')
        sys.path.insert(0, str(ROOT / 'mcp_minecraft'))
        import mc

        game, rcon = available_ports()
        props = mc.ensure_server_dir()
        props.update({'server-port': str(game), 'rcon.port': str(rcon),
                      'view-distance': '3', 'simulation-distance': '3'})
        mc.write_props(props)
        shape = (64, 32, 32) if random_short else (128, 64, 128)
        cell = (1, 1, 1) if random_short else (8, 4, 8)
        rng = np.random.default_rng(SEED)
        array = rng.integers(len(PALETTE), size=tuple(size // step for size, step in zip(shape, cell)),
                             dtype=np.uint8)
        for axis, step in enumerate(cell):
            array = np.repeat(array, step, axis=axis)
        tile, colors = Path(temp) / 'tile.npy', Path(temp) / 'palette.json'
        np.save(tile, array)
        colors.write_text(json.dumps(PALETTE), encoding='utf-8')
        # The short random plan reaches the fault in its first chunk. Reserve
        # another in-bounds chunk so the active ticket there belongs to the job.
        baseline = {(ORIGIN[0] >> 4, (ORIGIN[2] >> 4) + int(random_short)), (0, 0)}

        with vanilla(mc, java, jar, directory, 'vanilla-before', allow_forced_exit=kill_server) as proc:
            for cx, cz in baseline:
                assert mc.cmd(f'forceload add {cx * 16} {cz * 16}').startswith('Marked')
            assert tickets(mc) == baseline
            small = np.array([[[0]], [[1]]], dtype=np.uint8)
            sync_tile = Path(temp) / 'sync.npy'
            np.save(sync_tile, small)
            sync_args = (sync_tile, colors, 0, 75, 0)
            sync = json.loads(finish(launch(directory, 'sync', sync_args), directory, 'sync'))
            assert sync['commands'] == 2 and sync['error_count'] == 0
            mc.cmd('save-all flush')
            readback(mc, sync_args[2:], small, PALETTE)
            assert tickets(mc) == baseline
            placement_args = (tile, colors, *ORIGIN)
            if guard:
                position = ' '.join(map(str, ORIGIN))
                probe = f'execute if blocks {position} {position} {position} all'
                # With a short random tile the baseline ticket is in the second
                # chunk. Use its exact coordinates for the read readiness probe.
                if random_short:
                    position = f'{ORIGIN[0]} {ORIGIN[1]} {ORIGIN[2] + 16}'
                    probe = f'execute if blocks {position} {position} {position} all'
                wait_for(lambda: mc.cmd(probe).startswith('Test passed'), 30, 'reserved chunk')
                end = tuple(start + size - 1 for start, size in zip(ORIGIN, array.shape))
                preview = mc.render_view(*ORIGIN, *end, view='top', max_px=32)[2]
                placement_args += ('--expected-revision', preview['world_revision'])
            started = time.perf_counter()
            initial, submit_seconds, initial_seconds = stop_at_fault(directory, placement_args)
            killed = time.perf_counter()
            job_id = initial['job_id']
            crash = json.loads(finish(launch(directory, 'status', ('--status', job_id)), directory, 'status'))
            partial = receipts(directory, 'initial')
            assert len(partial) == CUTOFF
            checkpoint = crash['checkpoint']
            assert crash['state'] == 'interrupted' and crash['ticket_cleanup_pending']
            assert 0 < checkpoint < len(partial) <= crash['pending_until'] < crash['total_commands']
            orphaned = tickets(mc)
            assert baseline < orphaned
            retained = tuple(int(partial[checkpoint][0].split()[axis]) >> 4 for axis in (1, 3))
            last_saved = tuple(int(partial[checkpoint - 1][0].split()[axis]) >> 4 for axis in (1, 3))
            assert retained == last_saved and retained in orphaned - baseline
            lines = (directory / 'initial-tickets.jsonl').read_text(encoding='utf-8').splitlines()
            x, z = (coordinate * 16 for coordinate in retained)
            assert sum(json.loads(line)[0] == f'forceload add {x} {z} {x + 15} {z + 15}' for line in lines) == 1
            print(f'Interrupted after {len(partial)} responses at checkpoint {checkpoint}', flush=True)
            if kill_server:
                proc.kill()
                assert proc.wait(timeout=30) != 0

        prefix = expected_prefix(array.shape, partial[:checkpoint] if kill_server else partial)
        readback(mc, ORIGIN, prefix, PALETTE)
        # Restart uses the durable plan even after the original inputs are gone.
        tile.unlink()
        colors.unlink()
        with vanilla(mc, java, jar, directory, 'vanilla-resume'):
            restarted_tickets = tickets(mc)
            assert restarted_tickets == (baseline | {retained} if kill_server else orphaned)
            resume_started = time.perf_counter()
            final = json.loads(finish(launch(directory, 'resume', ('--resume', job_id)),
                                      directory, 'resume', timeout=180).splitlines()[-1])
            resume_seconds = time.perf_counter() - resume_started
            assert final['state'] == 'completed' and not final['ticket_cleanup_pending']
            assert final['checkpoint'] == crash['total_commands']
            resumed = receipts(directory, 'resume')
            assert len(resumed) == final['checkpoint'] - checkpoint
            replay = len(partial) - checkpoint
            assert [line for line, _ in resumed[:replay]] == [line for line, _ in partial[checkpoint:]]
            assert tickets(mc) == baseline
        with vanilla(mc, java, jar, directory, 'vanilla-final-check'):
            assert tickets(mc) == baseline
        readback(mc, ORIGIN, array, PALETTE)
        report = {
            'version': VERSION, 'job_id': job_id, 'shape': list(array.shape),
            'solid_voxels': int(array.size), 'material_counts': dict(zip(PALETTE, np.bincount(array.ravel()).tolist())),
            'seed': SEED, 'material_cell_shape': cell,
            'guarded_first_write': guard,
            'total_commands': final['checkpoint'], 'checkpoint_before_crash': checkpoint,
            'acknowledged_before_crash': len(partial), 'cells_written_before_resume': int((prefix >= 0).sum()),
            'abrupt_server_exit': kill_server, 'ticket_reused_across_checkpoint': retained,
            'replayed_commands': replay, 'commands_on_resume': len(resumed), 'mismatched_voxels': 0,
            'original_tickets': sorted(baseline), 'temporary_tickets_after_crash': sorted(orphaned - baseline),
            'tickets_before_resume': sorted(restarted_tickets),
            'tickets_after_final_restart': sorted(baseline), 'sync_smoke': sync,
            'submit_seconds': round(submit_seconds, 3), 'submit_to_fault_seconds': round(initial_seconds, 3),
            'fault_to_resume_seconds': round(resume_started - killed, 3),
            'resume_seconds': round(resume_seconds, 3),
            'active_batch_seconds': round(initial_seconds + resume_seconds, 3),
            'end_to_end_seconds': round(time.perf_counter() - started, 3),
        }
        (directory / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(dict(report, evidence=str(directory))), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--java', type=Path, default=next(iter(INSTALL.glob('java25/*/bin/java.exe')), None))
    parser.add_argument('--jar', type=Path, default=INSTALL / f'server-{VERSION}.jar')
    parser.add_argument('--eula', type=Path, default=INSTALL / 'toolchain-audit/instance/server/eula.txt')
    parser.add_argument('--kill-server', action='store_true',
                        help='also terminate the disposable JVM without a final save')
    parser.add_argument('--random-short', action='store_true',
                        help='recover a 65,536-voxel tile with independently random materials')
    parser.add_argument('--guard', action='store_true', help='require a preview revision for the first write')
    args = parser.parse_args()
    if args.java is None:
        parser.error('Supply the Java executable with --java')
    run(args.java.resolve(), args.jar.resolve(), args.eula.resolve(), kill_server=args.kill_server,
        random_short=args.random_short, guard=args.guard)
