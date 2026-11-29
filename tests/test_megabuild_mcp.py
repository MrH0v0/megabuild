"""Check megabuild MCP namespace isolation and native layer metadata at the API edge."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from megabuild import mcp_server
from megabuild.anvil import GeometryReader
from megabuild.chunky import ChunkyStatus


def exchange(*actions):
    messages = [
        {'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-11-25', 'capabilities': {},
            'clientInfo': {'name': 'megabuild-unit-test', 'version': '1'}}},
        {'method': 'notifications/initialized'},
        {'id': 2, 'method': 'tools/list'},
    ]
    requests = b''.join(json.dumps({'jsonrpc': '2.0', **message}).encode() + b'\n' for message in messages)
    result = subprocess.run([sys.executable, str(ROOT / 'lab' / 'lab.py'), *actions], cwd=ROOT,
                            input=requests, capture_output=True, check=True, timeout=20)
    assert not result.stderr
    return [json.loads(line)['result'] for line in result.stdout.splitlines()]


def test_mega_and_legacy_lab_mcp_surface_are_independent():
    hello, listing = exchange('mega-mcp')
    assert hello['serverInfo']['name'] == 'megabuild'
    actions = {tool['name'] for tool in listing['tools']}
    assert actions == {
        'mega_world_init', 'mega_prefab_save', 'mega_prefab_inspect', 'mega_prefab_list',
        'mega_layer_commit', 'mega_audit', 'mega_render', 'mega_world_finalize'}
    legacy, existing = exchange('mcp')
    assert legacy['serverInfo']['name'] == 'minecraft'
    existing_names = {tool['name'] for tool in existing['tools']}
    assert {'fill', 'render', 'world_export', 'server_status'} <= existing_names
    assert actions.isdisjoint(existing_names)


def test_layer_api_places_only_reviewed_assets_and_rolls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, 'AUDIT', tmp_path)
    run = tmp_path / 'owned-world'
    world = run / 'server' / 'world'
    world.mkdir(parents=True)
    mcp_server._json(run / 'site.json', {
        'bounds': [0, 0, 0, 45, 60, 45], 'features': {}, 'terrain': None, 'revisions': {}})
    api = mcp_server.MegaBuild()
    src = {'primitive': 'arch_vault', 'params': {'span': 7, 'rise': 6, 'spring': 6, 'depth': 3, 'rings': 2}}
    api.save_prefab(run.name, 'arch', src)
    spec = {'name': 'arch', 'at': [12, 0, 15], 'strategy': 'carve_air', 'grounded': False}
    with pytest.raises(ValueError, match='Review and accept'):
        api.layer_commit(run.name, layer='gate', placements=[spec])
    directory = run / 'prefab-renders'
    directory.mkdir()
    from PIL import Image

    Image.new('RGB', (4, 4)).save(directory / 'arch.png')
    assert api.inspect_prefab(run.name, 'arch', accept=True)[0]['verified']
    first = api.layer_commit(run.name, layer='gate', placements=[spec])
    assert first['chunks'] > 0
    assert GeometryReader(str(world)).block(16, 1, 15) == 'minecraft:calcite'
    second = api.layer_commit(run.name, layer='gate', placements=[])
    assert second['world_revision'] != first['world_revision']
    assert not GeometryReader(str(world)).block(16, 1, 15)
    rolled = api.layer_commit(run.name, layer='gate', rollback=first['layer_version'])
    assert rolled['world_revision'] == first['world_revision']
    assert api.audit(run.name, facade_span=24)['passed']


def test_successful_chunky_render_does_not_index_world_for_software(tmp_path, monkeypatch):
    from PIL import Image

    monkeypatch.setattr(mcp_server, 'AUDIT', tmp_path)
    run = tmp_path / 'scene'
    (run / 'server' / 'world').mkdir(parents=True)
    mcp_server._json(run / 'site.json', {'bounds': [0, 0, 0, 15, 800, 15]})
    path = tmp_path / 'chunky.png'
    Image.new('RGB', (40, 24), 'blue').save(path)
    monkeypatch.setattr(mcp_server, 'lab_config', lambda: type(
        'Lab', (), {'java': lambda: 'java', 'CLIENT_JAR': 'client.jar'}))
    def render_chunky(*args, exposure, **kwargs):
        assert exposure == .75
        return ChunkyStatus(True, 'rendered', str(path))

    monkeypatch.setattr(mcp_server, 'render_chunky', render_chunky)

    def unexpected_index(*args, **kwargs):
        pytest.fail('Chunky success must bypass the software scene index')

    monkeypatch.setattr(mcp_server, 'Renderer', unexpected_index)
    report, saved = mcp_server.MegaBuild().render(run.name, name='hero', quality='final', use_chunky=True,
                                                width=40, height=24, exposure=.75)
    assert report['engine'] == 'chunky' and report['index_seconds'] == 0
    assert report['exposure'] == .75
    assert saved.is_file()
