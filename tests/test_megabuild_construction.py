"""Regressions for terrace carving, ornament, and declarative voxel prefabs."""
from pathlib import Path
import math
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild import grammar as g, mcp_server
from megabuild.anvil import AIR, AnvilWorld, Palette
from megabuild.audit import _Source, audit
from megabuild.geometry import VoxelPatch
from megabuild.prefab import Assembler, Prefab, patch_from_voxels, voxel_recipe
from megabuild.terrain import ContourBench, TerrainField
from megabuild.world_store import LayerStore


def test_ring_bench_flattens_and_has_grounded_arched_retention(tmp_path):
    bench = ContourBench(0, 0, 30, 30, 26, 22, depth=7, stories=1)
    land = TerrainField((-40, 0, -32, 40, 36, 32), relief=16, benches=[bench])
    palette = Palette()
    store = LayerStore(AnvilWorld(tmp_path))
    store.replace_layer('terrain', land.sections(palette), palette)
    store.commit()
    world = _Source(tmp_path)
    for x, z in ((0, 0), (26, 0), (-15, 10), (0, 24)):
        assert land.ground_at(x, z) == 30
        assert world.state(x, 30, z) != AIR
        assert world.state(x, 31, z) == AIR
    face_states = {world.state(x, 20, z) for x in range(-29, 30) for z in range(-25, 26)
                   if 0 <= bench.inset(x, z) < 1.4}
    assert AIR in face_states and 'minecraft:sandstone' in face_states
    for bearing in range(0, 360, 10):
        angle = math.radians(bearing)
        x, z = round(25.38 * math.cos(angle)), round(22 * math.sin(angle))
        assert world.state(x, 20, z) == AIR
    assert audit(tmp_path, land.bounds, terrain=land, facade_span=None)['passed']


def test_full_width_stair_cut_removes_lateral_ridge_and_preserves_cheeks():
    terrain = TerrainField((-24, 0, -24, 24, 48, 24), relief=10,
                           benches=[ContourBench(0, 0, 45, 21, 20, 29, stories=2)])
    a = Assembler(terrain)
    a.cut_stairway((0, 26, 12), (0, 34, -12), 9)
    p = a.patch
    assert p.state(6, 39, 0) == AIR
    assert p.state(7, 42, 0) == 'minecraft:quartz_bricks'
    assert p.state(4, 31, 0).startswith('minecraft:diorite_wall')
    assert audit(p, p.bounds(), terrain=terrain, facade_span=None)['passed']
    p.put(6, 41, 0, 'tuff')
    assert audit(p, p.bounds(), terrain=terrain, facade_span=None)['stats']['blocked_stairway'] == 1


def test_placement_cut_follows_even_mirrored_width():
    terrain = TerrainField((-28, 0, -28, 28, 39, 28), relief=10,
                           benches=[ContourBench(0, 0, 35, 23, 23, 22, stories=2)])
    a = Assembler(terrain)
    p = g.grounded_stairway((0, 0, 0), (8, 2, 0), 8)
    a.place(Prefab(p), (0, 20, 0), turns=1, mirror='z', cut={'headroom': 6, 'shoulder': 2})
    entry = a.patch.features[0]
    (x, y, z), _ = entry['treads'][0]
    assert a.patch.state(x, y+6, z) == AIR
    assert audit(a.patch, a.patch.bounds(), terrain=terrain, facade_span=None)['passed']


@pytest.mark.parametrize('prefab', [
    lambda: g.columned_portico(3, 12, 14, 7),
    lambda: g.bracket_balcony(17, 6),
    lambda: g.gothic_parapet(37),
    lambda: g.ceremonial_arch(27, 19, 17, 17, rings=3, ring_width=2),
    lambda: g.royal_dome(14, 24),
    lambda: g.court_complex(39, 39, 28, layout='l'),
    lambda: g.court_complex(42, 39, 30),
])
def test_new_masonry_primitives_have_connected_geometry(prefab):
    p = prefab()
    result = audit(p, p.bounds(solid=True), facade_span=None)
    assert result['passed'], result['errors']


def test_blue_gold_and_copper_count_as_built_surface():
    p = g.royal_dome(10, 21)
    assert set('minecraft:' + state for state in g.BLUE_GOLD) <= set(p.palette.states)
    materials = VoxelPatch()
    for x, state in enumerate((*g.BLUE_GOLD, 'copper_block', 'bone_block')):
        materials.put(x, 0, 0, state)
    result = audit(materials, materials.bounds(), facade_span=4)
    assert result['coverage']['top']['counts']['building'] == 7


def test_ceremonial_arch_keeps_existing_processional_deck():
    p = g.ceremonial_arch(27, 19, 17, 17, rings=3, ring_width=2)
    a = Assembler()
    a.patch.paint((-5, 0, -15, 5, 0, 15), 'polished_andesite')
    a.place(Prefab(p), (0, 0, 0), grounded=False, strategy='carve_air')
    assert all(a.patch.state(0, 0, z) == 'minecraft:polished_andesite' for z in range(-11, 12))
    assert audit(a.patch, a.patch.bounds(), facade_span=None)['passed']


def test_custom_voxel_asset_round_trip_and_review_gate(tmp_path, monkeypatch):
    root = tmp_path / 'world-id'
    (root / 'server' / 'world').mkdir(parents=True)
    mcp_server._json(root / 'site.json', {'bounds': [-20, -5, -20, 40, 40, 40],
                                           'features': {}, 'terrain': None, 'revisions': {}})
    monkeypatch.setattr(mcp_server, 'AUDIT', tmp_path)
    p = VoxelPatch()
    p.paint((-2, 0, 0, 2, 2, 4), 'sandstone')
    p.put(0, 1, 4, AIR)
    p.support(0, 0, 0)
    recipe = voxel_recipe(p)
    restored = patch_from_voxels(recipe['voxels'])
    assert restored.state(0, 1, 4) == AIR and restored.state(9, 1, 4) is None
    assert restored.supports == {(0, 0): 0}
    api = mcp_server.MegaBuild()
    assert not api.save_prefab(root.name, 'own-shape', recipe)['verified']
    with pytest.raises(ValueError, match='saved turntable'):
        api.inspect_prefab(root.name, 'own-shape', accept=True)
    monkeypatch.setattr(mcp_server, 'Renderer', lambda *args, **kwargs: None)
    from PIL import Image
    monkeypatch.setattr(mcp_server, 'asset_turntable', lambda *args, **kwargs: Image.new('RGB', (4, 4)))
    api.inspect_prefab(root.name, 'own-shape', size=160)
    assert api.inspect_prefab(root.name, 'own-shape', accept=True)[0]['verified']


def test_custom_voxel_asset_rejects_invalid_section_run():
    with pytest.raises(ValueError, match='4096'):
        patch_from_voxels({'palette': ['air'], 'sections': [{'section': [0, 0, 0], 'runs': [[4095, 0]]}]})
