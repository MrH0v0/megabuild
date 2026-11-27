import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import mc


@pytest.fixture(autouse=True)
def separate_server_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))


def test_block_readiness_preserves_existing_ticket(monkeypatch):
    commands = []
    ready = iter(['That position is not loaded', 'Test passed. Count: 1', 'Test passed. Count: 1'])

    class Rcon:
        def command(self, command):
            commands.append(command)
            if command == 'forceload query':
                return '1 force loaded chunk was found in minecraft:overworld at: [0, 0]'
            if command.startswith('execute if blocks'):
                return next(ready)
            return 'Marked chunk'

        def close(self):
            pass

    monkeypatch.setattr(mc, 'rcon', Rcon)
    monkeypatch.setattr(mc.time, 'sleep', lambda _: None)
    with mc.loaded_area((0, 0, 31, 15), (16, 0, 31, 15)):
        pass
    assert [cmd for cmd in commands if cmd.startswith('forceload add')] == [
        'forceload add 16 0 31 15']
    assert [cmd for cmd in commands if cmd.startswith('forceload remove')] == [
        'forceload remove 16 0 31 15']


def test_failed_readiness_cleans_temporary_tickets(monkeypatch):
    commands = []

    class Rcon:
        def command(self, command):
            commands.append(command)
            if command == 'forceload query':
                return 'No force loaded chunks were found in minecraft:overworld'
            if command.startswith('execute if blocks'):
                return 'unexpected input'
            return 'Marked chunks'

        def close(self):
            pass

    monkeypatch.setattr(mc, 'rcon', Rcon)
    with pytest.raises(mc.RconError, match='readiness probe failed'):
        with mc.loaded_area((0, 0, 31, 31)):
            pytest.fail('unready area must not be used')
    assert commands[-1] == 'forceload remove 0 0 31 31'


def test_opt_in_flushes_while_tickets_are_still_held(monkeypatch):
    commands = []

    class Rcon:
        def command(self, command):
            commands.append(command)
            if command == 'forceload query':
                return 'No force loaded chunks were found'
            if command.startswith('execute if blocks'):
                return 'Test passed. Count: 1'
            if command == 'save-all flush':
                return 'Saved the game'
            return 'Marked chunk'

        def close(self):
            pass

    monkeypatch.setenv('MC_FLUSH_BEFORE_UNLOAD', '1')
    monkeypatch.setattr(mc, 'rcon', Rcon)
    with mc.loaded_area((0, 0, 15, 15)):
        commands.append('write')
    assert commands[-3:] == ['write', 'save-all flush', 'forceload remove 0 0 15 15']
