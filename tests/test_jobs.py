from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import jobs
import mc


class Fixture:
    def __init__(self):
        self.tickets = {(0, 0)}
        self.blocks = {}
        self.reject_flush = False
        self.commands = []

    def command(self, line):
        self.commands.append(line)
        args = line.split()
        if line == 'forceload query':
            if not self.tickets:
                return 'No force loaded chunks were found'
            coords = ', '.join(f'[{x}, {z}]' for x, z in sorted(self.tickets))
            return f'{len(self.tickets)} force loaded chunks were found: {coords}'
        if args[:2] == ['forceload', 'add']:
            self.tickets.add((int(args[2]) >> 4, int(args[3]) >> 4))
            return 'Marked chunk'
        if args[:2] == ['forceload', 'remove']:
            self.tickets.discard((int(args[2]) >> 4, int(args[3]) >> 4))
            return 'Unmarked chunk'
        if line == 'save-all flush':
            return 'fixture failure' if self.reject_flush else 'Saved the game'
        if line.startswith('execute if'):
            return 'Test passed. Count: 1'
        if args[0] == 'setblock':
            self.blocks[tuple(map(int, args[1:4]))] = args[4]
            return 'Changed the block'
        pytest.fail(f'Unexpected RCON command: {line}')

    def close(self):
        pass


def await_state(manager, job_id, expected):
    for _ in range(400):
        status = manager.status(job_id)
        if status['state'] == expected:
            return status
        time.sleep(.01)
    pytest.fail(f'Expected {expected}: {status}')


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    world = tmp_path / 'world'
    world.mkdir()
    (world / 'level.dat').touch()
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'world_dir', lambda: str(world))
    server = Fixture()
    monkeypatch.setattr(mc, 'rcon', lambda: server)
    return world, server, jobs.Jobs()


def test_unconfirmed_save_keeps_lease_and_checkpoints_only_after_retry(fixture):
    _, server, manager = fixture
    operations = [{'from': [0, 70, 0], 'block': 'stone'}, {'from': [16, 70, 0], 'block': 'gold_block'}]
    server.reject_flush = True
    job_id = manager.start(operations)['job_id']
    failed = await_state(manager, job_id, 'failed')
    assert failed['checkpoint'] == 0
    assert failed['pending_until'] == 2 and failed['ticket_cleanup_pending']
    assert server.tickets == {(0, 0), (1, 0)}

    server.reject_flush = False
    manager.resume(job_id)
    completed = await_state(manager, job_id, 'completed')
    assert completed['checkpoint'] == 2 and not completed['ticket_cleanup_pending']
    assert server.tickets == {(0, 0)}
    assert server.blocks == {(0, 70, 0): 'stone', (16, 70, 0): 'gold_block'}


def test_replaced_world_does_not_receive_recovery_commands(fixture, monkeypatch):
    world, server, manager = fixture
    server.reject_flush = True
    job_id = manager.start([{'from': [16, 70, 0], 'block': 'stone'}])['job_id']
    await_state(manager, job_id, 'failed')
    replacement = world.with_name('replacement')
    replacement.mkdir()
    (replacement / 'level.dat').touch()
    marker = mc.worldfiles.JOB_WORLD_MARKER
    (replacement / marker).write_bytes((world / marker).read_bytes())
    monkeypatch.setattr(mc, 'world_dir', lambda: str(replacement))
    server.commands.clear()
    manager.resume(job_id)
    failed = await_state(manager, job_id, 'failed')
    assert 'differs' in failed['error'] and failed['ticket_cleanup_pending']
    assert server.commands == []


def test_cancelling_after_a_failed_checkpoint_cleans_tickets_without_claiming_progress(fixture):
    _, server, manager = fixture
    server.reject_flush = True
    job_id = manager.start([{'from': [16, 70, 0], 'block': 'stone'}])['job_id']
    await_state(manager, job_id, 'failed')
    server.reject_flush = False
    manager.cancel(job_id)
    cancelled = await_state(manager, job_id, 'cancelled')
    assert cancelled['checkpoint'] == 0 and cancelled['pending_until'] == 1
    assert not cancelled['ticket_cleanup_pending'] and server.tickets == {(0, 0)}
    assert server.blocks == {(16, 70, 0): 'stone'}


def test_plan_rejects_non_replayable_input_before_any_write(fixture):
    _, server, manager = fixture
    with pytest.raises(ValueError, match='block ID'):
        manager.start([{'from': [0, 70, 0], 'block': 'stone'}, {'from': [1, 70, 0], 'block': 'stone destroy'}])
    assert manager.list() == [] and server.commands == []


def test_fill_split_preserves_coverage_and_chunk_boundaries():
    plan = list(jobs._commands([{'from': [-5, -64, 0], 'to': [20, 319, 15], 'block': 'stone'}]))
    count = 0
    for line, cx, cz in plan:
        kind, *coords, block, mode = line.split()
        assert (kind, block, mode) == ('fill', 'stone', 'strict')
        a, b, c, x, y, z = map(int, coords)
        assert a >> 4 == x >> 4 == cx and c >> 4 == z >> 4 == cz
        volume = (x - a + 1) * (y - b + 1) * (z - c + 1)
        assert volume <= mc.MAX_FILL_BLOCKS
        count += volume
    assert count == 26 * 384 * 16
