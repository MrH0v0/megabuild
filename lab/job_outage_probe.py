"""Verify durable jobs across abrupt server loss and RCON link loss.

The probe starts a disposable Minecraft 26.3 world on a dynamic loopback port and:
  1. hard-kills the JVM mid-batch (power loss with unwritten blocks),
  2. hard-kills the JVM inside the settle window (blocks and tickets flushed, checkpoint not advanced),
  3. cuts the RCON transport under a running server, then restores it,
  4. hard-kills the JVM again after the last job and checks ticket persistence.

Every case measures how many plan operations are durable on disk, resumes, and compares the world and
the force-load tickets against the plan. Results go to mcserver/maintainer-audit/outage-*/.
"""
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
from job_recovery_probe import operations, tickets, verify_blocks, wait_for


CONTROLLER = r'''
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import mc, mcp_server
trace, gate, flush_gate = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[7])
command_cutoff, flush_cutoff, relay_port = int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6])
number = 0
direct = mc.rcon
def linked():
    if not relay_port:
        return direct()
    return mc.Rcon('127.0.0.1', relay_port, mc.read_props()['rcon.password'])
def observed_connection():
    connection = linked()
    command = connection.command
    def observed(line):
        global number
        reply = command(line)
        if line.startswith(('setblock ', 'fill ')) and line.endswith(' strict'):
            number += 1
            with trace.open('a', encoding='utf-8') as out:
                out.write(json.dumps({'line': line, 'reply': reply}) + '\n')
            if number == command_cutoff:
                while not gate.exists():
                    time.sleep(.025)
        return reply
    connection.command = observed
    return connection
mc.rcon = observed_connection
if flush_cutoff:
    original_flush = mc.flush_world
    seen = {'count': 0}
    def observed_flush(connection):
        result = original_flush(connection)
        seen['count'] += 1
        if seen['count'] == flush_cutoff:
            flush_gate.touch()
            while True:
                connection.command('list')
                time.sleep(.05)
        return result
    mc.flush_world = observed_flush
mcp_server.main()
'''


class Agent:
    """MCP server process whose RCON calls can be traced, gated and routed through a relay."""

    def __init__(self, directory, label, *, command_cutoff=0, flush_cutoff=0, relay_port=0):
        self.trace = directory / f'{label}.jsonl'
        self.gate = directory / f'{label}.continue'
        self.flush_gate = directory / f'{label}.flushed'
        self.err = (directory / f'{label}.stderr').open('w', encoding='utf-8')
        self.proc = subprocess.Popen(
            [sys.executable, '-X', 'utf8', '-u', '-c', CONTROLLER, str(ROOT / 'mcp_minecraft'),
             str(self.trace), str(self.gate), str(command_cutoff), str(flush_cutoff), str(relay_port),
             str(self.flush_gate)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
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
                                                  'clientInfo': {'name': 'job-outage-probe', 'version': '1'}})
        assert 'result' in initialized
        return self

    def __exit__(self, *exc):
        self.gate.touch()
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                assert self.proc.wait(timeout=15) == 0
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
        return [json.loads(line) for line in self.trace.read_text(encoding='utf-8').splitlines()
                if line.endswith('}')]

    def state(self, job_id, expected, timeout=90):
        def check():
            value = self.call('job_status', job_id=job_id)
            assert value['state'] != 'failed', value
            return value if value['state'] == expected else None

        return wait_for(check, timeout, expected)


class Relay:
    """Loopback TCP relay in front of RCON whose link can be cut and reopened."""

    def __init__(self, upstream):
        self.upstream = upstream
        self.port = 0
        self.listener = None
        self.pairs = []
        self.running = False

    def start(self):
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('127.0.0.1', self.port))
        listener.listen(16)
        self.port = listener.getsockname()[1]
        self.listener = listener
        self.running = True
        Thread(target=self._serve, args=(listener,), daemon=True).start()

    def _serve(self, listener):
        while self.running:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            try:
                server = socket.create_connection(('127.0.0.1', self.upstream), timeout=5)
            except OSError:
                client.close()
                continue
            self.pairs.append((client, server))
            Thread(target=self._pump, args=(client, server), daemon=True).start()
            Thread(target=self._pump, args=(server, client), daemon=True).start()

    @staticmethod
    def _pump(source, sink):
        try:
            while chunk := source.recv(65_536):
                sink.sendall(chunk)
        except OSError:
            pass
        finally:
            for half in (source, sink):
                try:
                    half.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def cut(self):
        self.running = False
        if self.listener is not None:
            try:
                self.listener.close()
            except OSError:
                pass
            self.listener = None
        for pair in self.pairs:
            for half in pair:
                try:
                    half.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    half.close()
                except OSError:
                    pass
        self.pairs.clear()


