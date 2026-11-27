import sys
from pathlib import Path
import io
from zipfile import ZipFile

import numpy as np
from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import mc
import isorender


def patch_top_section(monkeypatch, ids, palette):
    def section(self, x1, y1, z1, *end, **kwargs):
        yield (x1, y1, z1), ids, palette

    monkeypatch.setattr(mc.WorldReader, '_box_sections', section)


def test_region_reads_one_chunk_without_reading_unrelated_sectors(tmp_path, monkeypatch):
    region = tmp_path / 'r.-1.0.mca'
    mc.nbt.write_region(region, {(31, 0): mc.nbt.dumps({'xPos': mc.nbt.Int(-1)}),
                                 (30, 0): mc.nbt.dumps({'xPos': mc.nbt.Int(-2)})})
    with region.open('ab') as file:
        file.truncate(1_048_576)
    read_sizes = []

    class Reader:
        def __enter__(self):
            self.file = region.open('rb')
            return self

        def __exit__(self, *exc):
            self.file.close()

        def seek(self, *args):
            return self.file.seek(*args)

        def read(self, size):
            data = self.file.read(size)
            read_sizes.append(len(data))
            return data

    monkeypatch.setattr(mc.nbt, 'open', lambda *_: Reader(), raising=False)
    assert mc.nbt.read_chunk(region, -1, 0) == {'xPos': -1}
    assert mc.nbt.read_chunk(region, -3, 0) is None
    assert read_sizes[:2] == [4, 5]
    assert read_sizes[-1] == 4
    assert sum(read_sizes) < 4096


def test_corrupt_chunk_is_not_reported_as_air(tmp_path):
    region = tmp_path / 'dimensions/minecraft/overworld/region/r.-1.0.mca'
    region.parent.mkdir(parents=True)
    mc.nbt.write_region(region, {(31, 0): mc.nbt.dumps({'xPos': mc.nbt.Int(-1)})})
    with region.open('r+b') as file:
        file.truncate(8198)
    with pytest.raises(OSError, match=r'chunk \(-1, 0\).*truncated chunk payload'):
        mc.WorldReader(tmp_path).block(-1, 2031, 0)
    assert mc.WorldReader(tmp_path, strict=False).block(-1, 2031, 0) is None


def test_uniform_sections_share_indexes_without_sharing_palette(tmp_path, monkeypatch):
    region = tmp_path / 'dimensions/minecraft/overworld/region/r.0.0.mca'
    region.parent.mkdir(parents=True)
    region.touch()
    monkeypatch.setattr(mc.nbt, 'read_chunk', lambda *_: {
        'sections': [
            {'Y': 0, 'block_states': {'palette': ['minecraft:stone']}},
            {'Y': 126, 'block_states': {'palette': ['minecraft:gold_block']}},
        ],
    })
    reader = mc.WorldReader(tmp_path)
    assert reader.block(0, 0, 0) == 'minecraft:stone'
    assert reader.block(0, 2031, 0) == 'minecraft:gold_block'
    _, sections = reader.chunk(0, 0)
    assert np.shares_memory(sections[0][0], sections[126][0])


