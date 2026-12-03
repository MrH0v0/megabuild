"""Cross-layer scene node ownership when a historical version is restored."""
from hashlib import sha256
from time import perf_counter

import pytest

from megabuild import mcp_server, scene
from megabuild.anvil import ChunkBuffer, Palette, nbt
from megabuild.geometry import VoxelPatch


def stage(site, store, layer, material, ids):
    patch = VoxelPatch(Palette())
    patch.put(1, 2, 3, material)
    return store.commit_site(
        site / 'site.json', mcp_server._json, name=layer, sections=patch, palette=patch.palette,
        rollback=None, terrain=None, features=[], nodes=[
            dict(id=key, kind='wall', bbox=[1, 2, 3, 1, 2, 3]) for key in ids
        ],
    )


def snapshot(store, site):
    with store.reading() as db:  # Also rejects either pending marker or any dirty chunk.
        pointers = list(db.execute('SELECT name,version FROM layers ORDER BY name'))
        publications = list(db.execute('SELECT id,revision FROM publications ORDER BY id'))
        nodes = scene.nodes(db)
    regions = {p.name: sha256(p.read_bytes()).digest() for p in store.world.region_dir.glob('*.mca')}
    assert regions
    return pointers, publications, nodes, store.check_published(), (site / 'site.json').read_bytes(), regions


def material(store):
    chunk = ChunkBuffer.from_nbt(nbt.decode_chunk(store.world.payload(0, 0)))
    return chunk.palette[chunk.get(1, 2, 3)]


@pytest.mark.parametrize('entry', ['rollback_layer', 'commit_site', 'layer_commit'])
def test_reject_conflicting_rollback_then_restore(worksite, entry):
    api = mcp_server.MegaBuild()
    store = mcp_server._store(worksite)
    original = stage(worksite, store, 'alpha', 'gold_block', ['pier'])
    version = original['layer_version']
    with store.reading() as db:
        original_nodes = scene.nodes(db)
    if entry == 'commit_site':
        stage(worksite, store, 'alpha', 'sandstone', [])  # Keep a different active pointer.
    else:
        api.layer_commit(worksite.name, layer='alpha', drop=True)
    stage(worksite, store, 'beta', 'bricks', ['pier'])

    def rollback():
        if entry == 'rollback_layer':
            return store.rollback_layer('alpha', version)
        if entry == 'commit_site':
            return store.commit_site(worksite / 'site.json', mcp_server._json, name='alpha',
                                     sections=None, palette=None, rollback=version, terrain=None, features=None)
        return api.layer_commit(worksite.name, layer='alpha', rollback=version)

    before = snapshot(store, worksite)
    assert material(store) == 'minecraft:bricks'
    with pytest.raises(ValueError) as exc:
        rollback()
    assert 'pier' in str(exc.value) and 'beta' in str(exc.value)
    assert snapshot(store, worksite) == before

    api.layer_commit(worksite.name, layer='beta', drop=True)
    rollback()
    if entry == 'rollback_layer':
        api.layer_commit(worksite.name)  # The low-level entry stages geometry for publication.
    assert store.check_published() == original['world_revision']
    with store.reading() as db:
        assert list(db.execute('SELECT name,version FROM layers')) == [('alpha', version)]
        assert scene.nodes(db) == original_nodes
    assert material(store) == 'minecraft:gold_block'


def test_large_conflict_report_is_bounded(worksite):
    store = mcp_server._store(worksite)
    keys = [f'part-{i:05}' for i in range(10001)]
    version = stage(worksite, store, 'alpha', 'gold_block', keys)['layer_version']
    store.drop_layer('alpha')
    stage(worksite, store, 'beta', 'bricks', keys)
    start = perf_counter()
    with pytest.raises(ValueError) as exc:
        store.rollback_layer('alpha', version)
    assert perf_counter() - start < 5
    message = str(exc.value)
    assert '10001' in message and 'beta' in message
    assert 0 < message.count('part-') <= 10
    assert len(message) < 1024
