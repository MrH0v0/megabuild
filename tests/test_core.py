"""Unit tests that run without Minecraft installed (CI-friendly)."""
import json, os, subprocess, sys, zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'mcp_minecraft'))


@pytest.fixture(scope='session')
def map_world(tmp_path_factory):
    d = tmp_path_factory.mktemp('map')
    zipfile.ZipFile(os.path.join(ROOT, 'maps', 'sky-gardens.zip')).extractall(d)
    return str(d / 'sky-gardens')


def test_nbt_roundtrip():
    import nbt
    data = nbt.Compound(a=nbt.Int(5), b=nbt.String('привет'), c=nbt.List(nbt.TAG_INT, [nbt.Int(1), nbt.Int(2)]),
                        d=nbt.LongArray([1, -2, 3]), e=nbt.Compound(f=nbt.Double(1.5)))
    name, back = nbt.loads(nbt.dumps(data, 'root'))
    assert name == 'root' and back == data


def test_nbt_uses_java_modified_utf8_for_names_and_strings():
    import nbt
    marker = '地🧱\0'
    java_bytes = bytes.fromhex('e59cb0 eda0be edb7b1 c080')
    data = nbt.dumps({marker: nbt.String(marker)}, marker)
    assert data.count(java_bytes) == 3
    assert nbt.loads(data) == (marker, {marker: marker})
    # Retain reads of old MCB-authored files that used four-byte UTF-8 here.
    old = bytes.fromhex('0a0000080001760004f09fa7b100')
    assert nbt.loads(old) == ('', {'v': '🧱'})


def test_log_tail_preserves_utf8_and_lines_spanning_read_windows(tmp_path, monkeypatch):
    import mc
    directory = tmp_path / 'logs'
    directory.mkdir()
    path = directory / 'latest.log'
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    long_line = '地' * 50_000 + ' Done'
    path.write_bytes(('first Done\r\n' + long_line + '\r\n\r\nnext\nlast').encode())
    assert mc.log_tail(4) == [long_line, '', 'next', 'last']
    assert mc.log_tail(5, 'done') == ['first Done', long_line]
    assert mc.log_tail(0) == []
    path.write_bytes(b'first\n\n')
    assert mc.log_tail(3) == ['first', '']


def test_fill_split_limits():
    import mcp_server
    boxes = mcp_server._split(0, 0, 0, 99, 50, 99)
    assert all((b[3] - b[0] + 1) * (b[4] - b[1] + 1) * (b[5] - b[2] + 1) <= 32768 for b in boxes)
    total = sum((b[3] - b[0] + 1) * (b[4] - b[1] + 1) * (b[5] - b[2] + 1) for b in boxes)
    assert total == 100 * 51 * 100


def test_world_reader_reads_bundled_map(map_world):
    import mc
    wr = mc.WorldReader(map_world)
    assert 'dark_oak_wood' in wr.block(0, 105, 9)          # root of the giant tree near spawn
    ids, pal = wr.box(-3, 103, 10, 3, 104, 14)
    assert ids.shape == (7, 2, 5)
    assert any('stone_bricks' in p for p in pal)


def test_raycast_hits_tree(map_world):
    import mc
    hit = mc.raycast(mc.WorldReader(map_world), 0.5, 105.62, 12.5, 180, 0)
    assert hit and 'wood' in hit['block'] and hit['place_pos'] is not None


def test_render_png(map_world, monkeypatch):
    import mc
    monkeypatch.setattr(mc, 'world_dir', lambda: map_world)
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    png, path = mc.render(-20, 95, -20, 20, 130, 20)
    assert png[:8] == b'\x89PNG\r\n\x1a\n' and os.path.exists(path)


def test_mcp_protocol_handshake(tmp_path):
    env = dict(os.environ, MC_SERVER_DIR=str(tmp_path / 'srv'), MC_DIR=str(tmp_path / 'nomc'),
               PYTHONIOENCODING='utf-8')
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, 'mcp_minecraft', 'mcp_server.py')],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
    msgs = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
             'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '1'}}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'server_status', 'arguments': {}}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'nope'}]
    out, _ = p.communicate(''.join(json.dumps(m) + '\n' for m in msgs).encode(), timeout=60)
    res = {r['id']: r for r in map(json.loads, out.decode().splitlines())}
    assert res[1]['result']['serverInfo']['name'] == 'minecraft'
    names = {t['name'] for t in res[2]['result']['tools']}
    assert {'server_start', 'fill', 'render', 'player_info', 'datapack_write'} <= names
    status = json.loads(res[3]['result']['content'][0]['text'])
    assert status['running'] is False and 'problem' in status['setup']   # no Minecraft here: reported, not crashed
    assert res[4]['error']['code'] == -32601
