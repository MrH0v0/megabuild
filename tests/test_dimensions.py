import io
import json
from pathlib import Path
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
import mc
import mcp_server


def save_chunk(region, block):
    nbt = mc.nbt
    region.mkdir(parents=True)
    state = nbt.Compound(Name=nbt.String(block))
    section = nbt.Compound(Y=nbt.Byte(4), block_states=nbt.Compound(palette=nbt.List(nbt.TAG_COMPOUND, [state])))
    chunk = nbt.Compound(sections=nbt.List(nbt.TAG_COMPOUND, [section]))
    nbt.write_region(region / 'r.0.0.mca', {(0, 0): nbt.dumps(chunk)})


def test_views_and_player_look_use_the_requested_dimension(tmp_path, monkeypatch):
    world = tmp_path / 'world'
    save_chunk(world / 'dimensions/minecraft/overworld/region', 'minecraft:stone')
    save_chunk(world / 'DIM-1/region', 'minecraft:gold_block')
    monkeypatch.setattr(mc, 'world_dir', lambda: str(world))
    monkeypatch.setattr(mc, 'SERVER_DIR', str(tmp_path))
    monkeypatch.setattr(mc, 'is_running', lambda: False)
    dimension = 'minecraft:the_nether'
    assert mcp_server.t_get1(0, 65, 0)[0]['text'] == 'minecraft:stone'
    assert mcp_server.t_get1(0, 65, 0, dimension=dimension)[0]['text'] == 'minecraft:gold_block'
    assert json.loads(mcp_server.t_get(0, 65, 0, 0, 65, 0, dimension=dimension)[0]['text'])['counts'] == {
        'minecraft:gold_block': 1,
    }
    png, _, meta = mc.render_view(0, 65, 0, 0, 65, 0, view='top', dimension=dimension)
    assert meta['dimension'] == dimension
    with Image.open(io.BytesIO(png)) as image:
        assert image.getpixel((0, 0)) == (240, 200, 60)

    monkeypatch.setattr(mc, 'players', lambda: ['Fixture'])
    monkeypatch.setattr(mc, 'entity_floats', lambda name, path: [0.5, 64, 0.5] if path == 'Pos' else [0, 0])
    monkeypatch.setattr(mc, 'cmd', lambda command: f'data: "{dimension}"' if command.endswith('Dimension') else 'data: 1')
    monkeypatch.setattr(mc.time, 'sleep', lambda _: None)
    player = mc.player_info('fixture')
    assert player['dimension'] == dimension
    assert player['looking_at']['block'] == 'minecraft:gold_block'
