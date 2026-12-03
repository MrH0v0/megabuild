"""Offline Chunky snapshot selection using a simulated Java CLI."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest

from megabuild import chunky


def write_image(path, kind):
    if kind == 'corrupt':
        path.write_bytes(b'incomplete PNG')
        return
    size = (32, 20) if kind != 'wrong_size' else (16, 10)
    image = Image.new('RGB', size, 'skyblue')
    if kind != 'sky':
        image.paste((sum(path.name.encode()) % 128, 0, 0), (3, 3, 12, 9))
    image.save(path)
    if kind == 'truncated':
        path.write_bytes(path.read_bytes()[:-2])


@pytest.fixture
def render(tmp_path, monkeypatch):
    monkeypatch.setattr(chunky, '_launch_args', lambda _: ['chunky'])
    monkeypatch.setattr(chunky.mc.WorldReader, '_allocated_chunks', lambda *_: {(0, 0)})
    world = tmp_path / 'world'
    world.mkdir()
    output = tmp_path / 'output'

    def invoke(snapshots=(), fallback=None):
        calls = []

        def fake_run(args, **kwargs):
            if '-render' in args:
                calls.append('-render')
                directory = output / 'snapshots'
                directory.mkdir()
                for order, (name, kind) in enumerate(snapshots):
                    path = directory / name
                    write_image(path, kind)
                    os.utime(path, (1_700_000_000 + order,) * 2)
            else:
                assert '-snapshot' in args
                calls.append('-snapshot')
                if fallback is None:
                    return SimpleNamespace(returncode=1)
                write_image(Path(args[-1]), fallback)
            return SimpleNamespace(returncode=0)

        monkeypatch.setattr(chunky.subprocess, 'run', fake_run)
        status = chunky.render_chunky(world, (0, 0, 0, 15, 15, 15),
                                      {'eye': [26, 12, 25], 'target': [6, 5, 4], 'fov': 45},
                                      output, java='fake-java', client_jar='unused', jar='unused',
                                      width=32, height=20, spp=8)
        assert json.loads(Path(status.scene).read_text())['sdfVersion'] == 9
        return status, calls

    return invoke


@pytest.mark.parametrize('snapshots,selected', [
    ([('scene-8.png', 'valid'), ('scene-4.png', 'valid')], 'scene-8.png'),
    ([('scene-8.png', 'corrupt'), ('scene-0008.png', 'valid'), ('scene-6.png', 'valid')], 'scene-0008.png'),
    ([('scene-2.png', 'valid'), ('scene-6.png', 'valid'), ('scene-8.png', 'sky')], 'scene-6.png'),
])
def test_reuses_valid_snapshot_before_second_cli(render, snapshots, selected):
    status, calls = render(snapshots)
    assert status.enabled and calls == ['-render']
    image = Path(status.image)
    source = image.parent / 'snapshots' / selected
    assert selected in status.reason and image.name == 'path-traced.png'
    assert image.read_bytes() == source.read_bytes()


@pytest.mark.parametrize('snapshots', [[], [('scene-8.png', 'corrupt')], [('scene-8.png', 'wrong_size')],
                                       [('scene-8.png', 'sky')], [('scene-8.png', 'truncated')]])
def test_missing_or_invalid_snapshot_uses_cli_fallback(render, snapshots):
    status, calls = render(snapshots, fallback='valid')
    assert status.enabled and calls == ['-render', '-snapshot']


@pytest.mark.parametrize('kind,reason', [('wrong_size', 'dimensions'), ('sky', 'foreground edges')])
def test_invalid_fallback_is_rejected(render, kind, reason):
    status, calls = render(fallback=kind)
    assert calls == ['-render', '-snapshot']
    assert not status.enabled and status.image is None and reason in status.reason


def test_discover_prefers_chunky_25_over_24_and_rejects_24_on_263_world(tmp_path, monkeypatch):
    monkeypatch.delenv('CHUNKY_JAR', raising=False)
    old_jar = tmp_path / 'tools' / 'chunky' / 'chunky-core-2.4.6.jar'
    new_jar = tmp_path / 'mcserver' / 'megabuild-audit' / 'chunky-setup-abc' / 'settings' / 'lib' / 'chunky-core-2.5.0-SNAPSHOT.jar'
    old_jar.parent.mkdir(parents=True)
    new_jar.parent.mkdir(parents=True)
    old_jar.write_bytes(b'old')
    new_jar.write_bytes(b'new')
    assert chunky.discover(tmp_path) == new_jar.resolve()

    world = tmp_path / 'world263'
    (world / 'dimensions' / 'minecraft' / 'overworld' / 'region').mkdir(parents=True)
    status = chunky.render_chunky(
        world, (0, 0, 0, 15, 15, 15), {'eye': [26, 12, 25], 'target': [6, 5, 4], 'fov': 45},
        tmp_path / 'out24', java='fake-java', client_jar='unused', jar=old_jar, width=32, height=20, spp=4,
    )
    assert not status.enabled and '2.5+' in status.reason
