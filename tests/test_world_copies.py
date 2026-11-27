import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import mc
import mcp_server


def saved_world(path, label):
    path.mkdir(parents=True)
    level = mc.nbt.Compound(Data=mc.nbt.Compound(LevelName=mc.nbt.String(label)))
    mc.nbt.save_file(path / 'level.dat', level)
    (path / 'marker.dat').write_text(label, encoding='utf-8')
    return path


@pytest.fixture
def setup(tmp_path, monkeypatch):
    server, saves, maps = [tmp_path / dir for dir in ('server', 'saves', 'maps')]
    monkeypatch.setattr(mc, 'SERVER_DIR', str(server))
    monkeypatch.setattr(mc, 'SAVES', str(saves))
    monkeypatch.setattr(mc, 'MAPS_DIR', str(maps))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    maps.mkdir()
    return server, saves, maps


def test_invalid_bundle_cannot_displace_existing_world(setup):
    server, _, maps = setup
    current = saved_world(server / 'world', 'current')
    with ZipFile(maps / 'incomplete.zip', 'w') as archive:
        archive.writestr('world/info.txt', 'Missing world metadata')
    with pytest.raises(ValueError, match='no level.dat'):
        mc.import_world('incomplete')
    assert (current / 'marker.dat').read_text() == 'current'
    assert not (server / 'backups').exists()
    assert not list(server.glob('.mcb-import-*'))


def test_import_creates_backup_and_preserves_original_save(setup):
    server, saves, _ = setup
    current = saved_world(server / 'world', 'current')
    source = saved_world(saves / '新建', 'source')
    (source / 'session.lock').write_bytes(b'abc')
    original = (source / 'level.dat').read_bytes()
    assert Path(mc.import_world('新建')) == current
    assert (source / 'level.dat').read_bytes() == original
    assert (current / 'marker.dat').read_text() == 'source'
    assert not (current / 'session.lock').exists()
    backup, = (server / 'backups').iterdir()
    assert (backup / 'marker.dat').read_text() == 'current'


def test_export_stages_and_recovers_previous_owned_copy(setup, monkeypatch):
    server, saves, _ = setup
    source = saved_world(server / 'world', 'source')
    user_save = saved_world(saves / 'test', 'user')
    exported = Path(mc.export_world('test', overwrite=True))
    assert exported == saves / 'test (2)'
    assert (user_save / 'marker.dat').read_text() == 'user'
    assert mc.nbt.load_file(exported / 'level.dat')[1]['Data']['LevelName'] == 'test (2)'
    (source / 'marker.dat').write_text('new change')

    real_rename = Path.rename

    def fail_publish(self, target):
        if self.name == 'world' and self.parent.name.startswith('.mcb-export-'):
            raise OSError('injected rename failure')
        return real_rename(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'rename', fail_publish)
        with pytest.raises(OSError, match='injected rename failure'):
            mc.export_world('test (2)', overwrite=True)
    assert (exported / 'marker.dat').read_text() == 'source'
    assert Path(mc.export_world('test (2)', overwrite=True)) == exported
    assert (exported / 'marker.dat').read_text() == 'new change'


def test_export_reports_recovery_path_even_when_both_renames_fail(setup, monkeypatch):
    server, saves, _ = setup
    saved_world(server / 'world', 'source')
    exported = Path(mc.export_world('test'))
    real_rename = Path.rename

    def fail_renames(self, target):
        if Path(target) == exported:
            raise OSError('injected rename failure')
        return real_rename(self, target)

    monkeypatch.setattr(Path, 'rename', fail_renames)
    with pytest.raises(OSError, match='previous world is at'):
        mc.export_world('test', overwrite=True)
    backup, = (saves / '.mcb-export-backups').iterdir()
    assert (backup / 'marker.dat').read_text() == 'source'


def test_export_refuses_active_world_and_lists_bundles_without_saves(setup, monkeypatch):
    _, saves, maps = setup
    (maps / 'test-map.zip').touch()
    assert mcp_server.t_worlds()[0]['text'] == '[bundled map] test-map'
    monkeypatch.setattr(mc, 'is_running', lambda: True)
    with pytest.raises(ValueError, match='Stop the server'):
        mc.export_world('test')
    assert not saves.exists()


def test_export_rejects_source_locked_by_another_process(setup):
    server, saves, _ = setup
    world = saved_world(server / 'world', 'source')
    (world / 'session.lock').write_bytes(b'abc')
    code = ("from pathlib import Path; import sys; from worldfiles import file_lock\n"
            "with Path(sys.argv[1]).open('r+b') as lock, file_lock(lock, shared=False):\n"
            "    print('locked', flush=True)\n"
            "    sys.stdin.readline()\n")
    child = subprocess.Popen(
        [sys.executable, '-c', code, str(world / 'session.lock')],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        env=dict(os.environ, PYTHONPATH=str(Path(mc.__file__).parent)),
    )
    try:
        assert child.stdout.readline().strip() == 'locked'
        with pytest.raises(OSError):
            mc.export_world('test')
    finally:
        child.communicate(input='release\n', timeout=10)
    assert not (saves / 'test').exists()
