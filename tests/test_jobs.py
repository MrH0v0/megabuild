from pathlib import Path
import sys
import time

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import jobs
import mc


class Fixture:
    def __init__(self):
        self.tickets = {(0, 0)}
        self.blocks = {}
        self.reject_flush = False
        self.link_after = None
        self.placed = 0
        self.commands = []

    def command(self, line):
        self.commands.append(line)
        if self.link_after is not None and self.placed >= self.link_after:
            raise mc.RconLinkError('RCON connection closed')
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
            self.placed += 1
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


def test_link_loss_keeps_the_job_resumable_instead_of_failed(fixture):
    _, server, manager = fixture
    server.link_after = 1
    job_id = manager.start([{'from': [0, 70, 0], 'block': 'stone'},
                            {'from': [16, 70, 0], 'block': 'gold_block'}])['job_id']
    interrupted = await_state(manager, job_id, 'interrupted')
    assert interrupted['checkpoint'] == 0 and interrupted['pending_until'] == 2
    assert interrupted['ticket_cleanup_pending'] and 'closed' in interrupted['error']
    assert server.tickets == {(0, 0), (1, 0)}

    server.link_after = None
    manager.resume(job_id)
    completed = await_state(manager, job_id, 'completed')
    assert completed['checkpoint'] == 2 and not completed['ticket_cleanup_pending']
    assert server.blocks == {(0, 70, 0): 'stone', (16, 70, 0): 'gold_block'}
    assert server.tickets == {(0, 0)}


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


def test_adjacent_batches_reuse_placement_connection_and_only_the_next_ticket(fixture, monkeypatch):
    _, server, manager = fixture
    connections = []

    def connect():
        connections.append(len(server.commands))
        return server

    monkeypatch.setattr(mc, 'rcon', connect)
    operations = [{'from': [16, 70 + i, 0], 'block': 'stone'} for i in range(130)]
    operations += [{'from': [0, 70, 0], 'block': 'stone'}, {'from': [32, 70, 0], 'block': 'gold_block'}]

    job_id = manager.start(operations)['job_id']
    done = await_state(manager, job_id, 'completed')
    assert done['checkpoint'] == len(operations) and not done['ticket_cleanup_pending']
    assert server.tickets == {(0, 0)} and len(server.blocks) == len(operations)
    assert [line for line in server.commands if line.startswith('forceload add ')] == [
        'forceload add 16 0 31 15', 'forceload add 32 0 47 15',
    ]
    assert server.commands.count('save-all flush') == 4
    placements_between_saves = []
    count = 0
    for line in server.commands:
        if line.startswith('setblock '):
            count += 1
        if line == 'save-all flush':
            placements_between_saves.append(count)
            count = 0
    assert placements_between_saves == [64, 64, 4, 0]
    # Each visit to a new chunk needs a loading connection. The three batches
    # use a single authenticated connection for placement and checkpointing.
    assert len(connections) == 3


def test_resume_from_checkpoint_while_a_reused_ticket_is_held(fixture, monkeypatch):
    _, server, manager = fixture
    operations = [{'from': [16, 70 + i, 0], 'block': 'stone'} for i in range(130)]
    original = mc.flush_world

    def fail_second_batch(connection):
        if len(server.blocks) == 128:
            raise mc.RconError('unconfirmed second geometry save')
        original(connection)

    monkeypatch.setattr(mc, 'flush_world', fail_second_batch)
    job_id = manager.start(operations)['job_id']
    failed = await_state(manager, job_id, 'failed')
    assert failed['checkpoint'] == 64 and failed['pending_until'] == 128
    assert failed['ticket_cleanup_pending'] and server.tickets == {(0, 0), (1, 0)}
    assert server.commands.count('forceload add 16 0 31 15') == 1

    monkeypatch.setattr(mc, 'flush_world', original)
    server.commands.clear()
    manager.resume(job_id)
    done = await_state(manager, job_id, 'completed')
    assert done['checkpoint'] == len(operations) and not done['ticket_cleanup_pending']
    assert server.tickets == {(0, 0)} and len(server.blocks) == len(operations)
    assert len([line for line in server.commands if line.startswith('setblock ')]) == 66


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


@pytest.mark.parametrize('skip_air', (True, False))
def test_array_plan_covers_each_input_voxel_once_across_partial_chunks(skip_air):
    origin = (-17, 75, 15)
    ids = np.random.default_rng(41).integers(3, size=(11, 3, 9), dtype=np.uint8)
    for axis in (0, 1, 2):
        ids = np.repeat(ids, 2, axis=axis)
    palette = ['minecraft:air', 'minecraft:stone', 'minecraft:oak_leaves[persistent=true]']
    observed = np.full(ids.shape, -1, dtype=np.int8)
    boxes = jobs._array_boxes(*origin, ids, palette, {0} if skip_air else set())
    for line, cx, cz in jobs._commands(boxes):
        command, *coords, block, strict = line.split()
        assert strict == 'strict'
        first = tuple(map(int, coords[:3]))
        last = tuple(map(int, coords[3:])) if command == 'fill' else first
        assert first[0] >> 4 == last[0] >> 4 == cx and first[2] >> 4 == last[2] >> 4 == cz
        region = tuple(slice(a - base, b - base + 1) for a, b, base in zip(first, last, origin))
        assert all(0 <= span.start < span.stop <= size for span, size in zip(region, ids.shape))
        assert (observed[region] == -1).all()
        observed[region] = palette.index(block)
    assert np.array_equal(observed, np.where((ids == 0) & skip_air, -1, ids.astype(np.int16)))


