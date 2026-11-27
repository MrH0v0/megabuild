import sys
from pathlib import Path
import io

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import mc
import isorender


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
    monkeypatch.setattr(isorender, 'Textures', lambda: None)
    monkeypatch.setattr(mc.WorldReader, 'box',
                        lambda *args: (np.zeros((2, 2096, 2), np.int32), ['minecraft:air']))
    scales = []

    def render(ids, palette, a, rotation):
        scales.append(a)
        return Image.new('RGB', (20, 50))

    monkeypatch.setattr(isorender, 'render', render)
    mc.render(0, -64, 0, 1, 2031, 1)
    assert scales == [2]


def test_top_render_distinguishes_redstone_blocks_from_stone(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    monkeypatch.setattr(mc.WorldReader, 'box', lambda *args: (
        np.array([[[1]], [[2]], [[3]]], dtype=np.int32),
        ['minecraft:air', 'minecraft:redstone_block', 'minecraft:stone', 'minecraft:redstone_ore'],
    ))
    png, _ = mc.render(0, 2031, 0, 2, 2031, 0, view='top')
    with Image.open(io.BytesIO(png)) as image:
        assert image.getpixel((1, 1)) == (180, 20, 20)
        assert image.getpixel((5, 1)) == image.getpixel((9, 1)) == (125, 125, 125)
