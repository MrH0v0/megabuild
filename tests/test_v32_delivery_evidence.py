"""Offline limits and compatibility of native, view and semantic delivery evidence."""

from contextlib import closing
import json
import sqlite3
from types import SimpleNamespace

import numpy as np
import pytest

from megabuild import inspect, mcp_server, scene, verify, views, visibility, world_store
from megabuild.anvil import AnvilWorld, ChunkBuffer
from megabuild.geometry import VoxelPatch


@pytest.mark.parametrize('stall_on_state', [False, True])
def test_native_deadline_is_shared_by_2000_unloaded_samples(monkeypatch, stall_on_state):
    now = 0.
    sleeps, calls = [], []

    def sleep(seconds):
        nonlocal now
        assert seconds > 0
        sleeps.append(seconds)
        now += seconds

    def command(text):
        calls.append((now, text))
        if text.startswith('forceload'):
            return 'Marked chunk'
        if stall_on_state and text.endswith(' stone_stairs'):
            return 'Test passed'
        return 'That position is not loaded'

    monkeypatch.setattr(verify, 'time', SimpleNamespace(monotonic=lambda: now, sleep=sleep))
    state = 'stone_stairs[waterlogged=false]'
    samples = {(cx, 0): {(16 * cx + x, 5, 0): state for x in range(10)} for cx in range(200)}
    rows = verify.verify(SimpleNamespace(command=command), samples, timeout=1, poll_interval=.375)
    assert now == 1 and sleeps == [.375, .375, .25]
    decoded = json.loads(json.dumps(rows))
    assert len(rows) == len(decoded) == rows.unverified_count == 2000
    assert [row['xyz'] for row in decoded] == [list(xyz) for chunk in samples.values() for xyz in chunk]
    assert all(row['unverified'] and not any(row[k] for k in ('matched', 'type_match', 'state_match'))
               for row in decoded)
    queries = [cmd for _, cmd in calls if cmd.startswith('execute')]
    first = 'execute if block 0 5 0 stone_stairs'
    assert queries == ([first] + [first + '[waterlogged=false]'] * 3 if stall_on_state else [first] * 3)
    assert all(t < 1 for t, cmd in calls if not cmd.startswith('forceload remove'))
    adds = [cmd.split()[2:] for _, cmd in calls if cmd.startswith('forceload add')]
    removes = [cmd.split()[2:] for _, cmd in calls if cmd.startswith('forceload remove')]
    assert adds == [[str(16 * cx), '0'] for cx in range(5)]
    assert sorted(adds) == sorted(removes)


def test_native_budget_includes_successful_commands_and_partial_batch_loading(monkeypatch):
    now = 0
    calls = []

    def command(text):
        nonlocal now
        calls.append(text)
        now += 1
        return 'Marked chunk' if text.startswith('forceload') else 'Test passed'

    monkeypatch.setattr(verify, 'time', SimpleNamespace(monotonic=lambda: now))
    samples = {(i, 0): {(16 * i, 0, 0): 'stone'} for i in range(7)}
    rows = verify.verify(SimpleNamespace(command=command), samples, timeout=6)
    assert [r['matched'] for r in rows] == [True] + [False] * 6
    assert rows.unverified_count == 6 and all(r['state_match'] is None for r in rows)
    assert sum(cmd.startswith('execute') for cmd in calls) == 1
    assert sum(cmd.startswith('forceload add') for cmd in calls) == 5

    calls.clear()
    rows = verify.verify(SimpleNamespace(command=command), samples, timeout=2)
    assert rows.unverified_count == 7
    assert sorted(calls) == sorted(f'forceload {op} {x} 0' for op in ('add', 'remove') for x in (0, 16))


