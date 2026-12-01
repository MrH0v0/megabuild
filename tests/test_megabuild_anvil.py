"""Phase 1 gates for signed section bounds, atomic regions and sparse layers."""
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.anvil import (AIR, MAX_Y, MIN_Y, UNSET, AnvilWorld, ChunkBuffer, Palette, SparseSection,
                             nbt, worldfiles)
from megabuild.world_store import LayerStore


@pytest.fixture
def world(tmp_path):
    path = tmp_path / 'world'
    path.mkdir()
    return AnvilWorld(path)


def patch_at(x, y, z, palette, state):
    ids = np.full((16, 16, 16), UNSET, dtype=np.uint16)
    ids[x & 15, y & 15, z & 15] = palette.id(state)
    return SparseSection(x >> 4, y >> 4, z >> 4, ids)


def get(world, x, y, z):
    payload = world.payload(x >> 4, z >> 4)
    if payload is None:
        return AIR
    chunk = ChunkBuffer.from_nbt(nbt.decode_chunk(payload))
    return chunk.palette[chunk.get(x, y, z)]


def test_both_height_limits_and_section_encoding(world):
    chunk = ChunkBuffer(-1, -1)
    chunk.set_block(-16, MIN_Y, -16, 'stone')
    chunk.set_block(-1, MAX_Y, -1, 'smooth_quartz_stairs[half=top,facing=east]')
    assert sorted(chunk.sections) == [-4, 126]
    with world.edit() as edit:
        edit.write_region(-1, -1, {(-1, -1): chunk.payload()})
    document = nbt.decode_chunk(world.payload(-1, -1))
    assert document['DataVersion'] == 5023
    assert document['yPos'] == -4
    assert document['Status'] == 'minecraft:full'
    assert document['isLightOn'] == 0
    assert len(document['PostProcessing']) == 131
    assert [s['Y'] for s in document['sections']] == list(range(-4, 127))
    assert all(isinstance(s['Y'], nbt.Byte) for s in document['sections'])
    assert document['sections'][1]['block_states'] == {'palette': [AIR]}
    assert document['sections'][-1]['block_states']['palette'] == [
        {'': AIR}, {'id': 'minecraft:smooth_quartz_stairs', 'properties': {'facing': 'east', 'half': 'top'}}]
    assert get(world, -16, MIN_Y, -16) == 'minecraft:stone'
    assert get(world, -1, MAX_Y, -1) == 'minecraft:smooth_quartz_stairs[facing=east,half=top]'
    assert world.region_path(-1, -1).relative_to(world.world).as_posix() == (
        'dimensions/minecraft/overworld/region/r.-1.-1.mca')


@pytest.mark.parametrize('y', [MIN_Y - 1, MAX_Y + 1, 2048, 16.5])
def test_out_of_range_block_y_rejected(y):
    with pytest.raises(ValueError, match='Block Y'):
        ChunkBuffer(0, 0).set_block(0, y, 0, 'stone')


@pytest.mark.parametrize('sy', [-5, 127, 128])
def test_out_of_range_section_y_rejected(sy):
    with pytest.raises(ValueError, match='Section Y'):
        SparseSection(0, sy, 0, np.zeros((16, 16, 16), np.uint16))


def test_bit_packing_non_divisor_and_signed_words():
    palette = Palette()
    chunk = ChunkBuffer(0, 0, palette)
    for i in range(32):
        chunk.set_block(i & 15, i >> 4, 2, f'test:material_{i}')
    chunk.set_block(15, 15, 15, 'test:material_31')
    encoded = nbt.decode_chunk(chunk.payload())
    assert len(encoded['sections'][4]['block_states']['data']) == 410  # 6 bits, 10 entries per long
    rec = ChunkBuffer.from_nbt(encoded, palette)
    np.testing.assert_array_equal(rec.sections[0], chunk.sections[0])


def test_incremental_update_passes_unknown_compression_through(world, monkeypatch):
    unknown = b'\x84uninterpreted data'
    with world.edit() as edit:
        edit.write_region(0, 0, {(0, 0): ChunkBuffer(0, 0).payload(), (3, 4): unknown}, timestamp=17)
        file = world.region_path(0, 0)
        before = file.read_bytes()
        calls = []
        read = nbt.chunk_payload

        def tracked(path, cx, cz):
            calls.append((cx, cz))
            return read(path, cx, cz)

        monkeypatch.setattr(nbt, 'chunk_payload', tracked)
        chunk = ChunkBuffer(0, 0)
        chunk.set_block(0, 1, 0, 'stone')
        edit.write_region(0, 0, {(0, 0): chunk.payload()}, timestamp=23)
        assert calls == [(3, 4)]
        assert world.payload(3, 4) == unknown
        stamp = 4096 + (3 + 4 * 32) * 4
        assert file.read_bytes()[stamp:stamp + 4] == before[stamp:stamp + 4] == b'\0\0\0\x11'


def test_oversized_chunk_leaves_region_and_staging_unchanged(world):
    with world.edit() as edit:
        edit.write_region(0, 0, {(0, 0): ChunkBuffer(0, 0).payload()})
        before = world.region_path(0, 0).read_bytes()
        with pytest.raises(ValueError, match='maximum is 255'):
            edit.write_region(0, 0, {(0, 0): b'x' * (4096 * 255)})
    assert before == world.region_path(0, 0).read_bytes()
    assert list(world.region_dir.iterdir()) == [world.region_path(0, 0)]
    with pytest.raises(RuntimeError, match='requires active'):
        edit.write_region(0, 0, {})


