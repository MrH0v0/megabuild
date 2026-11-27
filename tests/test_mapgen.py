from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mapgen'))
import server
from world import World, package_world


def test_map_generation_stops_on_failed_java_process(tmp_path, monkeypatch):
    spawn = subprocess.Popen

    def failed_process(args, **kwargs):
        return spawn([sys.executable, '-c', 'print("fixture startup failed"); raise SystemExit(7)'], **kwargs)

    monkeypatch.setattr(server.subprocess, 'Popen', failed_process)
    monkeypatch.setattr(server.mc, 'find_java', lambda: 'fixture')
    monkeypatch.setattr(server.mc, 'classpath', lambda: 'fixture')
    with pytest.raises(RuntimeError, match='code 7'):
        server.run(tmp_path)


def test_map_packaging_keeps_previous_release_on_failure(tmp_path, monkeypatch):
    world = tmp_path / 'world'
    world.mkdir()
    (world / 'level.dat').write_bytes(b'fixture level')
    (world / 'session.lock').touch()
    archive = tmp_path / 'map.zip'
    package_world(world, archive)
    original = archive.read_bytes()
    with ZipFile(archive) as bundle:
        assert bundle.namelist() == ['sky-gardens/level.dat']
        assert bundle.testzip() is None

    def interrupted(*args, **kwargs):
        raise OSError('fixture disk error')

    monkeypatch.setattr(ZipFile, 'write', interrupted)
    with pytest.raises(OSError, match='fixture disk error'):
        package_world(world, archive)
    assert archive.read_bytes() == original
    assert not list(tmp_path.glob('.map-*.zip'))


def test_map_buffer_reports_edges_instead_of_silently_dropping_them(tmp_path):
    world = World(1, 0, 16, -64, 384)
    world.set(1, -64, 0, 'stone')
    assert world.top(1, 0) == -64
    assert world.top(1, 0, below=-65) is None
    with pytest.raises(ValueError, match='chunk-aligned'):
        world.save_regions(tmp_path / 'region')
    assert not (tmp_path / 'region').exists()