def test_durable_array_uses_shared_palette_and_air_rules(fixture):
    _, server, manager = fixture
    tile = np.array([[[0]], [[1]]], dtype=np.uint8)
    palette = ['air', 'oak_leaves']
    marker = (16, 70, 0)
    server.blocks[marker] = 'gold_block'
    skipped = manager.start_array(*marker, tile, palette)
    await_state(manager, skipped['job_id'], 'completed')
    assert server.blocks == {marker: 'gold_block', (17, 70, 0): 'oak_leaves[persistent=true]'}
    assert server.tickets == {(0, 0)}
    written = manager.start_array(*marker, tile, palette, skip_air=False)
    await_state(manager, written['job_id'], 'completed')
    assert server.blocks[marker] == 'minecraft:air'


def test_all_skipped_tile_finishes_without_rcon(fixture):
    _, server, manager = fixture
    started = manager.start_array(0, 70, 0, np.zeros((16, 2, 16), dtype=np.uint8), ['air'])
    done = await_state(manager, started['job_id'], 'completed')
    assert done['checkpoint'] == done['total_commands'] == 0
    assert server.commands == []


@pytest.mark.parametrize(('elapsed', 'next_is_fill', 'checkpoint'), [
    (0.0, False, 4),
    (0.005, False, 1),
    (0.0, True, 1),
])
def test_cancel_poll_bounds_between_single_blocks_and_before_fills(fixture, monkeypatch,
                                                                  elapsed, next_is_fill, checkpoint):
    _, server, manager = fixture
    operations = [{'from': [16, 70 + i, 0], 'block': 'stone'} for i in range(10)]
    if next_is_fill:
        operations[1]['to'] = [17, 71, 0]
    clock = 0.0
    monkeypatch.setattr(jobs, 'monotonic', lambda: clock)
    send = server.command
    caller = jobs.Jobs()
    cancellation = []

    def request_after_first_write(line):
        nonlocal clock
        reply = send(line)
        if line.startswith('setblock ') and not cancellation:
            job, = caller.list()
            cancellation.append(caller.cancel(job['job_id'])['state'])
            clock += elapsed
        return reply

    monkeypatch.setattr(server, 'command', request_after_first_write)
    job_id = manager.start(operations)['job_id']
    stopped = await_state(manager, job_id, 'cancelled')
    assert cancellation == ['cancelling']
    assert stopped['checkpoint'] == checkpoint and not stopped['ticket_cleanup_pending']
    assert set(server.blocks) == {(16, 70 + i, 0) for i in range(checkpoint)}
    assert server.tickets == {(0, 0)}


def test_durable_revision_is_checked_again_if_first_write_was_rejected(fixture, monkeypatch):
    _, server, manager = fixture
    calls = []
    token = '0' * 64

    def check(bounds, expected):
        calls.append((bounds, expected))
        raise ValueError('World revision conflict')

    monkeypatch.setattr(mc, 'require_world_revision', check)
    job_id = manager.start([{'from': [17, 71, 2], 'to': [16, 70, 2], 'block': 'stone'}],
                           expected_revision=token)['job_id']
    stopped = await_state(manager, job_id, 'failed')
    assert stopped['checkpoint'] == 0 and not stopped['ticket_cleanup_pending']
    manager.resume(job_id)
    await_state(manager, job_id, 'failed')
    assert calls == [([16, 70, 2, 17, 71, 2], token)] * 2
    assert server.commands == [] and server.tickets == {(0, 0)}


def test_durable_array_resume_uses_saved_plan_after_guarded_first_write(fixture, monkeypatch):
    _, server, manager = fixture
    checked = []
    token = '1' * 64

    def check(bounds, expected):
        checked.append((bounds, expected))

    monkeypatch.setattr(mc, 'require_world_revision', check)
    server.reject_flush = True
    job_id = manager.start_array(16, 70, 0, np.ones((1, 1, 1), np.uint8), ['air', 'stone'],
                                 expected_revision=token)['job_id']
    failed = await_state(manager, job_id, 'failed')
    assert failed['checkpoint'] == 0 and failed['ticket_cleanup_pending']
    assert server.blocks == {(16, 70, 0): 'minecraft:stone'}
    server.reject_flush = False
    jobs.Jobs().resume(job_id)
    completed = await_state(manager, job_id, 'completed')
    assert completed['checkpoint'] == 1 and not completed['ticket_cleanup_pending']
    assert checked == [([16, 70, 0, 16, 70, 0], token)]
    assert server.tickets == {(0, 0)}