def test_isometric_scale_accounts_for_projected_height(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    _uniform_chunks(tmp_path, {(0, 0): 'minecraft:gold_block'})
    raw, _, info = mc.render_view(0, -64, 0, 1, 2031, 1, style='flat', max_px=64)
    assert max(info['pixels']) <= 64
    with Image.open(io.BytesIO(raw)) as image:
        assert (np.asarray(image) == (240, 200, 60)).all(axis=2).any()


def test_top_render_distinguishes_redstone_blocks_from_stone(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    patch_top_section(monkeypatch,
        np.array([[[1]], [[2]], [[3]]], dtype=np.int32),
        ['minecraft:air', 'minecraft:redstone_block', 'minecraft:stone', 'minecraft:redstone_ore'],
    )
    png, _ = mc.render(0, 2031, 0, 2, 2031, 0, view='top')
    with Image.open(io.BytesIO(png)) as image:
        assert image.getpixel((1, 1)) == (180, 20, 20)
        assert image.getpixel((5, 1)) == image.getpixel((9, 1)) == (125, 125, 125)


def test_top_palette_preserves_dyed_material_and_end_stone_colors(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    patch_top_section(monkeypatch,
        np.arange(1, 6).reshape(5, 1, 1),
        ['minecraft:air', 'minecraft:white_wool', 'minecraft:black_wool', 'minecraft:red_concrete',
         'minecraft:blue_concrete', 'minecraft:end_stone'],
    )
    png, _ = mc.render(0, 64, 0, 4, 64, 0, view='top', max_px=5)
    with Image.open(io.BytesIO(png)) as image:
        assert image.size == (5, 1)
        assert [image.getpixel((x, 0)) for x in range(5)] == [
            (234, 236, 237), (21, 21, 26), (142, 33, 33), (45, 47, 143), (220, 223, 158),
        ]


def test_textured_iso_does_not_draw_a_barrier(monkeypatch):
    monkeypatch.setattr(isorender, 'Textures', lambda: None)
    ids = np.ones((1, 1, 1), np.int32)
    visible = isorender.render(ids, ['minecraft:air', 'minecraft:barrier'], sky=False)
    assert visible.getbbox() is None


def test_elevation_keeps_half_block_height_and_world_axes(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    patch_top_section(monkeypatch,
        np.array([[[1]], [[2]]], dtype=np.int32),
        ['minecraft:air', 'minecraft:quartz_slab', 'minecraft:gold_block'],
    )
    png, path, info = mc.render_view(1, 2031, -1, 0, 2031, -1, view='south', style='flat')
    assert info['bounds'] == [0, 2031, -1, 1, 2031, -1]
    assert info['axes'] == {'right': '+X', 'up': '+Y'}
    assert Path(path).read_bytes() == png
    with Image.open(io.BytesIO(png)) as image:
        assert image.getpixel((1, 1)) == (25, 35, 60)
        assert image.getpixel((1, 5)) == (235, 230, 225)
        assert image.getpixel((9, 1)) == (240, 200, 60)
    assert mc.render(0, 2031, -1, 1, 2031, -1, view='south')[1] != path


def _uniform_chunks(server, chunks):
    region = server / 'world' / 'region'
    region.mkdir(parents=True, exist_ok=True)
    nbt = mc.nbt
    mc.nbt.write_region(region / 'r.0.0.mca', {
        location: nbt.dumps({'sections': nbt.List(nbt.TAG_COMPOUND, [{
            'Y': 0, 'block_states': {'palette': nbt.List(nbt.TAG_COMPOUND, [{'Name': state}])},
        }])})
        for location, state in chunks.items()
    })


def test_render_rejects_chunk_rewritten_during_capture(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    bounds = (0, 0, 0, 31, 0, 0)
    _uniform_chunks(tmp_path, {(0, 0): 'minecraft:gold_block', (1, 0): 'minecraft:gold_block'})
    before = mc.render_view(*bounds, view='south', style='flat')[2]['world_revision']
    original = mc.WorldReader.chunk

    def mutate_after_first_read(reader, cx, cz):
        chunk = original(reader, cx, cz)
        if (cx, cz) == (0, 0):
            _uniform_chunks(tmp_path, {(0, 0): 'minecraft:stone', (1, 0): 'minecraft:stone'})
        return chunk

    published = set((tmp_path / 'renders').glob('*.png'))
    with monkeypatch.context() as changes:
        changes.setattr(mc.WorldReader, 'chunk', mutate_after_first_read)
        with pytest.raises(ValueError, match='World changed during capture'):
            mc.render_view(*bounds, view='south', style='flat', max_px=200)
    assert set((tmp_path / 'renders').glob('*.png')) == published
    after = mc.render_view(*bounds, view='south', style='flat')[2]['world_revision']
    assert before != after
    assert mc.render_view(*bounds, view='top')[2]['world_revision'] == after


def test_online_render_requires_acknowledged_save(tmp_path, monkeypatch):
    class RejectedSave:
        def command(self, command):
            assert command == 'save-all flush'
            return 'Could not save the game'

        def close(self):
            pass

    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: True)
    monkeypatch.setattr(mc, 'rcon', RejectedSave)
    with pytest.raises(mc.RconError, match='Could not flush'):
        mc.render_view(0, 0, 0, 0, 0, 0, view='top')
    assert not (tmp_path / 'renders').exists()


def test_numpy_write_rejects_stale_render_before_loading_tickets(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    bounds = (0, 0, 0, 0, 0, 0)
    _uniform_chunks(tmp_path, {(0, 0): 'minecraft:gold_block'})
    stale = mc.render_view(*bounds, view='top')[2]['world_revision']
    _uniform_chunks(tmp_path, {(0, 0): 'minecraft:stone'})

    class Connection:
        def command(self, command):
            assert command == 'save-all flush'
            return 'Saved the game'

        def close(self):
            pass

    monkeypatch.setattr(mc, 'rcon', Connection)
    monkeypatch.setattr(mc.loaded_area, '_load_chunks', lambda self: pytest.fail('stale write loaded tickets'))
    with pytest.raises(ValueError, match='World revision conflict'):
        mc.place_array(0, 0, 0, np.zeros((1, 1, 1), int), ['diamond_block'], expected_revision=stale)
    assert mc.WorldReader().block(0, 0, 0) == 'minecraft:stone'


@pytest.mark.parametrize(('view', 'expected'), [
    ('south', ('diamond_block', 'amethyst_block')),
    ('north', ('stone', 'gold_block')),
    ('east', ('amethyst_block', 'stone')),
    ('west', ('gold_block', 'diamond_block')),
])
def test_sparse_elevation_uses_world_order_across_chunk_boundaries(tmp_path, monkeypatch, view, expected):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    _uniform_chunks(tmp_path, {(0, 0): 'minecraft:gold_block', (1, 0): 'minecraft:stone',
                               (0, 1): 'minecraft:diamond_block', (1, 1): 'minecraft:amethyst_block'})
    raw, _, _ = mc.render_view(0, 0, 0, 31, 0, 31, view=view, max_px=64, style='flat')
    with Image.open(io.BytesIO(raw)) as image:
        assert (image.getpixel((0, 0)), image.getpixel((63, 0))) == tuple(mc.color(name) for name in expected)


def test_sparse_textured_elevation_blends_in_depth_order_above_old_volume_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    monkeypatch.setattr(mc, 'MC', str(tmp_path))
    monkeypatch.setattr(mc, 'VERSION', 'fixture')
    jar = tmp_path / 'versions' / 'fixture' / 'fixture.jar'
    jar.parent.mkdir(parents=True)
    with ZipFile(jar, 'w') as archive:
        for name, rgba in [('red_concrete', (200, 0, 0, 255)), ('glass', (0, 0, 200, 128))]:
            image = Image.new('RGBA', (16, 16), rgba)
            png = io.BytesIO()
            image.save(png, 'PNG')
            archive.writestr(f'assets/minecraft/textures/block/{name}.png', png.getvalue())
    _uniform_chunks(tmp_path, {(0, 0): 'minecraft:red_concrete', (0, 1): 'minecraft:glass'})
    # Use a one-block-deep crop of each uniform section to blend one face.
    raw, _, info = mc.render_view(0, 0, 15, 0, 0, 16, view='south', max_px=16)
    assert info['style'] == 'textured'
    with Image.open(io.BytesIO(raw)) as image:
        assert image.getpixel((8, 8)) == (99, 0, 100)
    _, _, info = mc.render_view(0, 0, -80_001, 31, 31, 16, view='south', max_px=64, style='flat')
    assert info['pixels'] == [64, 64]


@pytest.mark.parametrize('view', ('south', 'north', 'east', 'west'))
def test_incremental_elevation_matches_full_redraw_after_chunk_replacement(tmp_path, monkeypatch, view):
    from worldview import _ELEVATIONS

    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    bounds = (0, 0, 0, 31, 0, 31)
    layout = {(0, 0): 'minecraft:gold_block', (1, 0): 'minecraft:stone',
              (0, 1): 'minecraft:diamond_block', (1, 1): 'minecraft:amethyst_block'}
    _uniform_chunks(tmp_path, layout)

    def render():
        raw, _, info = mc.render_view(*bounds, view=view, max_px=64, style='flat')
        return raw, info

    before, initial = render()
    repeat, unchanged = render()
    assert repeat == before
    assert unchanged['incremental'] == {'base_revision': initial['world_revision'],
                                         'changed_chunks': 0, 'reused_columns': 32}
    layout.pop((0, 0))
    _uniform_chunks(tmp_path, layout)
    changed, delta = render()
    assert delta['world_revision'] != initial['world_revision']
    assert delta['incremental'] == {'base_revision': initial['world_revision'],
                                    'changed_chunks': 1, 'reused_columns': 16}
    _ELEVATIONS.clear()
    fresh, full = render()
    assert fresh == changed and full['world_revision'] == delta['world_revision']


def test_top_render_does_not_drop_stairs(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    patch_top_section(monkeypatch,
        np.ones((1, 1, 1), dtype=np.int32), ['minecraft:air', 'minecraft:quartz_stairs'],
    )
    png, _ = mc.render(0, 2031, 0, 0, 2031, 0, view='top')
    with Image.open(io.BytesIO(png)) as image:
        assert image.getpixel((0, 0)) == (235, 230, 225)


def test_top_columns_combine_sections_without_hiding_blocks_under_light(monkeypatch):
    reader = mc.WorldReader()
    sections = [
        ((-1, 2030, 0), np.array([[[0], [0]], [[1], [0]]]), ['minecraft:light[level=15]', 'minecraft:gold_block']),
        ((-1, 2028, 0), np.array([[[0], [1]], [[1], [0]]]), ['minecraft:air', 'minecraft:stone']),
    ]
    monkeypatch.setattr(reader, '_box_sections', lambda *args, **kwargs: iter(sections))
    heights, ids, palette = reader.column_tops(-1, 2028, 0, 0, 2031, 0)
    assert heights[:, 0].tolist() == [1, 2]
    assert [palette[i] for i in ids[:, 0]] == ['minecraft:stone', 'minecraft:gold_block']


def test_widely_separated_isometric_sections_fit_one_bounded_image(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)

    def sections(self, *bounds):
        for x in (0, 99_999):
            yield (x, 64, 0), np.zeros((1, 1, 1), np.int32), ['minecraft:gold_block']

    monkeypatch.setattr(mc.WorldReader, 'sections', sections)
    raw, _, info = mc.render_view(0, 64, 0, 99_999, 64, 0, style='flat', max_px=128)
    assert max(info['pixels']) <= 128
    with Image.open(io.BytesIO(raw)) as image:
        pixels = np.asarray(image)
        assert (pixels[..., 0] > pixels[..., 2]).any()


def test_isometric_keeps_the_solid_surface_behind_transparency_across_sections(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    monkeypatch.setattr(isorender, 'Textures', lambda: None)

    def sections(self, *bounds):
        # The two blocks project to the same screen position along the view ray.
        yield (0, 0, 0), np.zeros((1, 1, 1), np.int32), ['minecraft:glass']
        yield (-1, -1, -1), np.zeros((1, 1, 1), np.int32), ['minecraft:red_concrete']

    def sprites(self, state):
        rgba = (0, 0, 200, 128) if state == 'minecraft:glass' else (200, 0, 0, 255)
        return np.full((2 * self.a, 2 * self.a, 4), rgba, dtype=np.float32)

    monkeypatch.setattr(mc.WorldReader, 'sections', sections)
    monkeypatch.setattr(isorender.Sprites, '_make', sprites)
    raw, _, info = mc.render_view(-1, -1, -1, 0, 0, 0, max_px=200)
    assert info['style'] == 'textured'
    with Image.open(io.BytesIO(raw)) as image:
        assert image.getpixel((image.width // 2, image.height // 2)) == (99, 0, 100)


def test_streamed_summary_matches_bounded_box_with_missing_sections(tmp_path, monkeypatch):
    region = tmp_path / 'dimensions/minecraft/overworld/region/r.-1.-1.mca'
    region.parent.mkdir(parents=True)
    region.touch()
    monkeypatch.setattr(mc, 'world_dir', lambda: str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    monkeypatch.setattr(mc.nbt, 'read_chunk', lambda _, cx, cz: {
        'sections': [{'Y': 126, 'block_states': {'palette': ['minecraft:gold_block']}}],
    } if (cx, cz) == (31, 31) else None)
    bounds = (-2, 2030, -2, 0, 2031, 0)
    result = mc.describe_box(*bounds)
    assert result == {'size': [3, 2, 3], 'counts': {'minecraft:gold_block': 8, 'minecraft:air': 10},
                      'non_air_bounds': [-2, 2030, -2, -1, 2031, -1]}
    listed = mc.describe_box(*bounds, mode='list', limit=2)
    assert listed == {'total_non_air': 8, 'shown': 2,
                      'blocks': [[-2, 2030, -2, 'minecraft:gold_block'], [-2, 2030, -1, 'minecraft:gold_block']]}


def test_layer_map_rejects_ambiguous_palette(monkeypatch):
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    monkeypatch.setattr(mc.WorldReader, 'box',
                        lambda *args: (np.arange(1, 72).reshape(71, 1, 1), ['air'] + ['x'] * 71))
    with pytest.raises(ValueError, match='too many block states'):
        mc.describe_box(0, 64, 0, 70, 64, 0, mode='layers')


def test_perspective_sees_behind_a_half_block_from_a_high_eye(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    def sections(self, *bounds):
        yield (-1, 2030, -2), np.array([[[1, 0]]], dtype=np.int32), ['minecraft:air', 'minecraft:gold_block']
        yield (-1, 2030, 0), np.zeros((1, 1, 1), dtype=np.int32), ['minecraft:quartz_slab']

    monkeypatch.setattr(mc.WorldReader, 'sections', sections)

    def center(y):
        camera = {'position': [-0.5, y, 2], 'target': [-0.5, y, -2]}
        png, _, info = mc.render_view(-1, 2030, -2, -1, 2030, 0, view='perspective',
                                      camera=camera, max_px=65)
        assert info['camera']['position'] == camera['position']
        with Image.open(io.BytesIO(png)) as im:
            return im.getpixel((im.width // 2, im.height // 2))

    assert center(2030.25) == (169, 165, 162)
    assert center(2030.75) == (172, 144, 43)


def test_perspective_rejects_missing_look_direction():
    with pytest.raises(ValueError, match='position and target must differ'):
        mc.render(0, 64, 0, 3, 64, 3, view='perspective',
                  camera={'position': [2, 65, 1], 'target': [2, 65, 1]})


def test_sparse_perspective_crosses_empty_sections_and_honors_distance(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    _uniform_chunks(tmp_path, {(0, 0): 'minecraft:gold_block'})
    bounds = (0, 0, -60_000, 15, 63, 64)
    camera = {'position': [3.5, 8.5, 48.5], 'target': [3.5, 8.5, 0.5]}

    def middle(distance):
        raw, _, info = mc.render_view(*bounds, view='perspective', max_px=33,
                                      camera=dict(camera, max_distance=distance))
        with Image.open(io.BytesIO(raw)) as image:
            return image.getpixel((16, 9)), info['world_revision']

    visible, revision = middle(60)
    outside, short_revision = middle(30)
    assert visible == (172, 144, 43)
    assert outside == (154, 187, 228)
    assert revision == short_revision
