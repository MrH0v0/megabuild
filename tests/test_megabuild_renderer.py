"""Deterministic lighting, geometry and large-view gates for the sparse renderer."""
from io import BytesIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.geometry import VoxelPatch
from megabuild.anvil import AnvilWorld, ChunkBuffer, GeometryReader, mc, nbt
from megabuild.chunky import final_render, render_chunky, write_scene
from megabuild.renderer import Light, Renderer, _TilePool, _paint, _sunlit, _trace, ambient_occlusion, fog_amount


@pytest.fixture
def jar(tmp_path):
    path = tmp_path / 'textures.jar'
    assets = {'stone': (190, 187, 181, 255), 'smooth_quartz': (244, 239, 226, 255),
              'glass': (150, 209, 237, 160), 'water_still': (190, 200, 245, 255)}
    with ZipFile(path, 'w') as archive:
        for name, color in assets.items():
            out = BytesIO()
            Image.new('RGBA', (16, 16), color).save(out, 'PNG')
            archive.writestr(f'assets/minecraft/textures/block/{name}.png', out.getvalue())
    return path


def test_sun_casts_west_to_east_shadow(jar):
    patch = VoxelPatch()
    patch.paint((-7, 0, -5, 7, 0, 5), 'smooth_quartz')
    patch.paint((-2, 1, -1, -2, 5, 1), 'stone')
    light = Light(azimuth=270, elevation=45)
    renderer = Renderer(patch, (-7, 0, -5, 7, 5, 5), client_jar=jar, light=light)
    points = np.array([[.5, 1, .5], [-5.5, 1, .5], [.5, 1, 3.5]])
    faces = np.array([3, 3, 3])
    visible = _sunlit(renderer.scene, renderer.materials, points, faces, light.sun)
    assert visible.tolist() == [False, True, True]
    opposite = _sunlit(renderer.scene, renderer.materials, points, faces, Light(90, 45).sun)
    assert opposite.tolist() == [True, False, True]


def test_concave_corner_ao_is_darker(jar):
    patch = VoxelPatch()
    patch.paint((-9, 0, -9, 9, 0, 9), 'stone')
    patch.paint((0, 1, 1, 2, 2, 1), 'stone')
    patch.paint((1, 1, -1, 1, 2, 2), 'stone')
    renderer = Renderer(patch, (-9, 0, -9, 9, 2, 9), client_jar=jar)
    ao = ambient_occlusion(renderer.scene, renderer.materials,
                           np.array([[.5, 1, .5], [-6.5, 1, -6.5]]), np.array([3, 3]))
    assert 0 < ao[0] < .89
    assert ao[1] == 1


def test_fog_grows_with_distance_and_drops_at_altitude():
    light = Light()
    distances = np.array([0, 256, 1024, 2000, 4800])
    fog = fog_amount(distances, 80, light)
    assert fog[0] == 0 and (np.diff(fog) > 0).all()
    assert fog_amount(2000, 70, light) > fog_amount(2000, 1280, light)


def test_glass_and_water_composite_preceding_geometry(jar):
    def rgb(front=None, back=True):
        patch = VoxelPatch()
        if front:
            patch.put(0, 0, 1, front)
        if back:
            patch.put(0, 0, 0, 'smooth_quartz')
        r = Renderer(patch, (0, 0, 0, 0, 0, 1), client_jar=jar,
                     light=Light(shadows=False, ambient_occlusion=False))
        color = _paint(r.scene, r.materials, np.array((.5, .5, 4.)), np.array(((0., 0., -1.),)),
                       np.array([[35., 61., 90.]]), 30, r.light, 200)
        return color[0].astype(float)
    stone = rgb()
    for front in ('glass', 'water[level=0]'):
        composite = rgb(front)
        only = rgb(front, False)
        assert np.linalg.norm(stone - composite) > 1
        assert np.linalg.norm(stone - composite) < np.linalg.norm(stone - only)


