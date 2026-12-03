"""Final render backend selection, bounded ray packets and a real 26.3 smoke test."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
from PIL import Image
import pytest

from megabuild import chunky, mcp_server, renderer
from megabuild.anvil import AnvilWorld, ChunkBuffer, DATA_VERSION, nbt
from megabuild.geometry import VoxelPatch


MAIN = 'se.llbit.chunky.main.Chunky'
CAMERA = dict(eye=[8, 8, 29], target=[8, 5, 8], fov=46)
BOX = (0, 0, 0, 15, 15, 15)


def jar_file(path, headers='', entries=None):
    with ZipFile(path, 'w') as archive:
        archive.writestr('META-INF/MANIFEST.MF', 'Manifest-Version: 1.0\r\n' + headers)
        for name, data in (entries or {}).items():
            archive.writestr(name, data)
    return path


@pytest.mark.parametrize('headers,entries,version', [
    ('Implementation-Version: 2.4.6\r\nSpecification-Version: 2.9.0', {}, (2, 4, 6)),
    ('Specification-Version: 2.5\r\nBundle-Version: 3.0', {}, (2, 5, 0)),
    ('Bundle-Version: 2.5.0.SNAPSHOT', {}, (2, 5, 0)),
    ('', {'META-INF/maven/se.llbit/chunky-core/pom.properties': 'version=2.4.6'}, (2, 4, 6)),
    ('', {'se/llbit/chunky/main/Version.properties': 'version=2.5.0-SNAPSHOT.495'}, (2, 5, 0)),
    ('Implementation-Version: unknown', {}, None),
])
def test_metadata_precedes_misleading_filename(tmp_path, headers, entries, version):
    path = jar_file(tmp_path / 'chunky-core-9.9.jar', headers, entries)
    assert chunky._jar_version(path) == version
    renamed = path.rename(tmp_path / 'renamed.jar')
    assert chunky._jar_version(renamed) == version


def test_unrelated_metadata_does_not_identify_a_core_version(tmp_path):
    path = jar_file(tmp_path / 'unknown.jar', '\r\nName: dependency\r\nImplementation-Version: 8.0',
                    {'META-INF/maven/other/codec/pom.properties': 'version=8.0'})
    assert chunky._jar_version(path) is None
    named = path.rename(tmp_path / 'chunky-core-2.4.6.jar')
    assert chunky._jar_version(named) == (2, 4, 6)
    named.write_bytes(b'not a zip')
    assert chunky._jar_version(named) == (2, 4, 6)
    assert chunky._jar_version(tmp_path / 'absent') is None


def test_discover_and_classpath_agree_on_one_core(tmp_path, monkeypatch):
    monkeypatch.delenv('CHUNKY_JAR', raising=False)
    lib = tmp_path / 'tools/chunky'
    lib.mkdir(parents=True)
    jar_file(lib / 'chunky-core-9.9.jar', f'Main-Class: {MAIN}\nImplementation-Version: 2.4.6')
    selected = jar_file(lib / 'chunky-core-2.3.jar', f'Main-Class: {MAIN}\nImplementation-Version: 2.5.0')
    jar_file(lib / 'renamed-old.jar', entries={'se/llbit/chunky/main/Chunky.class': b''})
    jar_file(lib / 'chunky-core-unversioned.jar')
    dependency = jar_file(lib / 'codec.jar', 'Main-Class: some.other.Tool')
    assert chunky.discover(tmp_path) == selected
    cp, libraries, main = chunky._launch_args(selected)
    assert (cp, main) == ('-cp', MAIN)
    assert list(map(Path, libraries.split(os.pathsep))) == [selected, dependency]


def saved_png(path, size):
    with Image.open(path) as image:
        assert image.format == 'PNG' and image.size == size
        image.verify()
    with Image.open(path) as image:
        assert np.ptp(np.asarray(image.convert('RGB')), axis=(0, 1)).max() > 0


@pytest.mark.parametrize('version,reason', [('2.4.6', '2.4.6'), (None, 'unknown')])
def test_263_rejects_incompatible_core_before_java(worksite, monkeypatch, version, reason):
    api = mcp_server.MegaBuild()
    api.layer_commit(worksite.name, blockout=[dict(id='wall', kind='wall', bbox=[5, 0, 5, 10, 8, 8])])
    headers = f'Main-Class: {MAIN}\n' + (f'Implementation-Version: {version}' if version else '')
    jar = jar_file(worksite / 'selected.jar', headers)
    monkeypatch.setenv('CHUNKY_JAR', str(jar))
    monkeypatch.setattr(mcp_server, 'lab_config', lambda: SimpleNamespace(
        java=lambda: pytest.fail('should not start the JVM'), CLIENT_JAR=jar))
    report, path = api.render(worksite.name, name='final', quality='final', use_chunky=True,
                              camera=CAMERA, width=48, height=32)
    assert report['engine'] == 'megabuild' and report['ssaa'] == 2
    status = report['chunky']
    assert not status['enabled'] and '2.5+' in status['reason'] and reason in status['reason']
    saved_png(path, (48, 32))


@pytest.mark.parametrize('java', [None, '', lambda: None])
def test_empty_java_disables_optional_backend(tmp_path, java):
    status = chunky.render_chunky(tmp_path, BOX, CAMERA, tmp_path / 'out', java=java,
                                  client_jar='unused', jar='chunky-core-2.5.jar')
    assert not status.enabled and 'Java' in status.reason and not (tmp_path / 'out').exists()


@pytest.mark.parametrize('mode,reason', [('missing', 'Java 25 not found'), ('old', 'Java 25 or newer')])
def test_isolated_java_discovery_falls_back_through_public_api(worksite, mode, reason):
    # Real lab.java / mc.find_java in a fresh interpreter, with no inherited Minecraft installation.
    fake_install = worksite / 'install'
    version_dir = fake_install / 'minecraft/versions/26.3'
    version_dir.mkdir(parents=True)
    (version_dir / '26.3.json').write_text(json.dumps({
        'javaVersion': {'component': 'absent-in-render-test', 'majorVersion': 25}}))
    jar = jar_file(worksite / 'core.jar', f'Main-Class: {MAIN}\nImplementation-Version: 2.5.0')
    env = dict(os.environ, PATH=str(fake_install), CHUNKY_JAR=str(jar), MC_LAB_INSTANCE='main')
    env.pop('JAVA', None)
    if mode == 'old':
        java = shutil.which('java')
        if not java or not 0 < chunky.mc._java_major(java) < 25:
            # Portable low-version CLI fixture for hosts with only a current JRE.
            exe = fake_install / ('java.cmd' if os.name == 'nt' else 'java')
            exe.write_text('@echo openjdk version "17.0.8" 1>&2\n' if os.name == 'nt' else
                           '#!/bin/sh\necho \'openjdk version "17.0.8"\' >&2\n', encoding='ascii')
            exe.chmod(0o755)
            java = str(exe)
        env['JAVA'] = java
    program = """
