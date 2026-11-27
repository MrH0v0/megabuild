"""Measure and fault-test durable job save checkpoints on disposable Vanilla worlds."""

import argparse
from contextlib import closing
import json
from math import ceil
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import mkdtemp
from time import perf_counter

import numpy as np

from batch_precision_bench import CASES, SHAPE, make_tile, readback
from batch_recovery_probe import ORIGIN, PALETTE, SEED, expected_prefix, finish, launch, receipts
from job_recovery_probe import tickets, vanilla, wait_for
from maintainer_probe import EVIDENCE, INSTALL, ROOT, VERSION, available_ports


def fixture(directory, eula, *, sync=True):
    server = directory / 'server'
    server.mkdir(parents=True)
    (server / 'jvm-temp').mkdir()
    (server / 'eula.txt').write_bytes(eula)
    os.environ.update(MC_DIR=str(directory / 'game'), MC_SERVER_DIR=str(server), MC_VERSION=VERSION)
    # Read mc only after overriding the dedicated-server instance.
    import mc

    mc.SERVER_DIR = str(server)
    props = mc.ensure_server_dir()
    game, rcon = available_ports()
    props.update({'server-port': str(game), 'rcon.port': str(rcon), 'view-distance': '3',
                  'simulation-distance': '3', 'level-seed': str(SEED),
                  'sync-chunk-writes': str(sync).lower()})
    mc.write_props(props)
    return mc


