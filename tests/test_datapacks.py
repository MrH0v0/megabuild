import json
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import mc
import mcp_server


def fixture_jar(tmp_path, monkeypatch, version):
    jar = tmp_path / 'game/versions/fixture/fixture.jar'
    jar.parent.mkdir(parents=True)
    with ZipFile(jar, 'w') as archive:
        archive.writestr('version.json', json.dumps({'pack_version': version}))
    monkeypatch.setattr(mc, 'MC', str(tmp_path / 'game'))
    monkeypatch.setattr(mc, 'VERSION', 'fixture')
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path / 'server'))
    monkeypatch.setattr(mc, 'PACK_VERSIONS', None)


@pytest.mark.parametrize(('version', 'fields'), [
    ({'data_major': 121, 'data_minor': 1}, {'min_format': [121, 1], 'max_format': [121, 1]}),
    ({'data': 48}, {'pack_format': 48}),
])
def test_datapack_metadata_follows_game_version(tmp_path, monkeypatch, version, fields):
    fixture_jar(tmp_path, monkeypatch, version)
    target = Path(mc.datapack_write('fixture', 'data/sample/function/ping.mcfunction', '# test\n'))
    assert target.read_bytes() == b'# test\n'
    meta = json.loads((target.parents[3] / 'pack.mcmeta').read_text(encoding='utf-8'))['pack']
    assert set(meta) == {'description', *fields}
    assert all(meta[key] == value for key, value in fields.items())


def test_invalid_content_and_failed_publish_preserve_existing_file(tmp_path, monkeypatch):
    fixture_jar(tmp_path, monkeypatch, {'data_major': 121, 'data_minor': 0})
    relative = 'sample/function/ping.mcfunction'
    target = Path(mc.datapack_write('fixture', relative, '# keep\n'))
    with pytest.raises(ValueError, match='must both be strings'):
        mc.datapack_write('fixture', relative, 42)
    assert target.read_bytes() == b'# keep\n'

    def fail_publish(src, dst):
        raise OSError('injected publish failure')

    monkeypatch.setattr(mc.worldfiles.os, 'replace', fail_publish)
    with pytest.raises(OSError, match='injected publish failure'):
        mc.datapack_write('fixture', relative, '# changed\n')
    assert target.read_bytes() == b'# keep\n'
    assert not list(target.parent.glob('*.partial'))


def test_reload_reports_request_and_detects_server_rejection(tmp_path, monkeypatch):
    fixture_jar(tmp_path, monkeypatch, {'data_major': 121})
    monkeypatch.setattr(mc, 'is_running', lambda: True)
    monkeypatch.setattr(mc, 'cmd', lambda _: 'Reloading!')
    target = 'sample/function/ping.mcfunction'
    assert 'Reload requested' in mcp_server.t_dp('fixture', target, '# first')[0]['text']
    monkeypatch.setattr(mc, 'cmd', lambda _: '')
    with pytest.raises(mcp_server.ToolError, match='Reload was not accepted'):
        mcp_server.t_dp('fixture', target, '# second')
    assert next(Path(mc.world_dir()).rglob('ping.mcfunction')).read_text() == '# second'
