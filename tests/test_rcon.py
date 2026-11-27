import socket
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import mc


class BufferSocket:
    def __init__(self, wire):
        self.wire = wire
        self.timeout = 1.25
        self.closed = False
        self.receives = 0

    def gettimeout(self):
        return self.timeout

    def settimeout(self, value):
        self.timeout = value

    def recv(self, count):
        self.receives += 1
        chunk, self.wire = self.wire[:count], self.wire[count:]
        return chunk

    def sendall(self, data):
        pass

    def close(self):
        self.closed = True


def packet(rid, body):
    content = struct.pack('<ii', rid, 0) + body.encode('utf-8') + b'\0\0'
    return struct.pack('<i', len(content)) + content


def test_unicode_short_reply_does_not_wait_for_another_packet(monkeypatch):
    body = '地' * 1800
    sock = BufferSocket(packet(1, '') + packet(2, body))
    monkeypatch.setattr(socket, 'create_connection', lambda *a, **k: sock)
    rcon = mc.Rcon('localhost', 1, 'fixture', timeout=1.25)
    assert rcon.command('list') == body
    assert sock.receives == 4  # header and payload for auth and command
    assert sock.gettimeout() == 1.25


def test_long_packet_counts_utf16_units_and_keeps_custom_timeout(monkeypatch):
    prefix, suffix = '🧱' * 2048, 'done'
    sock = BufferSocket(packet(1, '') + packet(2, prefix) + packet(2, suffix))
    monkeypatch.setattr(socket, 'create_connection', lambda *a, **k: sock)
    rcon = mc.Rcon('localhost', 1, 'fixture', timeout=1.25)
    assert rcon.command('list') == prefix + suffix
    assert sock.gettimeout() == 1.25


def test_rcon_closes_failed_auth_connection(monkeypatch):
    sock = BufferSocket(packet(-1, ''))
    monkeypatch.setattr(socket, 'create_connection', lambda *a, **k: sock)
    with pytest.raises(mc.RconError, match='auth failed'):
        mc.Rcon('localhost', 1, 'fixture')
    assert sock.closed


def test_unconfigured_server_does_not_contact_the_default_port(monkeypatch):
    monkeypatch.setattr(mc, 'read_props', lambda: {})

    def unexpected_connection(*args, **kwargs):
        pytest.fail('Unconfigured instance contacted a different local server')

    monkeypatch.setattr(socket, 'create_connection', unexpected_connection)
    assert mc.is_running() is False