@pytest.mark.parametrize('failure', ['add', 'query', 'remove'])
def test_native_single_batch_releases_all_acknowledged_loads_on_error(failure):
    added, removed = [], []

    def command(text):
        if text.startswith('forceload add'):
            if failure == 'add' and added:
                return 'Failed'
            added.append(text.split()[2:])
            return 'Marked chunk'
        if text.startswith('forceload remove'):
            removed.append(text.split()[2:])
            if failure == 'remove' and len(removed) == 1:
                raise RuntimeError('remove failed')
            return ''
        if failure == 'query':
            raise RuntimeError('query failed')
        return 'Test passed'

    with pytest.raises(RuntimeError, match='failed'):
        verify.verify(SimpleNamespace(command=command), {(i, 0): {(16 * i, 1, 0): 'stone'} for i in range(3)})
    assert len(added) == (1 if failure == 'add' else 3)
    assert sorted(removed) == sorted(added)


@pytest.fixture
def facade_probe(worksite):
    bounds = [-2, 1, 0, 2, 5, 0]
    patch = VoxelPatch().paint(bounds, 'stone')
    store = mcp_server._store(worksite)
    revision = store.commit_site(
        worksite / 'site.json', mcp_server._json, name='stone', sections=patch, palette=patch.palette,
        terrain=None, features=[], rollback=None, nodes=[
            dict(id='wall', kind='wall', bbox=bounds),
            dict(id='center', kind='wall', bbox=[0, 3, 0, 0, 3, 0]),
        ],
    )['world_revision']
    with store.reading() as db:
        yield inspect.Probe(store.world.world, db, bounds), revision


def camera(revision, viewport):
    return views.lock_camera(dict(eye=[.5, 3.5, 10.5], target=[.5, 3.5, .5]), viewport, revision)


