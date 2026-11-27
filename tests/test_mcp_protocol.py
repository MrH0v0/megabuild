import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


SERVER = Path(__file__).resolve().parents[1] / 'mcp_minecraft' / 'mcp_server.py'


def rpc(method, rid=None, **params):
    message = {'jsonrpc': '2.0', 'method': method}
    if rid is not None:
        message['id'] = rid
    if params:
        message['params'] = params
    return message


def initialize(version):
    return rpc('initialize', 1, protocolVersion=version, capabilities={},
               clientInfo={'name': 'wire-test', 'version': '1'})


def exchange(tmp_path, *messages):
    wire = b''.join((msg if isinstance(msg, bytes) else json.dumps(msg).encode()) + b'\n' for msg in messages)
    result = subprocess.run(
        [sys.executable, str(SERVER)], input=wire, capture_output=True, timeout=20, check=True,
        env=dict(os.environ, MC_SERVER_DIR=str(tmp_path / 'server'), MC_DIR=str(tmp_path / 'game')),
    )
    assert result.stderr == b''
    return [json.loads(line) for line in result.stdout.splitlines()]


@pytest.mark.parametrize(('requested', 'chosen'), [
    ('2024-11-05', '2024-11-05'),
    ('2025-03-26', '2025-03-26'),
    ('2025-06-18', '2025-06-18'),
    ('2025-11-25', '2025-11-25'),
    ('2099-01-01', '2025-11-25'),
])
def test_protocol_negotiates_and_lists_tools(tmp_path, requested, chosen):
    init, tools = exchange(tmp_path, initialize(requested), rpc('notifications/initialized'), rpc('tools/list', '列出'))
    assert init['result']['protocolVersion'] == chosen
    assert tools['id'] == '列出'
    assert 'render' in {tool['name'] for tool in tools['result']['tools']}


def test_protocol_errors_preserve_the_connection(tmp_path):
    replies = exchange(
        tmp_path, rpc('tools/list', 0), initialize('2025-11-25'),
        b'incomplete{', b'\xff', [], {'jsonrpc': '2.0', 'id': None, 'method': 'ping'},
        rpc('tools/call', 2, name='未注册'), rpc('tools/call', 3, name='render', arguments=[]),
        rpc('tools/call', 4, name='render', arguments={'view': 'south'}),
        rpc('notifications/initialized'), rpc('ping', 5),
    )
    assert [r['error']['code'] for r in replies if 'error' in r] == [
        -32002, -32700, -32700, -32600, -32600, -32602, -32602,
    ]
    assert next(r for r in replies if r['id'] == 2)['error']['message'].endswith('未注册')
    assert replies[-2]['result'] == {
        'isError': True, 'content': [{'type': 'text', 'text': 'Missing arguments: x1, x2, y1, y2, z1, z2'}],
    }
    assert replies[-1] == {'jsonrpc': '2.0', 'id': 5, 'result': {}}


def test_notifications_cannot_call_tools(tmp_path):
    _, pong = exchange(
        tmp_path, initialize('2025-11-25'), rpc('tools/call', name='datapack_write',
        arguments={'pack': 'test', 'path': 'example/function/test.mcfunction', 'content': '# fixture'}), rpc('ping', 2),
    )
    assert pong['id'] == 2
    assert not (tmp_path / 'server').exists()


def test_legacy_batch_has_one_response_per_request(tmp_path):
    messages = [rpc('ping', 2), rpc('notifications/initialized'), rpc('tools/call', 3, name='unknown')]
    _, replies = exchange(tmp_path, initialize('2025-03-26'), messages)
    assert [reply['id'] for reply in replies] == [2, 3]
    assert replies[0]['result'] == {}
    assert replies[1]['error']['code'] == -32602


def test_modern_discovery_and_stateless_tool_calls(tmp_path):
    meta = {'io.modelcontextprotocol/protocolVersion': '2026-07-28',
            'io.modelcontextprotocol/clientCapabilities': {}}
    catalog, discover, invalid, missing, legacy = exchange(
        tmp_path, rpc('tools/list', 10, _meta=meta), rpc('server/discover', 11, _meta=meta),
        rpc('tools/list', 12, _meta={**meta, 'io.modelcontextprotocol/protocolVersion': '2099-01-01'}),
        rpc('tools/call', 13, _meta={'io.modelcontextprotocol/protocolVersion': '2026-07-28'},
            name='server_status'),
        initialize('2025-11-25'),
    )
    assert catalog['result']['resultType'] == 'complete'
    assert catalog['result']['ttlMs'] == 0 and catalog['result']['cacheScope'] == 'private'
    assert 'render' in {tool['name'] for tool in catalog['result']['tools']}
    result = discover['result']
    assert result['supportedVersions'][:2] == ['2026-07-28', '2025-11-25']
    assert result['_meta']['io.modelcontextprotocol/serverInfo']['name'] == 'minecraft'
    assert invalid['error']['code'] == -32022
    assert invalid['error']['data']['supported'] == result['supportedVersions']
    assert missing['error']['code'] == -32602
    assert legacy['result']['protocolVersion'] == '2025-11-25'
    assert 'resultType' not in legacy['result']
