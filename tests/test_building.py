"""Building helpers: connections, leaves, ASCII layers (no Minecraft needed)."""
import os, sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'mcp_minecraft'))
import mc  # noqa: E402


def props(state):
    return mc.split_state(state)[1]


def test_fence_connects_to_fences_and_solid_blocks():
    s = mc.connected_state('oak_fence', {'north': 'minecraft:oak_fence', 'south': 'stone', 'east': 'air',
                                         'west': 'minecraft:poppy'}, 'air')
    p = props(s)
    assert (p['north'], p['south'], p['east'], p['west']) == ('true', 'true', 'false', 'false')


def test_fence_connects_to_gate_and_keeps_waterlogged():
    s = mc.connected_state('spruce_fence[waterlogged=true]', {'east': 'oak_fence_gate[facing=north]'}, None)
    assert props(s)['east'] == 'true' and props(s)['waterlogged'] == 'true'


def test_wall_straight_has_no_post_but_corner_does():
    straight = props(mc.connected_state('cobblestone_wall', {'east': 'cobblestone_wall', 'west': 'stone'}, 'air'))
    assert straight['east'] == 'low' and straight['up'] == 'false'
    corner = props(mc.connected_state('cobblestone_wall', {'east': 'cobblestone_wall', 'north': 'stone'}, 'air'))
    assert corner['up'] == 'true'
    lamp = props(mc.connected_state('cobblestone_wall', {'east': 'stone', 'west': 'stone'}, 'lantern'))
    assert lamp['up'] == 'true'
    tall = props(mc.connected_state('cobblestone_wall', {'east': 'stone'}, 'stone_bricks'))
    assert tall['east'] == 'tall'


def test_panes_connect_to_walls_and_bars():
    p = props(mc.connected_state('glass_pane', {'north': 'iron_bars', 'south': 'stone_brick_wall'}, None))
    assert p['north'] == 'true' and p['south'] == 'true'


def test_family_ignores_wall_torch():
    assert mc.family('wall_torch[facing=north]') is None
    assert mc.family('minecraft:mossy_stone_brick_wall') == 'wall'
    assert mc.family('iron_bars') == 'pane'


def test_leaves_become_persistent():
    assert mc.normalize_block('oak_leaves') == 'oak_leaves[persistent=true]'
    assert mc.normalize_block('cherry_leaves[waterlogged=false]') == 'cherry_leaves[waterlogged=false,persistent=true]'
    assert mc.normalize_block('oak_leaves[persistent=false]') == 'oak_leaves[persistent=false]'
    assert mc.normalize_block('stone') == 'stone'


def test_layers_to_array():
    ids, pal = mc.layers_to_array({'#': 'stone_bricks', 'G': 'glass'}, [['###', '#.#'], ['#G#']])
    assert ids.shape == (3, 2, 2)          # x, y, z
    assert pal[ids[0, 0, 0]] == 'stone_bricks' and ids[1, 0, 1] == 0
    assert pal[ids[1, 1, 0]] == 'glass'
    with pytest.raises(ValueError):
        mc.layers_to_array({'#': 'stone'}, [['#X']])


def test_place_array_compresses_rows(monkeypatch):
    sent = []

    class FakeArea:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(mc, 'loaded_area', FakeArea)
    def execute(commands):
        for command in commands:
            sent.append(command)
            yield command, 'Successfully filled 1 block(s)'

    monkeypatch.setattr(mc, '_command_results', execute)
    monkeypatch.setattr(mc, 'fix_connections', lambda pos: len(pos))
    ids = np.zeros((5, 1, 2), np.int32)
    ids[:, 0, 0] = 1                        # a row of 5 stone -> one /fill
    ids[2, 0, 1] = 2                        # one fence -> setblock + connection fix
    r = mc.place_array(10, 64, 20, ids, ['air', 'stone', 'oak_fence'])
    assert sent == ['fill 10 64 20 14 64 20 minecraft:stone', 'setblock 12 64 21 minecraft:oak_fence']
    assert r['connections_fixed'] == 1 and r['error_count'] == 0


def test_build_layers_can_carve_without_touching_blank_cells(monkeypatch):
    from contextlib import nullcontext
    import mcp_server

    sent = []
    monkeypatch.setattr(mc, 'loaded_area', lambda *args: nullcontext())

    def execute(commands):
        for command in commands:
            sent.append(command)
            yield command, 'Changed the block at 0, 64, 0'

    monkeypatch.setattr(mc, '_command_results', execute)
    mcp_server.t_layers(0, 64, 0, {'a': 'air'}, [['a. ']])
    assert sent == ['setblock 0 64 0 minecraft:air']


@pytest.mark.parametrize(('tool', 'arguments'), [
    ('place_blocks', {'blocks': [[0, 2032, 0, 'stone']]}),
    ('build_layers', {'x': 0, 'y': 2032, 'z': 0, 'legend': {'s': 'stone'}, 'layers': [['s']]}),
])
def test_build_tool_rejections_set_mcp_is_error(monkeypatch, tool, arguments):
    from contextlib import nullcontext
    import mcp_server

    monkeypatch.setattr(mc, 'loaded_area', lambda *args: nullcontext())
    monkeypatch.setattr(mc, 'fix_connections', lambda positions: 0)
    monkeypatch.setattr(mc, '_command_results',
                        lambda commands: ((c, 'That position is out of this world!') for c in commands))
    result = mcp_server.handle({'id': 1, 'method': 'tools/call',
                                'params': {'name': tool, 'arguments': arguments}})
    assert result['isError']
    assert 'That position is out of this world!' in result['content'][0]['text']


def test_invalid_array_is_rejected_before_acquiring_chunks(monkeypatch):
    def unloaded(*args):
        pytest.fail('Invalid input acquired chunk tickets')

    monkeypatch.setattr(mc, 'loaded_area', unloaded)
    for invalid in (-1, 2, 0.5):
        with pytest.raises(ValueError, match='palette indexes|outside the palette'):
            mc.place_array(0, 0, 0, np.array([[[invalid]]]), ['air', 'stone'])
    report = mc.place_array(0, 0, 0, np.zeros((4, 4, 4), np.uint8), ['air'])
    assert report['commands'] == report['error_count'] == 0


def test_long_row_splits_at_vanilla_fill_limit(monkeypatch):
    from contextlib import nullcontext

    sent = []

    def execute(commands):
        for command in commands:
            sent.append(command)
            yield command, 'Changed the block'

    monkeypatch.setattr(mc, 'loaded_area', lambda *args: nullcontext())
    monkeypatch.setattr(mc, '_command_results', execute)
    report = mc.place_array(0, 64, 0, np.zeros((32_769, 1, 1), np.uint8), ['stone'])
    assert sent == ['fill 0 64 0 32767 64 0 minecraft:stone', 'setblock 32768 64 0 minecraft:stone']
    assert report['commands'] == 2 and report['error_count'] == 0


def test_place_blocks_rejects_non_integer_coordinates_before_any_write(monkeypatch):
    import mcp_server

    def unexpected_write(*args):
        pytest.fail('Invalid or empty block list reached Minecraft')

    monkeypatch.setattr(mc, 'loaded_area', unexpected_write)
    with pytest.raises(mcp_server.ToolError, match=r'blocks\[1\].*integer coordinates'):
        mcp_server.t_place([[0, 64, 0, 'stone'], [1.8, 64, 0, 'quartz_block']])
    assert mcp_server.t_place([])[0]['text'] == '0/0 placed'