@contextmanager
def server(mc, java, jar, logs, label, timeout=150):
    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    with (logs / f'{label}.log').open('wb') as out:
        proc = subprocess.Popen(
            [str(java), '-Xms512M', '-Xmx1536M', '-XX:ActiveProcessorCount=2', '-jar', str(jar), '--nogui'],
            cwd=mc.SERVER_DIR, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, **flags,
        )
        try:
            def ready():
                if proc.poll() is not None:
                    raise RuntimeError(f'Vanilla exited with code {proc.returncode}')
                return mc.is_running()

            wait_for(ready, timeout, f'Vanilla startup for {label}')
            yield proc
        finally:
            if proc.poll() is None:
                try:
                    if mc.is_running():
                        mc.cmd('stop')
                    proc.wait(timeout=60)
                except (OSError, mc.RconError, subprocess.TimeoutExpired):
                    hard_kill(proc)


def hard_kill(proc):
    """Terminate without a shutdown hook: no world save, no ticket release."""
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=30)


def applied(mc, plan):
    """Number of leading plan operations that are durable in the stored world."""
    reader = mc.WorldReader()
    for index, operation in enumerate(plan):
        x, y, z = operation['from']
        for test_y in range(y, operation.get('to', operation['from'])[1] + 1):
            actual = reader.block(x, test_y, z) or 'minecraft:air'
            if actual != operation['block']:
                return index
    return len(plan)