def save_samples(directory, java, jar, eula, *, sync):
    mc = fixture(directory, eula, sync=sync)
    x0, y, z0 = ORIGIN
    points = [(x0 + 16 * x, z0 + 16 * z) for x in range(4) for z in range(2)]
    phases = ('clean', 'dirty_one', 'dirty_eight', 'stage_eight', 'drain_eight', 'rcon')
    timings = {name: [] for name in phases}

    with vanilla(mc, java, jar, directory, 'vanilla'):
        assert mc.cmd(f'forceload add {x0} {z0} {x0 + 63} {z0 + 31}').startswith('Marked')
        with closing(mc.rcon()) as r:
            for x, z in points:
                probe = f'execute if blocks {x} {y} {z} {x} {y} {z} {x} {y} {z} all'
                wait_for(lambda: r.command(probe).startswith('Test passed'), 40, 'profile chunk ready')

            def measure(phase, line, prefix):
                start = perf_counter()
                reply = r.command(line)
                timings[phase].append(perf_counter() - start)
                assert prefix in reply, reply

            def dirty(chunks, start_y, block):
                for x, z in chunks:
                    for height in range(start_y, start_y + 64 // len(chunks)):
                        reply = r.command(f'setblock {x} {height} {z} {block} strict')
                        assert reply.startswith('Changed the block'), reply

            mc.flush_world(r)
            for index in range(80):
                block = 'stone' if index % 2 else 'gold_block'
                measure('rcon', 'forceload query', 'force loaded chunk')
                measure('clean', 'save-all flush', 'Saved the game')
                dirty(points[:1], y, block)
                measure('dirty_one', 'save-all flush', 'Saved the game')
                dirty(points, y + 64, block)
                measure('dirty_eight', 'save-all flush', 'Saved the game')
                dirty(points, y + 80, block)
                measure('stage_eight', 'save-all', 'Saved the game')
                measure('drain_eight', 'save-all flush', 'Saved the game')
    timings['staged_eight_total'] = [a + b for a, b in zip(timings['stage_eight'], timings['drain_eight'])]
    report = {'sync_chunk_writes': sync, 'cycles': 80, 'warmup_cycles': 16, 'phases': {}}
    for name, samples in timings.items():
        measured = sorted(samples[16:])
        report['phases'][name] = {'median_ms': round(1000 * median(measured), 3),
                                  'p95_ms': round(1000 * measured[60], 3),
                                  'total_s': round(sum(measured), 6), 'samples_s': samples}
    return report


def cli_status(directory, job_id):
    proc = launch(directory, 'checkpoint-status', ('--status', job_id))
    return json.loads(finish(proc, directory, 'checkpoint-status'))


def crash_at_save(directory, server, label, cutoff, args, *, previous=None):
    start = perf_counter()
    worker = launch(directory, label, args, cutoff)
    try:
        def paused():
            if worker.poll() is not None:
                finish(worker, directory, label)
                raise AssertionError(f'{label} exited before it reached the save boundary')
            return (directory / f'{label}.fault-ready').exists()

        wait_for(paused, 120, label)
        submitted = json.loads((directory / f'{label}.stdout').read_text(encoding='utf-8').splitlines()[0])
        job_id = submitted['job_id']
        if previous is not None:
            assert job_id == previous
        status = cli_status(directory, job_id)
        assert status['state'] == 'running' and status['checkpoint'] == 64 and status['pending_until'] == 128
        assert status['ticket_cleanup_pending'], status
        confirmed = receipts(directory, label)
        assert len(confirmed) == cutoff
        server.kill()
        assert server.wait(timeout=30) != 0
        return job_id, confirmed, round(perf_counter() - start, 6)
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait(timeout=15)


def recovery(directory, java, jar, eula, *, sync, short, staged):
    mc = fixture(directory, eula, sync=sync)
    shape = (64, 32, 32) if short else SHAPE
    expected = make_tile(CASES['random'], shape)
    tile, palette = directory / 'tile.npy', directory / 'palette.json'
    np.save(tile, expected)
    palette.write_text(json.dumps(PALETTE), encoding='utf-8')
    active = (ORIGIN[0] >> 4, ORIGIN[2] >> 4)
    baseline = {(active[0], active[1] + 1), (0, 0)}
    leased = baseline | {active}
    phases = {}
    started = perf_counter()

    with vanilla(mc, java, jar, directory, 'before-save', allow_forced_exit=True) as server:
        for cx, cz in sorted(baseline):
            assert mc.cmd(f'forceload add {cx * 16} {cz * 16}').startswith('Marked')
        with closing(mc.rcon()) as r:
            mc.flush_world(r)
        job_id, initial, phases['submit_to_first_kill'] = crash_at_save(
            directory, server, 'before-save', 128, (tile, palette, *ORIGIN, '--durable'))

    # Recovery uses only the durable plan. Compare the full tile and its border
    # to the acknowledged prefix before starting the next Java process.
    tile.unlink()
    palette.unlink()
    prefix = expected_prefix(expected.shape, initial[:64])
    before = readback(mc, prefix)
    assert before['mismatched_voxels'] == before['border_non_air'] == 0, before
    durable_before = int(np.count_nonzero(prefix >= 0))
    with vanilla(mc, java, jar, directory, 'after-save', allow_forced_exit=True) as server:
        tickets_before = tickets(mc)
        assert tickets_before == leased, tickets_before
        status = cli_status(directory, job_id)
        assert (status['state'], status['checkpoint'], status['pending_until']) == ('interrupted', 64, 128), status
        _, replay, phases['resume_to_second_kill'] = crash_at_save(
            directory, server, 'after-save', 64, ('--resume', job_id), previous=job_id)
    assert [line for line, _ in replay] == [line for line, _ in initial[64:]], replay
    prefix = expected_prefix(expected.shape, initial)
    after = readback(mc, prefix)
    assert after['mismatched_voxels'] == after['border_non_air'] == 0, after

    with vanilla(mc, java, jar, directory, 'complete'):
        tickets_after = tickets(mc)
        assert tickets_after == leased, tickets_after
        status = cli_status(directory, job_id)
        assert (status['state'], status['checkpoint'], status['pending_until']) == ('interrupted', 64, 128), status
        print(f'Both forced restarts verified at checkpoint 64. Resuming {status["total_commands"]:,} commands.',
              flush=True)
        started_resume = perf_counter()
        proc = launch(directory, 'checkpoint-complete', ('--resume', job_id))
        final = json.loads(finish(proc, directory, 'checkpoint-complete', timeout=1800).splitlines()[-1])
        phases['final_resume'] = round(perf_counter() - started_resume, 6)
        assert final['state'] == 'completed' and final['checkpoint'] == final['total_commands'], final
        assert not final['ticket_cleanup_pending'] and final['pending_until'] is None, final
        assert tickets(mc) == baseline
        actual = readback(mc, expected)
        assert actual['mismatched_voxels'] == actual['border_non_air'] == 0, actual
    with vanilla(mc, java, jar, directory, 'verify-restart'):
        restarted_tickets = tickets(mc)
        assert restarted_tickets == baseline, restarted_tickets
        assert readback(mc, expected) == actual

    timings = json.loads((directory / 'checkpoint-complete-timings.json').read_text(encoding='utf-8'))
    assert timings['count']['placement'] == final['checkpoint'] - 64, timings
    checkpoints = ceil((final['checkpoint'] - 64) / 64)
    assert timings['count']['save_geometry'] == checkpoints, timings
    assert timings['count'].get('stage_geometry', 0) == (checkpoints if staged else 0), timings
    phases['end_to_end'] = round(perf_counter() - started, 6)
    return {'sync_chunk_writes': sync, 'staged': staged, 'version': VERSION, 'shape': shape, 'seed': SEED,
            'phases': phases,
            'before_save': {'checkpoint': 64, 'replay_from': 64, 'durable_cells': durable_before,
                            'after_restart_tickets': sorted(tickets_before)},
            'after_save': {'checkpoint': 64, 'replay_from': 64, 'durable_cells': int((prefix >= 0).sum()),
                           'after_restart_tickets': sorted(tickets_after)},
            'final': final, 'final_rcon': timings, 'accuracy': actual, 'original_tickets': sorted(baseline),
            'final_restart_tickets': sorted(restarted_tickets)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--java', type=Path, default=next(iter(INSTALL.glob('java25/*/bin/java.exe')), None))
    parser.add_argument('--jar', type=Path, default=INSTALL / f'server-{VERSION}.jar')
    parser.add_argument('--eula', type=Path, default=INSTALL / 'toolchain-audit/instance/server/eula.txt')
    parser.add_argument('--recover', choices=('sync-on', 'sync-off'), help='run the million-voxel fault probe')
    parser.add_argument('--short', action='store_true', help='use 65,536 voxels in the fault probe')
    parser.add_argument('--staged', action='store_true', help='try an ordinary save before each geometry flush')
    args = parser.parse_args()
    if not args.recover and (args.short or args.staged):
        parser.error('--short and --staged apply to the fault probe')
    eula = args.eula.read_bytes()
    if args.java is None or b'eula=true' not in eula.splitlines():
        parser.error('Supply Java and an accepted local EULA')
    sys.path.insert(0, str(ROOT / 'mcp_minecraft'))
    jvm_options = os.environ.get('JDK_JAVA_OPTIONS', '')
    os.environ['JDK_JAVA_OPTIONS'] = f'{jvm_options} -Djava.io.tmpdir=jvm-temp -Djna.tmpdir=jvm-temp'
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    directory = Path(mkdtemp(prefix='save-checkpoint-', dir=EVIDENCE))
    print(f'Evidence in {directory}', flush=True)
    if args.recover:
        os.environ['MCB_PROBE_STAGE_SAVES'] = str(int(args.staged))
        report = recovery(directory, args.java.resolve(), args.jar.resolve(), eula, sync=args.recover == 'sync-on',
                          short=args.short, staged=args.staged)
        (directory / 'recovery.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report), flush=True)
        return
    for name, sync in (('sync-on', True), ('sync-off', False)):
        report = save_samples(directory / name, args.java.resolve(), args.jar.resolve(), eula, sync=sync)
        (directory / f'{name}.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(name, {phase: data['median_ms'] for phase, data in report['phases'].items()}, flush=True)


if __name__ == '__main__':
    main()