from pathlib import Path
import sys
from lab import lab
from megabuild import mcp_server
run = Path(sys.argv[1])
lab.INSTALL = run / 'install'
lab.GAME = lab.INSTALL / 'minecraft'
lab.CLIENT_JAR = lab.GAME / 'versions/26.3/26.3.jar'
mcp_server.AUDIT = run.parent
mcp_server.MegaBuild().render(run.name, name='final', quality='final', use_chunky=True, width=48, height=32)
"""
    subprocess.run([sys.executable, '-c', program, str(worksite)], env=env, check=True, timeout=30)
    path = worksite / 'renders/final.png'
    saved_png(path, (48, 32))
    report = json.loads(path.with_suffix('.json').read_text(encoding='utf-8'))
    assert report['engine'] == 'megabuild' and report['ssaa'] == 2
    assert not report['chunky']['enabled'] and reason in report['chunky']['reason']


@pytest.mark.parametrize('width', [1920, 1921, 4096])
@pytest.mark.parametrize('quality', ['draft', 'final'])
def test_public_software_width_and_batch_budget(worksite, monkeypatch, width, quality):
    monkeypatch.setenv('CHUNKY_JAR', str(worksite / 'missing.jar'))
    monkeypatch.setattr(mcp_server, 'lab_config', lambda: SimpleNamespace(java=lambda: 'unused', CLIENT_JAR=None))
    batches = []
    paint = renderer._paint

    def measured(scene, materials, origins, direction, *args, **kw):
        batches.append(len(direction))
        return paint(scene, materials, origins, direction, *args, **kw)

    monkeypatch.setattr(renderer, '_paint', measured)
    height = 21  # Multiple full-width bands and both image edges at each sample rate.
    report, path = mcp_server.MegaBuild().render(worksite.name, name='wide', quality=quality, use_chunky=True,
                                                camera=CAMERA, width=width, height=height)
    assert report['engine'] == 'megabuild'
    assert report['ssaa'] == (2 if quality == 'final' else 1)
    if quality == 'final':
        assert not report['chunky']['enabled']
    assert 1 < len(batches) and max(batches) <= 24_576
    saved_png(path, (width, height))


@pytest.mark.parametrize('view', ['perspective', 'south'])
def test_split_paint_matches_full_frame_lanczos(monkeypatch, view):
    patch = VoxelPatch()
    patch.paint((5, 1, 6, 10, 12, 9), 'stone')
    engine = renderer.Renderer(patch, BOX, light=renderer.Light(shadows=False))
    draw = (lambda **kw: engine.perspective(CAMERA, **kw)) if view == 'perspective' else (
        lambda **kw: engine.elevation(view, **kw))
    expected = draw(width=96, height=74).resize((48, 37), Image.Resampling.LANCZOS)
    monkeypatch.setattr(renderer, '_MAX_PAINT_RAYS', 137)  # Split across rows and through the halo.
    actual = draw(width=48, height=37, ssaa=2)
    np.testing.assert_array_equal(np.asarray(actual), np.asarray(expected))


@pytest.mark.parametrize('width,height', [(True, 20), (20, False), (4097, 1)])
def test_invalid_dimensions(worksite, width, height):
    engine = renderer.Renderer(VoxelPatch(), BOX)
    with pytest.raises(ValueError):
        engine.perspective(CAMERA, width=width, height=height)
    with pytest.raises(ValueError):
        mcp_server.MegaBuild().render(worksite.name, name='bad', width=width, height=height)


def test_real_chunky_263_micro_scene(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    roots = [root, root.parent.parent] if root.parent.name == '.remio-worktrees' else [root]
    base = tmp_path / '真实 渲染'
    cores = (chunky.discover(r) for r in roots)
    core = next((p for p in cores if p and (chunky._jar_version(p) or ()) >= (2, 5)), None)
    client_dirs = [r / 'mcserver/lab/minecraft' for r in roots] + [Path(chunky.mc.MC)]
    client = next((d / 'versions/26.3/26.3.jar' for d in client_dirs if (d / 'versions/26.3/26.3.jar').is_file()), None)
    java = None
    if core and client:
        # The worker can read a lab JRE even when Windows disallows executing its DLLs in place.
        for r in roots:
            for exe in (r / 'mcserver/lab/java25').glob('*/bin/java.exe'):
                local = base / exe.parents[1].name
                shutil.copytree(exe.parents[1], local, dirs_exist_ok=True)
                candidate = local / 'bin/java.exe'
                if chunky.mc._java_major(str(candidate)) >= 25:
                    java = candidate
                    break
            if java:
                break
        if java is None:
            java = next((p for p in (os.environ.get('JAVA'), shutil.which('java'))
                         if p and chunky.mc._java_major(p) >= 25), None)
    missing = [name for name, item in [('Chunky 2.5+', core), ('Java 25+', java), ('26.3 client JAR', client)] if not item]
    if missing:
        pytest.skip('unverified: missing ' + ', '.join(missing))

    lib = base / 'tools/chunky'
    lib.mkdir(parents=True)
    for source in core.parent.glob('*.jar'):
        shutil.copyfile(source, lib / source.name)
    jar_file(lib / 'chunky-core-2.4.6.jar', f'Main-Class: {MAIN}\nImplementation-Version: 2.4.6')
    textures = base / 'client.jar'
    shutil.copyfile(client, textures)
    monkeypatch.delenv('CHUNKY_JAR', raising=False)
    chosen = chunky.discover(base)
    assert chosen == lib / core.name
    classpath = [Path(p) for p in chunky._launch_args(chosen)[1].split(os.pathsep)]
    assert classpath[0] == chosen and lib / 'chunky-core-2.4.6.jar' not in classpath
    world = base / 'world'
    world.mkdir()
    nbt.save_file(world / 'level.dat', {'Data': {'DataVersion': DATA_VERSION, 'version': 19133, 'LevelName': 'Smoke'}})
    part = ChunkBuffer(0, 0)
    for x in range(2, 14):
        for y in range(1, 12):
            part.set_block(x, y, 8, 'red_concrete' if x < 8 else 'white_concrete')
    with AnvilWorld(world).edit() as edit:
        edit.write_region(0, 0, {(0, 0): part.payload()})
    status = chunky.render_chunky(world, BOX, CAMERA, base / 'output', java=java, client_jar=textures,
                                  jar=chosen, width=96, height=64, spp=4, timeout=30, memory='512M')
    assert status.enabled, (status.reason, status.log)
    scene = json.loads(Path(status.scene).read_text(encoding='utf-8'))
    assert scene['sdfVersion'] == 10 and scene['chunkList'] == [[0, 0]]
    saved_png(status.image, (96, 64))
    with Image.open(status.image) as image:
        rgb = np.asarray(image.convert('RGB'), dtype=np.int16)
        assert np.count_nonzero(rgb[:, :, 0] > rgb[:, :, 2] + 30) > 100  # The red half of the wall.