def test_stair_slab_geometry_is_visible_at_half_block(jar):
    patch = VoxelPatch()
    patch.put(0, 0, 0, 'smooth_quartz_slab[type=bottom]')
    patch.put(1, 0, 0, 'smooth_quartz_stairs[facing=north,half=bottom,shape=straight]')
    render = Renderer(patch, (0, 0, 0, 1, 1, 0), client_jar=jar)
    origins = np.array([[.5, 3., .5], [1.5, 3., .25], [1.5, 3., .75]])
    directions = np.tile((0., -1., 0.), (3, 1))
    state, depth, faces = _trace(render.scene, render.materials, origins, directions, 10)
    assert state.tolist() == [1, 2, 2]
    assert depth.tolist() == [2.5, 2., 2.5]
    assert faces.tolist() == [3, 3, 3]


def test_large_banded_elevation_and_two_x_supersampling(jar):
    patch = VoxelPatch()
    patch.paint((-6, 0, -3, 6, 8, 0), 'smooth_quartz')
    r = Renderer(patch, (-128, 0, -16, 128, 80, 16), client_jar=jar)
    im = r.elevation('south', width=2400, height=2000)
    assert im.size == (2400, 2000)
    assert im.getpixel((1200, 1320)) != im.getpixel((400, 1320))
    softened = r.elevation('north', width=211, height=161, ssaa=2)
    assert softened.size == (211, 161)
    assert len(softened.getcolors(100000)) > 100


@pytest.mark.parametrize('distance', [3000, 4650, float('inf')])
def test_far_perspective_renders_geometry_and_range(distance, jar):
    patch = VoxelPatch()
    patch.paint((-12, 0, -10, 12, 78, 0), 'smooth_quartz')
    r = Renderer(patch, (-12, 0, -10, 12, 78, 0), client_jar=jar, light=Light(fog_distance=12000))
    camera = {'eye': [0, 40, 2800 if distance == 3000 else 4400],
              'target': [0, 40, 0], 'fov': 4, 'max_distance': distance}
    im = r.perspective(camera, width=161, height=101)
    assert im.getpixel((80, 50)) != im.getpixel((30, 50))


def test_geometry_reader_keeps_palette_and_packed_indices(tmp_path):
    world = tmp_path / 'real-format'
    world.mkdir()
    aw = AnvilWorld(world)
    chunk = ChunkBuffer(-1, 1)
    chunk.set_block(-3, 2031, 25, 'diorite_wall[north=tall,up=false]')
    chunk.set_block(-2, 2031, 25, 'andesite')
    chunk.set_block(-4, -64, 25, 'water[level=8]')
    tag = chunk.to_nbt()
    tag['sections'][0]['SkyLight'] = nbt.ByteArray(bytes(2048))
    import zlib

    with aw.edit() as editor:
        editor.write_region(-1, 0, {(-1, 1): b'\x02' + zlib.compress(nbt.dumps(tag))})
    fast, legacy = GeometryReader(str(world)), mc.WorldReader(str(world))
    for point in ((-3, 2031, 25), (-2, 2031, 25), (-4, -64, 25), (-16, 0, 16), (-16, 200, 16)):
        assert fast.block(*point) == legacy.block(*point)


def test_unavailable_chunky_returns_real_software_supersampling(tmp_path, monkeypatch, jar):
    monkeypatch.setenv('CHUNKY_JAR', str(tmp_path / 'missing.jar'))
    status = render_chunky(tmp_path, (0, 0, 0, 3, 3, 3), {}, tmp_path / 'chunky', java='java', client_jar=jar)
    assert not status.enabled and status.image is None
    patch = VoxelPatch()
    patch.paint((0, 0, 0, 3, 3, 3), 'smooth_quartz')
    renderer = Renderer(patch, (0, 0, 0, 3, 3, 3), client_jar=jar)
    camera = {'eye': (7, 8, 12), 'target': (2, 2, 2), 'fov': 36}
    image, report = final_render(renderer, camera, width=90, height=72, chunky=status)
    assert image.size == (90, 72)
    assert report['engine'] == 'megabuild' and report['ssaa'] == 2 and not report['chunky']['enabled']