def test_oversized_map_fails_before_measurement_or_full_raster(facade_probe, monkeypatch):
    probe, revision = facade_probe
    width, height = 257, 256
    lens = camera(revision, (width, height))
    pixel = [width // 2, height // 2]
    assert probe.inspect_pixel(lens, pixel)['first_hit']['instance']['candidates'] == ['center', 'wall']
    assert probe.inspect_view_target(lens, 'wall')['visible_pixels'] > 0

    def forbidden(*args, **kwargs):
        pytest.fail('Oversized map started tracing or allocating the full viewport')

    geometry = visibility.ViewGeometry(probe)
    monkeypatch.setattr(visibility.ViewGeometry, 'measure', forbidden)
    monkeypatch.setattr(visibility.ViewGeometry, 'pixel', forbidden)
    zeros = np.zeros

    def guarded_zeros(shape, *args, **kwargs):
        if shape == (height, width):
            forbidden()
        return zeros(shape, *args, **kwargs)

    monkeypatch.setattr(np, 'zeros', guarded_zeros)
    for call in (lambda: geometry.instance_map(lens),
                 lambda: probe.inspect_pixel(lens, pixel, include_instance_map=True),
                 lambda: probe.inspect_view_target(lens, 'wall', include_instance_map=True)):
        with pytest.raises(ValueError) as exc:
            call()
        message = str(exc.value)
        for hint in (str(width * height), str(visibility.MAX_INSTANCE_MAP_PIXELS), 'viewport', 'include_instance_map'):
            assert hint in message


def test_small_instance_maps_agree_with_pixel_target_and_replay(facade_probe):
    probe, revision = facade_probe
    lens = camera(revision, (25, 17))
    maps = []
    for op, options in [('inspect_pixel', dict(pixel=[12, 8])), ('inspect_view_target', dict(target='wall'))]:
        plain = probe.query(op, dict(camera=lens, **options))
        result = probe.query(op, dict(camera=lens, **options, include_instance_map=True))
        replay = json.loads(json.dumps(result['replay']))
        assert probe.query(replay['op'], replay['options']) == result
        assert {k: v for k, v in result.items() if k not in ('instance_map', 'replay')} == {
            k: v for k, v in plain.items() if k != 'replay'}
        assert 'instance_map' not in plain
        maps.append(json.loads(json.dumps(result['instance_map'])))
    assert maps[0] == maps[1]
    indices, palette = maps[0]['indices'], maps[0]['palette']
    assert maps[0]['viewport'] == [25, 17] and np.shape(indices) == (17, 25)
    assert indices[0][0] == 0 and palette[0] == dict(color=[0, 0, 0], attribution='sky', candidates=[])
    center = palette[indices[8][12]]
    assert center['attribution'] == 'ambiguous' and center['candidates'] == ['center', 'wall']


@pytest.mark.parametrize('field', ['parent_id', 'parent'])
def test_delivery_and_parent_view_read_1000_serialized_children(tmp_path, field):
    def node(name, height, **parents):
        return dict(id=name, kind='wall', layer='parts', bbox=[0, 3, 0, 0, height + 2, 0], **parents)

    records = [node('hall', 16), node('tower', 8)]
    records.extend(node(f'part{i}', i % 16 + 1, **{field: 'hall'}) for i in range(1000))
    records.extend([
        node('priority', 4, parent_id='tower', parent='hall'),
        node('empty', 8, parent_id='', parent='hall'),
        node('blank', 2, parent_id='  ', parent='hall'),
        node('invalid', 4, parent_id=[], parent='hall'),
        node('self', 4, parent_id='self', parent='hall'),
        node('old_self', 4, parent='old_self'),
        node('unknown', 4, parent_id='absent', parent='hall'),
        node('unrelated', 5),
    ])
    expected = {f'part{i}': (i % 16 + 1) / 16 for i in range(1000)}
    expected.update(empty=.5, blank=.125, invalid=.25)
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(world_store._SCHEMA)
        db.execute("INSERT INTO layers VALUES ('parts', 1)")
        db.execute("INSERT INTO metadata VALUES ('revision', 'rev')")
        db.executemany('INSERT INTO scene_nodes VALUES (1, ?, ?)', [(n['id'], json.dumps(n)) for n in records])
        bounds = records[0]['bbox']
        probe = inspect.Probe(tmp_path, db, bounds)
        delivery, _ = verify.delivery_evidence(probe, scene.nodes(db), bounds, {}, [])
        ratios = delivery['decomposed_metrics']['component_ratios']
        assert ratios == {k: dict(parent='hall', height_to_parent=v) for k, v in expected.items()} | {
            'priority': dict(parent='tower', height_to_parent=.5)}
        lens = camera('rev', (1, 1))
        for parent, children in [('hall', expected), ('tower', {'priority': .5})]:
            report = probe.inspect_view_target(lens, parent)['visibility']
            assert report['component_ratios'] == {k + '.height_to_target_height': v for k, v in children.items()}


def test_semantic_section_with_dry_stairs_and_water_in_patch_and_anvil(tmp_path):
    stair = 'minecraft:quartz_stairs[facing=north,half=bottom,shape=straight,waterlogged=false]'
    extras = [
        ('minecraft:water', 'water'), ('minecraft:water[level=0]', 'water'),
        ('minecraft:stone_slab[type=bottom,waterlogged=false]', 'roof'),
        ('minecraft:oak_leaves[persistent=true,waterlogged=false]', 'garden'),
        ('waterworks:dirt_path', 'road'),
    ]
    # One block per pixel. Rows 0..39 in the world contain 25 stairs each.
    bounds = (0, 0, 0, 24, 40, 0)
    patch = VoxelPatch().paint((0, 0, 0, 24, 39, 0), stair)
    for x, (state, _) in enumerate(extras):
        patch.put(x, 40, 0, state)

    world = AnvilWorld(tmp_path / 'world')
    world.world.mkdir()
    chunks = {}
    for cx in range(2):
        chunk = ChunkBuffer(cx, 0)
        for x in range(cx * 16, min(25, (cx + 1) * 16)):
            if x < len(extras):
                chunk.set_block(x, 40, 0, extras[x][0])
            for y in range(40):
                chunk.set_block(x, y, 0, stair)
        chunks[cx, 0] = chunk.payload()
    with world.edit() as editor:
        editor.write_region(0, 0, chunks)

    for source in (patch, world.world):
        image = views.diagnostic(source, None, [], bounds, 'section_z', 'semantic', (25, 41), 0, 1, None, [])
        pixels = np.asarray(image)
        assert pixels.shape == (41, 25, 3)
        assert (pixels[1:] == views.USES['stair']).all()
        assert [image.getpixel((x, 0)) for x in range(len(extras))] == [views.USES[k] for _, k in extras]
