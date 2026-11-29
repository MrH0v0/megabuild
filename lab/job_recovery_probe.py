"""Verify cancellation, process restart and RCON recovery on a disposable Minecraft world."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Empty, Queue
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

from maintainer_probe import EVIDENCE, INSTALL, ROOT, VERSION, available_ports


CONTROLLER = """
import json, socket, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import mc, mcp_server
trace, gate, cutoff = Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4])
blocked_port, restored = int(sys.argv[5]), Path(sys.argv[6])
original = mc.rcon
number = 0
connected = 0
def instrumented():
    global connected
    if blocked_port and gate.exists() and not restored.exists():
        return mc.Rcon('127.0.0.1', blocked_port, mc.read_props()['rcon.password'], timeout=.5)
    connection = original()
    connected += 1
    connection_id = connected
    command = connection.command
    def observed(line):
        global number
        reply = command(line)
        if line.startswith(('setblock ', 'fill ')) and line.endswith(' strict'):
            number += 1
            with trace.open('a', encoding='utf-8') as out:
                out.write(json.dumps({'line': line, 'reply': reply, 'connection': connection_id}) + '\\n')
            if number == cutoff:
                while not gate.exists():
                    time.sleep(.025)
                if blocked_port and not restored.exists():
                    connection.s.shutdown(socket.SHUT_RDWR)
        return reply
    connection.command = observed
    return connection