def test_reject_instance_lock_and_live_world(world):
    with worldfiles.instance_lock(world.instance_dir):
        with pytest.raises(worldfiles.WorldBusyError):
            with world.edit():
                pytest.fail('instance lock was ignored')
    lock = world.world / 'session.lock'
    lock.write_bytes(b'abc')
    script = """
import sys
from megabuild.anvil import worldfiles
with open(sys.argv[1], 'r+b') as file, worldfiles.file_lock(file, shared=False):
    print('locked', flush=True)
    sys.stdin.readline()
"""
    with subprocess.Popen([sys.executable, '-c', script, str(lock)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as child:
        try:
            assert child.stdout.readline().strip() == 'locked'
            with pytest.raises(OSError):
                with world.edit():
                    pytest.fail('session lock was ignored')
        finally:
            child.stdin.write('\n')
            child.stdin.flush()
    assert not world.region_dir.exists()


def test_rollback_to_empty_version_restores_its_revision(world):
    store = LayerStore(world)
    palette = Palette()
    empty = store.replace_layer('land', [], palette)
    original = store.commit()
    store.replace_layer('land', [patch_at(8, 5, 8, palette, 'stone')], palette)
    store.commit()
    store.rollback_layer('land', empty)
    rolled = store.commit()
    assert rolled['world_revision'] == original['world_revision']
    assert get(world, 8, 5, 8) == AIR


def test_layers_roll_back_across_region_edge(world):
    palette = Palette()
    store = LayerStore(world)
    base = ChunkBuffer(31, 0)
    base.set_block(511, 0, 0, 'stone')
    original = base.payload(level=9)
    with world.edit() as edit:
        edit.write_region(0, 0, {(31, 0): original})
    store.replace_layer('00_terrain', [patch_at(511, 0, 0, palette, 'andesite')], palette)
    cleared = store.replace_layer('20_gate', [patch_at(511, 0, 0, palette, 'air')], palette)
    first = store.commit()
    assert first['regions'] == 1 and get(world, 511, 0, 0) == AIR
    changed = store.replace_layer('20_gate', [patch_at(512, 0, 0, palette, 'oak_leaves')], palette)
    assert changed != cleared
    second = store.commit()
    assert second['regions'] == 2 and first['world_revision'] != second['world_revision']
    assert get(world, 511, 0, 0) == 'minecraft:andesite'
    assert get(world, 512, 0, 0) == 'minecraft:oak_leaves[persistent=true]'
    store.rollback_layer('20_gate', cleared)
    assert store.commit()['world_revision'] == first['world_revision']
    assert world.payload(32, 0) is None
    assert get(world, 511, 0, 0) == AIR
    assert store.commit()['regions'] == 0


@pytest.mark.parametrize(('thin', 'expected'), [
    ('oak_fence', 'east=true'),
    ('stone_brick_wall', 'east=low'),
    ('glass_pane', 'east=true'),
    ('iron_bars', 'east=true'),
])
def test_neighbour_layer_add_and_remove_across_region_edge(world, thin, expected):
    palette = Palette()
    store = LayerStore(world)
    store.replace_layer('00_terrain', [patch_at(511, 1, 3, palette, thin)], palette)
    store.commit()
    before = get(world, 511, 1, 3)
    assert expected not in before
    store.replace_layer('10_foundations', [patch_at(512, 1, 3, palette, 'stone')], palette)
    store.commit()
    assert expected in get(world, 511, 1, 3)
    store.replace_layer('10_foundations', [], palette)
    store.commit()
    assert get(world, 511, 1, 3) == before


def test_retry_after_interrupted_second_region_uses_original_base(world, monkeypatch):
    palette = Palette()
    first = patch_at(1, 0, 3, palette, 'stone')
    second = patch_at(514, 0, 3, palette, 'andesite')
    store = LayerStore(world)
    store.replace_layer('00', [first, second], palette)
    with world.edit() as edit:
        editor_type = type(edit)
    write = editor_type.write_region

    def interrupt(editor, rx, rz, changes):
        if rx == 1:
            raise OSError('simulated interrupted publish')
        return write(editor, rx, rz, changes)

    with monkeypatch.context() as m:
        m.setattr(editor_type, 'write_region', interrupt)
        with pytest.raises(OSError, match='simulated'):
            store.commit()
    assert get(world, 1, 0, 3) == 'minecraft:stone'
    assert get(world, 514, 0, 3) == AIR
    assert store.commit()['regions'] == 1
    assert get(world, 514, 0, 3) == 'minecraft:andesite'
    store.replace_layer('00', [], palette)
    store.commit()
    assert world.payload(0, 0) is None and world.payload(32, 0) is None


@pytest.mark.parametrize('block', ['lantern', 'soul_lantern', 'copper_lantern', 'waxed_oxidized_copper_lantern'])
def test_lantern_properties(block):
    from megabuild.anvil import canonical_state

    assert 'hanging=true' in canonical_state(f'{block}[hanging=true]')
    with pytest.raises(ValueError, match='Invalid block property'):
        canonical_state(f'{block}[facing=north]')


def test_jack_o_lantern_properties():
    from megabuild.anvil import canonical_state

    assert canonical_state('jack_o_lantern[facing=north]') == 'minecraft:jack_o_lantern[facing=north]'
    for properties in ('facing=up', 'hanging=true'):
        with pytest.raises(ValueError, match='Invalid block property'):
            canonical_state(f'jack_o_lantern[{properties}]')