@pytest.mark.parametrize('options,exposure', [({}, .79), ({'exposure': .75}, .75)])
def test_chunky_scene_preserves_high_clip_and_world_camera(tmp_path, monkeypatch, options, exposure):
    monkeypatch.setattr(mc.WorldReader, '_allocated_chunks', lambda *_: {(64, 65), (64, 64)})
    path = tmp_path / 'scene.json'
    write_scene(tmp_path, (1024, 1970, 1024, 1055, 2031, 1055),
                {'eye': [1040, 2035, 1100], 'target': [1040, 2011, 1040], 'fov': 50},
                path, width=800, height=400, **options)
    scene = json.loads(path.read_text())
    assert (scene['yClipMin'], scene['yClipMax']) == (1970, 2032)
    assert scene['chunkList'] == [[64, 64], [64, 65]]
    assert scene['octreeImplementation'] == 'BIGPACKED'
    assert scene['exposure'] == exposure
    assert scene['sky']['mode'] == 'GRADIENT'
    assert scene['camera']['position'] == dict(x=1040, y=2035, z=1100)
    assert scene['camera']['orientation']['yaw'] == pytest.approx(-np.pi / 2)
    assert scene['camera']['orientation']['pitch'] > -np.pi / 2
    assert 20 < scene['camera']['fov'] < 30


@pytest.mark.parametrize('settings,heap,deadline', [({}, '8G', 600), (
    {'CHUNKY_MEMORY': '384M', 'CHUNKY_TIMEOUT': '49'}, '384M', 49)])
def test_chunky_heap_and_timeout_reach_both_cli_invocations(tmp_path, monkeypatch, jar, settings, heap, deadline):
    from megabuild import chunky

    for name in ('CHUNKY_MEMORY', 'CHUNKY_TIMEOUT'):
        monkeypatch.delenv(name, raising=False)
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(chunky, '_launch_args', lambda _: ['chunky'])
    monkeypatch.setattr(mc.WorldReader, '_allocated_chunks', lambda *_: {(0, 0)})
    commands = []

    def fake_run(args, *, timeout, **options):
        commands.append((args, timeout))
        if '-snapshot' in args:
            image = Image.new('RGB', (40, 24), 'skyblue')
            image.paste((255, 255, 255), (7, 5, 31, 19))
            image.save(args[-1])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(chunky.subprocess, 'run', fake_run)
    world = tmp_path / 'world'
    world.mkdir()
    result = render_chunky(world, (0, 0, 0, 15, 100, 15),
                           {'eye': [25, 85, 25], 'target': [4, 55, 4], 'fov': 40},
                           tmp_path / 'chunky', java='java', client_jar=jar,
                           width=40, height=24, jar=jar, exposure=.77)
    assert result.enabled
    assert len(commands) == 2
    assert all(f'-Xmx{heap}' in args and timeout == deadline for args, timeout in commands)
    assert '-reload-chunks' not in commands[0][0]
    assert json.loads(Path(result.scene).read_text())['exposure'] == .77


def test_packed_section_palette_sizes_all_round_trip():
    pool = _TilePool()
    values = []
    for cardinality in (2, 4, 16, 256, 300):
        ids = np.arange(4096, dtype=np.uint16) % cardinality
        palette = np.arange(300, 300 + cardinality, dtype=np.uint16)
        pool.add(ids, palette)
        values.append(palette[ids])
    pool.finish()
    for row, ids in enumerate(values):
        np.testing.assert_array_equal(pool.read(np.full(4096, row), np.arange(4096)), ids)


def test_parallel_ray_on_top_edge_hits_after_empty_sections(jar):
    patch = VoxelPatch()
    patch.put(0, 64, 2, 'stone')
    patch.put(160, 64, 0, 'gold_block')
    renderer = Renderer(patch, (0, 64, 0, 160, 64, 2), client_jar=jar)
    origin = np.array([0.5, np.nextafter(65., -np.inf), 0.5])
    ray = np.array([[1., 5e-13, 0.]])
    hits, distances, _ = _trace(renderer.scene, renderer.materials, origin, ray, 200)
    assert renderer.scene.palette[hits[0]] == 'minecraft:gold_block'
    assert distances[0] == pytest.approx(159.5)