def run(java, jar, eula):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    run_dir = EVIDENCE / ('outage-' + time.strftime('%Y%m%d-%H%M%S'))
    run_dir.mkdir()
    assert 'eula=true' in eula.read_text(encoding='utf-8').splitlines()
    with TemporaryDirectory(prefix='fixture-', dir=run_dir) as scratch:
        base = Path(scratch)
        server_dir = base / 'server'
        server_dir.mkdir()
        (server_dir / 'eula.txt').write_bytes(eula.read_bytes())
        os.environ.update(MC_DIR=str(base / 'game'), MC_SERVER_DIR=str(server_dir), MC_VERSION=VERSION)
        sys.path.insert(0, str(ROOT / 'mcp_minecraft'))
        import mc

        game_port, rcon_port = available_ports()
        properties = mc.ensure_server_dir()
        properties.update({'server-port': str(game_port), 'rcon.port': str(rcon_port),
                           'view-distance': '3', 'simulation-distance': '3'})
        mc.write_props(properties)
        plans = {'power_mid_batch': operations(512), 'power_settle_window': operations(576),
                 'link_loss': operations(640)}
        baseline = {(-2, 32), (-2, 36), (64, 32)}
        report = {'minecraft': VERSION, 'plans': {name: len(plan) for name, plan in plans.items()}}
        timings = {}

        # 1. Power loss mid-batch: acknowledged blocks are still in memory only.
        phase = time.monotonic()
        with server(mc, java, jar, run_dir, 'vanilla-1') as proc:
            for cx, cz in baseline:
                assert mc.cmd(f'forceload add {cx * 16} {cz * 16}').startswith('Marked')
            assert tickets(mc) == baseline
            with Agent(run_dir, 'power-mid-batch', command_cutoff=73) as agent:
                first_job = agent.call('job_start', operations=plans['power_mid_batch'])['job_id']
                wait_for(lambda: len(agent.trace_rows()) == 73, 90, '73 acknowledged placements')
                in_flight = agent.call('job_status', job_id=first_job)
                assert in_flight['checkpoint'] == 64 and in_flight['pending_until'] == 128, in_flight
                live_tickets = tickets(mc)
                assert len(live_tickets - baseline) > 0
                hard_kill(proc)
                wait_for(lambda: proc.poll() is not None, 30, 'JVM exit')
        durable = applied(mc, plans['power_mid_batch'])
        assert 64 <= durable <= 73, durable
        report['power_mid_batch'] = {'acknowledged': 73, 'checkpoint': 64, 'durable_operations': durable,
                                     'live_tickets': sorted(live_tickets)}
        timings['power_mid_batch'] = round(time.monotonic() - phase, 1)

        # 2. Restart, replay the unconfirmed batch, then die inside the settle window.
        phase = time.monotonic()
        with server(mc, java, jar, run_dir, 'vanilla-2') as proc:
            orphan_tickets = tickets(mc)
            assert baseline <= orphan_tickets
            with Agent(run_dir, 'resume-mid-batch') as agent:
                interrupted = agent.call('job_status', job_id=first_job)
                assert interrupted['state'] == 'interrupted', interrupted
                assert interrupted['checkpoint'] == 64 and interrupted['ticket_cleanup_pending'], interrupted
                agent.call('job_resume', job_id=first_job)
                completed = agent.state(first_job, 'completed')
                assert completed['checkpoint'] == 160 and not completed['ticket_cleanup_pending'], completed
                assert len(agent.trace_rows()) == 96
            assert tickets(mc) == baseline
            report['power_mid_batch'].update({'orphan_tickets': sorted(orphan_tickets),
                                              'tickets_lost_on_power_loss': not (orphan_tickets - baseline),
                                              'resume_commands': 96})

            with Agent(run_dir, 'power-settle-window', flush_cutoff=3) as agent:
                second_job = agent.call('job_start', operations=plans['power_settle_window'])['job_id']
                wait_for(lambda: agent.flush_gate.exists(), 120, 'block flush of the second batch')
                hard_kill(proc)
                wait_for(lambda: proc.poll() is not None, 30, 'JVM exit')
        verify_blocks(mc, plans['power_mid_batch'], written=160)
        settle_durable = applied(mc, plans['power_settle_window'])
        assert settle_durable == 128, settle_durable
        report['power_settle_window'] = {'acknowledged': 128, 'checkpoint': 64,
                                         'durable_operations': settle_durable,
                                         'cells_checked': 214}
        timings['power_settle_window'] = round(time.monotonic() - phase, 1)

        # 3. Restart with persisted tickets, recover them, then cut the live RCON link.
        phase = time.monotonic()
        with server(mc, java, jar, run_dir, 'vanilla-3') as proc:
            persisted = tickets(mc)
            with Agent(run_dir, 'resume-settle-window') as agent:
                interrupted = agent.call('job_status', job_id=second_job)
                assert interrupted['state'] == 'interrupted', interrupted
                assert interrupted['checkpoint'] == 64 and interrupted['ticket_cleanup_pending'], interrupted
                agent.call('job_resume', job_id=second_job)
                completed = agent.state(second_job, 'completed')
                assert completed['checkpoint'] == 160 and not completed['ticket_cleanup_pending'], completed
                assert len(agent.trace_rows()) == 96
            assert tickets(mc) == baseline
            report['power_settle_window'].update({'tickets_after_restart': sorted(persisted),
                                                  'tickets_survived_restart': sorted(persisted - baseline),
                                                  'resume_commands': 96})

            relay = Relay(rcon_port)
            relay.start()
            with Agent(run_dir, 'link-loss', command_cutoff=70, relay_port=relay.port) as agent:
                third_job = agent.call('job_start', operations=plans['link_loss'])['job_id']
                wait_for(lambda: len(agent.trace_rows()) == 70, 90, '70 acknowledged placements')
                live = agent.call('job_status', job_id=third_job)
                assert live['checkpoint'] == 64, live
                relay.cut()
                agent.gate.touch()
                dropped = agent.state(third_job, 'interrupted')
                assert dropped['checkpoint'] == 64 and dropped['pending_until'] == 128, dropped
                assert dropped['ticket_cleanup_pending'], dropped
                assert agent.request('ping', {})['result'] == {}
                held = tickets(mc)
                assert len(held - baseline) > 0
                relay.start()
                agent.call('job_resume', job_id=third_job)
                completed = agent.state(third_job, 'completed')
                assert completed['checkpoint'] == 160 and not completed['ticket_cleanup_pending'], completed
                assert len(agent.trace_rows()) == 70 + 96
            assert tickets(mc) == baseline
            report['link_loss'] = {'acknowledged': 70, 'checkpoint': 64, 'unflushed_operations': 70,
                                   'state_after_cut': dropped['state'], 'tickets_held_after_cut': sorted(held),
                                   'resume_commands': 96}
            hard_kill(proc)
            wait_for(lambda: proc.poll() is not None, 30, 'JVM exit after the last job')
        verify_blocks(mc, plans['power_settle_window'], written=160)
        verify_blocks(mc, plans['link_loss'], written=160)
        timings['link_loss'] = round(time.monotonic() - phase, 1)

        # 4. Restart after that idle power loss: no tickets, no pending leases, all plans intact.
        phase = time.monotonic()
        with server(mc, java, jar, run_dir, 'vanilla-4'):
            assert tickets(mc) == baseline
            with Agent(run_dir, 'final-inventory') as agent:
                listing = agent.call('job_list')
                assert all(job['state'] == 'completed' for job in listing), listing
                assert all(not job['ticket_cleanup_pending'] for job in listing), listing
            report['final'] = {'tickets_after_power_loss': sorted(tickets(mc)),
                               'jobs': [job['job_id'] for job in listing]}
        for plan in plans.values():
            verify_blocks(mc, plan, written=160)
        timings['final'] = round(time.monotonic() - phase, 1)
        report['timings'] = timings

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