mc.rcon = instrumented
mcp_server.main()
"""


@contextmanager
def vanilla(mc, java, jar, logs, label, *, allow_forced_exit=False, jvm_options=()):
    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    with (logs / f'{label}.log').open('wb') as out:
        proc = subprocess.Popen(
            [str(java), '-Xms512M', '-Xmx1536M', '-XX:ActiveProcessorCount=2', *jvm_options,
             '-jar', str(jar), '--nogui'],
            cwd=mc.SERVER_DIR, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, **flags,
        )
        try:
            def ready():
                if proc.poll() is not None:
                    raise RuntimeError(f'Vanilla exited with code {proc.returncode}')
                return mc.is_running()

            wait_for(ready, 90, 'Vanilla startup')
            yield proc
            if allow_forced_exit and proc.poll() is not None:
                return
            assert mc.stop() == 'stopped'
            assert proc.wait(timeout=25) == 0
        finally:
            if proc.poll() is None:
                try:
                    if mc.is_running():
                        mc.cmd('stop')
                    proc.wait(timeout=15)
                except (OSError, mc.RconError, subprocess.TimeoutExpired):
                    proc.kill()
                    proc.wait(timeout=10)


class Controller:
    def __init__(self, directory, label, cutoff=0, *, blocked_port=0):
        self.trace = directory / f'{label}.jsonl'
        self.gate = directory / f'{label}.continue'
        self.restored = directory / f'{label}.reconnect'
        self.err = (directory / f'{label}.stderr').open('w', encoding='utf-8')
        self.proc = subprocess.Popen(
            [sys.executable, '-X', 'utf8', '-u', '-c', CONTROLLER, str(ROOT / 'mcp_minecraft'),
             str(self.trace), str(self.gate), str(cutoff), str(blocked_port), str(self.restored)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.err, text=True, encoding='utf-8',
        )
        self.responses = Queue()
        self.number = 0
        Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.proc.stdout:
            self.responses.put(json.loads(line))
        self.responses.put(None)

    def request(self, method, params):
        self.number += 1
        self.proc.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': self.number, 'method': method,
                                          'params': params}) + '\n')
        self.proc.stdin.flush()
        try:
            response = self.responses.get(timeout=30)
        except Empty as exc:
            raise RuntimeError(f'Controller timed out: {method}') from exc
        assert response is not None and response['id'] == self.number, response
        return response

    def __enter__(self):
        initialized = self.request('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                                  'clientInfo': {'name': 'job-recovery-probe', 'version': '1'}})
        assert 'result' in initialized
        return self

    def __exit__(self, *exc):
        self.gate.touch()
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                assert self.proc.wait(timeout=10) == 0
            except subprocess.TimeoutExpired:
                self.crash()
        if not self.proc.stdin.closed:
            self.proc.stdin.close()
        self.proc.stdout.close()
        self.err.close()

    def crash(self):
        self.proc.kill()
        self.proc.wait(timeout=10)

    def call(self, name, **arguments):
        response = self.request('tools/call', {'name': name, 'arguments': arguments})
        result = response['result']
        assert not result['isError'], result
        return json.loads(result['content'][0]['text'])

    def trace_rows(self):
        if not self.trace.exists():
            return []
        return [json.loads(line) for line in self.trace.read_text(encoding='utf-8').splitlines() if line.endswith('}')]

    def state(self, job_id, expected):
        def check():
            value = self.call('job_status', job_id=job_id)
            assert value['state'] != 'failed', value
            return value if value['state'] == expected else None

        return wait_for(check, 60, expected)


def wait_for(check, timeout, description):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(.05)
    raise AssertionError(f'Timed out waiting for {description}')


def operations(z):
    palette = ('minecraft:gold_block', 'minecraft:diamond_block', 'minecraft:emerald_block')
    result = []
    for i in range(160):
        x, z1 = (i // 32 - 2) * 16 + i % 16, z + i % 32 // 16
        operation = {'from': [x, 80, z1], 'block': palette[i % len(palette)]}
        if i % 3 == 0:
            operation['to'] = [x, 81, z1]
        result.append(operation)
    return result


def tickets(mc):
    connection = mc.rcon()
    try:
        return mc.forced_chunks(connection)
    finally:
        connection.close()


def verify_blocks(mc, plan, written):
    reader = mc.WorldReader()
    count = 0
    for index, operation in enumerate(plan):
        x, y, z = operation['from']
        for test_y in range(y, operation.get('to', operation['from'])[1] + 1):
            actual = reader.block(x, test_y, z)
            expected = operation['block'] if index < written else 'minecraft:air'
            assert (actual or 'minecraft:air') == expected, ((x, test_y, z), actual, expected)
            count += 1
    return count


def verify_link_recovery(mc, directory, baseline):
    plan = operations(640)
    # Reserve a loopback port without listening so fresh connections fail until
    # the controller is pointed back at the disposable Minecraft server.
    with socket.socket() as offline:
        offline.bind(('127.0.0.1', 0))
        with Controller(directory, 'rcon-disconnect', cutoff=70, blocked_port=offline.getsockname()[1]) as agent:
            job_id = agent.call('job_start', operations=plan)['job_id']
            wait_for(lambda: len(agent.trace_rows()) == 70, 60, '70 acknowledged placements on the same connection')
            before = agent.trace_rows()
            prior_connections = {row['connection'] for row in before}
            assert len(prior_connections) == 1, prior_connections
            in_flight = agent.call('job_status', job_id=job_id)
            assert in_flight['checkpoint'] == 64 and in_flight['pending_until'] == 128, in_flight
            held = tickets(mc)
            assert held > baseline
            agent.gate.touch()

            def stopped():
                status = agent.call('job_status', job_id=job_id)
                return status if status['state'] in ('failed', 'interrupted') else None

            dropped = wait_for(stopped, 30, 'job stopped on lost RCON connection')
            assert dropped['checkpoint'] == 64 and dropped['pending_until'] == 128, dropped
            assert dropped['ticket_cleanup_pending'] and dropped['error'], dropped
            assert agent.request('ping', {})['result'] == {}
            assert tickets(mc) == held
            verify_blocks(mc, plan, written=64)

            agent.restored.touch()
            agent.call('job_resume', job_id=job_id)
            completed = agent.state(job_id, 'completed')
            assert completed['checkpoint'] == len(plan) and not completed['ticket_cleanup_pending'], completed
            resumed = agent.trace_rows()[len(before):]
            assert len(resumed) == len(plan) - 64
            assert [row['line'] for row in resumed[:6]] == [row['line'] for row in before[64:]]
            resumed_connections = {row['connection'] for row in resumed}
            assert len(resumed_connections) == 1 and prior_connections.isdisjoint(resumed_connections)
            assert tickets(mc) == baseline
            return {
                'acknowledged_before_disconnect': len(before), 'checkpoint': dropped['checkpoint'],
                'state_on_disconnect': dropped['state'], 'writes_on_resume': len(resumed),
                'replayed_commands': len(before) - dropped['checkpoint'],
                'placement_connections_before_disconnect': sorted(prior_connections),
                'placement_connections_on_resume': sorted(resumed_connections),
                'tickets_held_while_disconnected': sorted(held),
                'final_tickets': sorted(baseline), 'cells_checked': verify_blocks(mc, plan, written=len(plan)),
            }


def run(java, jar, eula):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    run_dir = EVIDENCE / ('jobs-' + time.strftime('%Y%m%d-%H%M%S'))
    run_dir.mkdir()
    assert 'eula=true' in eula.read_text(encoding='utf-8').splitlines()
    with TemporaryDirectory(prefix='fixture-', dir=run_dir) as scratch:
        base = Path(scratch)
        server = base / 'server'
        server.mkdir()
        (server / 'eula.txt').write_bytes(eula.read_bytes())
        os.environ.update(MC_DIR=str(base / 'game'), MC_SERVER_DIR=str(server), MC_VERSION=VERSION)
        sys.path.insert(0, str(ROOT / 'mcp_minecraft'))
        import mc

        game_port, rcon_port = available_ports()
        properties = mc.ensure_server_dir()
        properties.update({'server-port': str(game_port), 'rcon.port': str(rcon_port),
                           'view-distance': '3', 'simulation-distance': '3'})
        mc.write_props(properties)
        cancelled_plan, crashed_plan = operations(512), operations(576)
        baseline = {(-2, 32), (-2, 36), (64, 32)}
        with vanilla(mc, java, jar, run_dir, 'vanilla-before'):
            for cx, cz in baseline:
                assert mc.cmd(f'forceload add {cx * 16} {cz * 16}').startswith('Marked')
            assert tickets(mc) == baseline
            with Controller(run_dir, 'cancel-in-flight', cutoff=70) as agent:
                job_id = agent.call('job_start', operations=cancelled_plan)['job_id']
                wait_for(lambda: len(agent.trace_rows()) == 70, 60, '70 acknowledged placements')
                in_flight = agent.call('job_status', job_id=job_id)
                assert in_flight['checkpoint'] == 64 and in_flight['pending_until'] == 128, in_flight
                assert len(tickets(mc) - baseline) > 0
                assert agent.request('ping', {})['result'] == {}
                with Controller(run_dir, 'cancel-from-another-process') as caller:
                    assert caller.proc.pid != agent.proc.pid
                    assert caller.call('job_cancel', job_id=job_id)['state'] == 'cancelling'
                agent.gate.touch()
                cancelled = agent.state(job_id, 'cancelled')
                assert cancelled['checkpoint'] == 70 and not cancelled['ticket_cleanup_pending'], cancelled
                cancelled_cells = verify_blocks(mc, cancelled_plan, written=70)
                assert tickets(mc) == baseline
            with Controller(run_dir, 'resume-cancelled') as agent:
                agent.call('job_resume', job_id=job_id)
                resumed = agent.state(job_id, 'completed')
                assert resumed['checkpoint'] == 160 and len(agent.trace_rows()) == 90, resumed
                assert tickets(mc) == baseline
                verify_blocks(mc, cancelled_plan, written=160)

            with Controller(run_dir, 'crash-in-flight', cutoff=73) as agent:
                job_id = agent.call('job_start', operations=crashed_plan)['job_id']
                wait_for(lambda: len(agent.trace_rows()) == 73, 60, '73 acknowledged placements')
                assert agent.call('job_status', job_id=job_id)['checkpoint'] == 64
                before_kill = tickets(mc)
                assert len(before_kill - baseline) > 0
                agent.crash()
            with Controller(run_dir, 'inspect-crash') as agent:
                interrupted = agent.call('job_status', job_id=job_id)
                assert interrupted['state'] == 'interrupted' and interrupted['checkpoint'] == 64, interrupted
                assert interrupted['ticket_cleanup_pending'] and interrupted['pending_until'] == 128
                assert any(job['job_id'] == job_id for job in agent.call('job_list'))
            assert tickets(mc) == before_kill
        verify_blocks(mc, crashed_plan, written=73)
        with vanilla(mc, java, jar, run_dir, 'vanilla-restart'):
            assert tickets(mc) == before_kill
            with Controller(run_dir, 'resume-crashed') as agent:
                agent.call('job_resume', job_id=job_id)
                completed = agent.state(job_id, 'completed')
                assert completed['checkpoint'] == 160 and not completed['ticket_cleanup_pending'], completed
                replay = agent.trace_rows()
                assert len(replay) == 96
                assert [row['line'] for row in replay[:9]] == [
                    json.loads(line)['line'] for line in (run_dir / 'crash-in-flight.jsonl').read_text().splitlines()[64:]
                ]
            assert tickets(mc) == baseline
            link = verify_link_recovery(mc, run_dir, baseline)
        with vanilla(mc, java, jar, run_dir, 'vanilla-ticket-readback'):
            assert tickets(mc) == baseline
        crash_cells = verify_blocks(mc, crashed_plan, written=160)
        verify_blocks(mc, cancelled_plan, written=160)
        verify_blocks(mc, operations(640), written=160)
        report = {'minecraft': VERSION, 'cancel_checkpoint': cancelled['checkpoint'],
                  'cancel_cells_checked': cancelled_cells, 'cancel_resume_commands': 90,
                  'cancel_requested_by_separate_process': True,
                  'crash_checkpoint': interrupted['checkpoint'], 'crash_acknowledged': 73,
                  'crash_resume_commands': len(replay), 'crash_cells_checked': crash_cells,
                  'rcon_disconnect': link,
                  'preexisting_tickets': sorted(baseline), 'crash_orphan_tickets': sorted(before_kill - baseline),
                  'final_tickets_after_second_vanilla_restart': sorted(baseline)}
        (run_dir / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(dict(report, evidence=str(run_dir))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--java', type=Path, default=next(iter(INSTALL.glob('java25/*/bin/java.exe')), None))
    parser.add_argument('--jar', type=Path, default=INSTALL / f'server-{VERSION}.jar')
    parser.add_argument('--eula', type=Path, default=INSTALL / 'toolchain-audit/instance/server/eula.txt')
    args = parser.parse_args()
    if args.java is None:
        parser.error('Supply the Java executable with --java')
    run(args.java.resolve(), args.jar.resolve(), args.eula.resolve())
