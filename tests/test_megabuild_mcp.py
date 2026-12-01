"""Check megabuild MCP namespace isolation and native layer metadata at the API edge."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from megabuild import mcp_server
from megabuild.anvil import GeometryReader
from megabuild.chunky import ChunkyStatus


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, 'AUDIT', tmp_path)
    run = tmp_path / 'offline'
    (run / 'server' / 'world').mkdir(parents=True)
    mcp_server._json(run / 'site.json', {
        'bounds': [0, 0, 0, 527, 20, 15], 'features': {}, 'terrain': None, 'revisions': {}})
    return run


HILL = {'bounds': [0, 0, 0, 15, 15, 15]}


def reviewed_stone(run):
    api = mcp_server.MegaBuild()
    api.save_prefab(run.name, 'stone', {'voxels': {'blocks': [[0, 0, 0, 'stone']]}})
    from PIL import Image
    (run / 'prefab-renders').mkdir()
    Image.new('RGB', (4, 4)).save(run / 'prefab-renders' / 'stone.png')
    api.inspect_prefab(run.name, 'stone', accept=True)
    return {'name': 'stone', 'at': [8, 5, 8], 'grounded': False}


@pytest.mark.parametrize('operation', ['terrain', 'placements', 'rollback'])
def test_invalid_features_leave_nothing_to_publish(site, operation):
    api = mcp_server.MegaBuild()
    stone = reviewed_stone(site)
    first = api.layer_commit(site.name, layer='land', terrain=HILL)
    last = api.layer_commit(site.name, layer='land', placements=[])
    before = (site / 'site.json').read_bytes()
    args = {'terrain': HILL, 'placements': [stone], 'rollback': first['layer_version']}
    with pytest.raises(ValueError):
        api.layer_commit(site.name, layer='land', features={}, **{operation: args[operation]})
    with closing(sqlite3.connect(site / 'layers.sqlite3')) as db:
        active = db.execute('SELECT name, version FROM layers').fetchall()
        dirty = db.execute('SELECT count(*) FROM dirty').fetchone()[0]
        versions = db.execute('SELECT count(*) FROM versions').fetchone()[0]
    retry = api.layer_commit(site.name)
    assert (active, dirty, versions, retry['regions'], retry['chunks'], retry['world_revision']) == (
        [('land', last['layer_version'])], 0, 2, 0, 0, last['world_revision'])
    assert (site / 'site.json').read_bytes() == before


@pytest.mark.parametrize('args', [
    {'layer': 'bad/name', 'placements': []}, {'features': []},
    {'layer': 'land', 'terrain': HILL, 'placements': []},
    {'layer': 'land', 'terrain': HILL, 'features': [object()]},
    {'layer': 'land', 'terrain': HILL, 'features': [chr(0xd800)]},
    {'layer': 'land', 'terrain': {**HILL, 'terraces': [
        {'x': 'bad', 'z': 8, 'y': 5, 'radius_x': 4, 'radius_z': 4}]}},
    {'layer': 'land', 'terrain': {'bounds': [0, 0, 0, 528, 20, 15]}},
    {'layer': 'land', 'placements': {}},
    *({'layer': 'land', 'rollback': v} for v in (True, '1', 1.5, 0, 999)),
])
def test_invalid_first_request_creates_no_files(site, args):
    before = (site / 'site.json').read_bytes()
    with pytest.raises(ValueError):
        mcp_server.MegaBuild().layer_commit(site.name, **args)
    assert [p for p in site.rglob('*') if p.is_file()] == [site / 'site.json']
    assert (site / 'site.json').read_bytes() == before


@pytest.mark.parametrize('failure', ['second_region', 'site_json'])
def test_empty_commit_recovers_geometry_and_description(site, monkeypatch, failure):
    api = mcp_server.MegaBuild()
    path = site / 'site.json'
    before = path.read_bytes()
    world = mcp_server._world(site)
    terrain = {'bounds': [504, 0, 0, 519, 15, 15]}
    features = [{'kind': 'arch', 'cells': [[512, 20, 8]], 'clearance_spans': [[[512, 20, 8], [512, 20, 8]]]}]
    with monkeypatch.context() as m:
        if failure == 'second_region':
            with mcp_server._store(site).world.edit() as edit:
                editor = type(edit)
            original = editor.write_region

            def write_region(self, rx, rz, changes):
                if rx == 1:
                    raise OSError('interrupted')
                return original(self, rx, rz, changes)

            m.setattr(editor, 'write_region', write_region)
        else:
            def fail(path, data):
                raise OSError('interrupted')
            m.setattr(mcp_server, '_json', fail)
        with pytest.raises(OSError, match='interrupted'):
            api.layer_commit(site.name, layer='ridge', terrain=terrain, features=features)
    assert path.read_bytes() == before
    assert GeometryReader(str(world)).block(511, 5, 8)
    assert bool(GeometryReader(str(world)).block(512, 5, 8)) == (failure == 'site_json')
    with pytest.raises(ValueError, match='layer_commit'):
        api.audit(site.name, facade_span=None)
    retry = mcp_server.MegaBuild().layer_commit(site.name)
    assert retry['regions'] == int(failure == 'second_region')
    assert GeometryReader(str(world)).block(512, 5, 8)
    published = mcp_server._read(path)
    with closing(sqlite3.connect(site / 'layers.sqlite3')) as db:
        version, = db.execute("SELECT version FROM layers WHERE name = 'ridge'").fetchone()
    assert published['revisions']['ridge'][str(version)] == {'terrain': terrain, 'features': features}
    assert published['features']['ridge'] == features and published['terrain'] == terrain
    control = site.with_name('uninterrupted')
    (control / 'server' / 'world').mkdir(parents=True)
    (control / 'site.json').write_bytes(before)
    clean = api.layer_commit(control.name, layer='ridge', terrain=terrain, features=features)
    assert clean['world_revision'] == retry['world_revision']
    assert mcp_server._read(control / 'site.json') == published
    recovered_world = mcp_server._store(site).world
    clean_world = mcp_server._store(control).world
    for cx in (31, 32):
        assert recovered_world.payload(cx, 0) == clean_world.payload(cx, 0)
    again = api.layer_commit(site.name)
    assert (again['regions'], again['chunks'], again['world_revision']) == (0, 0, retry['world_revision'])
    assert mcp_server._read(path) == published
    assert api.audit(site.name, facade_span=None)['passed']


def test_clearing_and_rolling_back_terrain_changes_support(site):
    api = mcp_server.MegaBuild()
    stone = reviewed_stone(site)
    land = api.layer_commit(site.name, layer='land', terrain=HILL)
    cleared = api.layer_commit(site.name, layer='land', placements=[])
    api.layer_commit(site.name, layer='stone', placements=[stone])

    def check_floating():
        result = api.audit(site.name, facade_span=None)
        assert not result['passed']
        assert [(e['kind'], e['bbox']) for e in result['errors']] == [
            ('floating_component', [8, 5, 8, 8, 5, 8])]

    check_floating()
    api.layer_commit(site.name, layer='land', rollback=land['layer_version'])
    assert api.audit(site.name, facade_span=None)['passed']
    api.layer_commit(site.name, layer='land', rollback=cleared['layer_version'])
    check_floating()


def test_old_store_recovers_active_terrain_and_feature_overrides(site):
    store = mcp_server._store(site)
    palette = mcp_server.Palette()
    hill = store.replace_layer('land', mcp_server._terrain(HILL).sections(palette), palette)
    original = store.commit()['world_revision']
    empty = store.replace_layer('land', [], palette)
    store.commit()
    with closing(sqlite3.connect(store.database)) as db, db:
        db.execute('DROP TABLE version_site')
        db.execute('DROP TABLE feature_overrides')
    records = {str(hill): {'terrain': HILL, 'features': []}, str(empty): {'terrain': None, 'features': []}}
    path = site / 'site.json'
    legacy = mcp_server._read(path)
    legacy.update(terrain=HILL, revisions={'land': records}, features={'land': ['registered separately']})
    mcp_server._json(path, legacy)
    api = mcp_server.MegaBuild()
    api.layer_commit(site.name)
    current = mcp_server._read(path)
    assert current['features'] == legacy['features'] and current['terrain'] is None
    rolled = api.layer_commit(site.name, layer='land', rollback=hill)
    current = mcp_server._read(path)
    assert current['features'] == {'land': []} and current['terrain'] == HILL
    assert current['revisions']['land'] == records and rolled['world_revision'] == original


def test_interleaved_terrain_layers_keep_both_descriptions(site, monkeypatch):
    api = mcp_server.MegaBuild()
    west = {'bounds': [0, 4, 0, 15, 15, 15]}
    east = {'bounds': [32, 4, 0, 47, 15, 15]}
    features = {k: [{'kind': 'arch', 'name': k, 'cells': [[8, 20, 8]],
                     'clearance_spans': [[[8, 20, 8], [8, 20, 8]]]}] for k in ('west', 'east')}
    original = mcp_server._terrain
    versions = {}

    def prepare_terrain(spec):
        if spec is west and 'east' not in versions:
            result = mcp_server.MegaBuild().layer_commit(site.name, layer='east', terrain=east,
                                                        features=features['east'])
            versions['east'] = result['layer_version']
        return original(spec)

    monkeypatch.setattr(mcp_server, '_terrain', prepare_terrain)
    versions['west'] = api.layer_commit(site.name, layer='west', terrain=west,
                                        features=features['west'])['layer_version']
    published = mcp_server._read(site / 'site.json')
    assert published['features'] == features
    assert published['terrain_layers'] == {'west': west, 'east': east}
    assert published['revisions'] == {
        k: {str(versions[k]): {'features': features[k], 'terrain': spec}}
        for k, spec in [('west', west), ('east', east)]}
    assert api.audit(site.name, facade_span=None)['passed']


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
        'mega_layer_commit', 'mega_audit', 'mega_render', 'mega_world_finalize', 'mega_probe', 'mega_scene', 'mega_export_mesh'}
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
