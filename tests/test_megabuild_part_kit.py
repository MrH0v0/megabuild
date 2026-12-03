"""Part construction on real, revisioned miniature Anvil worksites."""

import json

import numpy as np
import pytest

from megabuild import mcp_server, scene
from megabuild.anvil import AIR, MAX_Y, MIN_Y, UNSET, GeometryReader, Palette
from megabuild.geometry import VoxelPatch
from megabuild.inspect import layer_sections
from megabuild.part_kit import assemble_part, extract_part, fit_from_dict, trial_fit_part
from megabuild.prefab import voxel_recipe


def stage(store, name, patch, nodes=(), **description):
    return store.commit_site(store.database.parent / 'site.json', mcp_server._json, name=name, sections=patch,
                             palette=patch.palette, nodes=nodes, rollback=None,
                             terrain=description.get('terrain'), features=description.get('features', []))


def files(store):
    root = store.database.parent
    return {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}


def sparse_layer(store, name):
    with store.reading() as db:
        states = [s for s, in db.execute('SELECT state FROM palette ORDER BY id')]
        chunks = db.execute('SELECT DISTINCT cx,cz FROM patches JOIN layers USING(version) WHERE name=?', (name,))
        cells = {}
        for cx, cz in chunks:
            for layer, _, sy, ids in layer_sections(db, cx, cz):
                if layer == name:
                    for x, y, z in np.argwhere(ids != UNSET):
                        cells[cx * 16 + x, sy * 16 + y, cz * 16 + z] = states[ids[x, y, z]]
        return cells


@pytest.mark.parametrize('strategy,expected', [
    ('overwrite', ['stone', 'tuff', 'calcite', 'bricks', 'bricks']),
    ('keep_solid', ['bricks', 'tuff', 'calcite', 'bricks', 'bricks']),
    ('carve_air', ['stone', 'tuff', 'calcite', 'air', 'bricks']),
])
@pytest.mark.parametrize('height', [MIN_Y, MAX_Y])
def test_translated_write_and_merge_across_palettes(strategy, expected, height):
    source = VoxelPatch(Palette(['tuff', 'stone', 'calcite']))
    ids = np.array([2, 1, 3, 0, UNSET], dtype=np.uint16).reshape(5, 1, 1)
    source.write((0, 7, 0), ids, 'carve_air')
    for op in ('write', 'merge'):
        target = VoxelPatch(Palette(['stone', 'tuff']))
        target.put(14, height, -1, 'bricks')
        target.paint((17, height, -1, 18, height, -1), 'bricks')
        if op == 'write':
            target.write((14, height, -1), ids, strategy, source_palette=source.palette)
        else:
            target.merge(source, offset=(14, height - 7, -1), strategy=strategy)
        assert [target.state(x, height, -1) for x in range(14, 19)] == [
            'minecraft:' + name for name in expected]


def test_invalid_source_index_cannot_be_interpreted_in_larger_destination_palette():
    source = VoxelPatch(Palette(['stone']))
    source.put(0, 0, 0, 'stone')
    source._section((1, 0, 0))[0, 0, 0] = 2
    target = VoxelPatch(Palette(['stone', 'tuff']))
    with pytest.raises(ValueError, match='outside its palette'):
        target.write((15, 0, 0), np.array([1, 2], np.uint16).reshape(2, 1, 1),
                     source_palette=source.palette)
    with pytest.raises(ValueError, match='outside its palette'):
        target.merge(source)
    assert target.bounds() is None


@pytest.fixture
def slope(worksite):
    store = mcp_server._store(worksite)
    ground = VoxelPatch()

    def height(x):
        return int(x >= -3) + int(x >= 0)

    for x in range(-8, 17):
        ground.paint((x, 0, -8, x, height(x), 12), 'stone')
    lane = dict(id='lane', kind='road', bbox=[-7, 0, 1, -4, 0, 1], airspace={'sky_policy': 'open_sky'})
    stage(store, '00_ground', ground, [lane])

    fixed = VoxelPatch()
    fixed.put(-2, 2, 0, 'gold_block')
    stage(store, '10_fixed', fixed, [dict(id='post', kind='post', protection='locked',
                                         bbox=[-2, 2, 0, -2, 3, 0])])

    parts = VoxelPatch()
    for x, z in [(-5, -3), (-4, -3), (-3, -2), (-2, -2), (-1, -1), (0, -1), (1, 0)]:
        y = height(x) + 1
        parts.paint((x, y, z, x, y + 2, z), 'stone_bricks')
    parts.put(-4, 3, -3, 'stone_stairs[facing=east]')
    parts.paint((2, 3, 0, 2, 5, 0), 'bricks')
    parts.put(16, 3, 10, 'quartz_block')
    parts.put(16, 7, 10, 'air')
    nodes = [dict(id='arc', kind='wall', bbox=[-5, 1, -3, 1, 8, 1], purpose='approach',
                  expected_endpoints=[[-3, 1, 1]], ports={'entry': dict(xyz=[-3, 1, 1], facing='west')}),
             dict(id='east', kind='wall', bbox=[1, 3, 0, 2, 5, 0], shared_columns=[[1, 0]],
                  ports={'end': dict(xyz=[2, 5, 0])}),
             dict(id='far', kind='tower', bbox=[16, 3, 10, 16, 7, 10])]
    stage(store, '20_parts', parts, nodes, features=[{'kind': 'facade'}], terrain={'seed': 19})
    return store


def test_extract_and_unedited_round_trip(slope):
    before = files(slope)
    kit = extract_part(slope, 'arc')
    assert kit.base_revision == slope.check_published()
    assert kit.core_bbox == (-5, 1, -3, 1, 8, 1)
    assert kit.halo_bbox == (-10, -4, -8, 6, 13, 6)
    assert kit.origin_xyz == (-5, 1, -3)
    with pytest.raises(ValueError):
        kit.to_world((0.5, 1, 0))
    assert kit.read_only_columns == {(1, 0): 'east'}
    assert kit.ports['east']['end']['xyz'] == [2, 5, 0]
    assert [n['id'] for n in kit.protected_nodes] == ['post']
    assert [r['airspace']['sky_policy'] for r in kit.roads] == ['open_sky']
    assert extract_part(slope, 'arc', halo=4).halo_bbox == (-9, -3, -7, 5, 12, 5)
    assert extract_part(slope, 'arc', halo=6).halo_bbox == (-11, -5, -9, 7, 14, 7)
    local = kit.export_patch()
    reader = GeometryReader(str(slope.world.world))
    box = kit.halo_bbox
    for offset in np.ndindex(*(box[i + 3] - box[i] + 1 for i in range(3))):
        xyz = tuple(box[i] + offset[i] for i in range(3))
        assert kit.to_world(kit.to_local(xyz)) == xyz
        assert local.state(*kit.to_local(xyz)) == (reader.block(*xyz) or AIR)
    local.put(1, 2, 0, 'red_wool')
    assert kit.export_patch().state(1, 2, 0).startswith('minecraft:stone_stairs[facing=east')
    for operation in (trial_fit_part, assemble_part):
        result = operation(slope, kit, kit.export_patch())
        assert result['passed'] and result['delta_count'] == 0
        assert result['endpoint_access']['coverage']['reachable'] == 1
        assert files(slope) == before


def test_core_delta_preserves_sparse_layer_siblings_and_scene(slope):
    kit = extract_part(slope, 'arc')
    original = sparse_layer(slope, '20_parts')
    assert (0, 1, 0) not in original and original[16, 7, 10] == AIR
    edits = VoxelPatch()  # Sparse input with an independent palette and implicit UNSET.
    change = {(-4, 2, -3): 'minecraft:calcite', (-3, 4, -2): AIR, (-3, 2, 0): 'minecraft:tuff'}
    for xyz, state in change.items():
        edits.put(*kit.to_local(xyz), state)
    before = files(slope)
    trial = trial_fit_part(slope, kit, edits)
    assert trial['passed'] and trial['delta'] == change and files(slope) == before
    result = assemble_part(slope, kit, edits)
    assert result['passed'] and result['delta_count'] == 3
    assert kit.base_revision != result['world_revision'] == slope.check_published()
    assert sparse_layer(slope, '20_parts') == original | change
    reader = GeometryReader(str(slope.world.world))
    assert {p: reader.block(*p) for p in change} == change
    assert reader.block(0, 1, 0) == 'minecraft:stone'
    with slope.reading() as db:
        assert {n['id'] for n in scene.nodes(db, layer='20_parts')} == {'arc', 'east', 'far'}
    site = json.loads((slope.database.parent / 'site.json').read_text(encoding='utf-8'))
    assert site['terrain_layers']['20_parts'] == {'seed': 19}
    assert site['features']['20_parts'] == [{'kind': 'facade'}]


def test_swapped_palette_ids_and_new_state_in_trial_and_published_world(slope):
    kit = extract_part(slope, 'arc')
    baseline = kit.export_patch().palette
    stone, bricks = baseline.id('stone'), baseline.id('stone_bricks')
    swapped = list(baseline.states)
    swapped[stone], swapped[bricks] = swapped[bricks], swapped[stone]
    edits = VoxelPatch(Palette(swapped))
    assert edits.palette[stone] == baseline[bricks] and edits.palette[bricks] == baseline[stone]
    edits.put(*kit.to_local((-4, 0, -3)), 'stone')  # Read-only terrain, unchanged.
    edits.put(*kit.to_local((-5, 1, -3)), 'stone_bricks')
    changes = {(-4, 2, -3): 'minecraft:calcite', (-3, 4, -2): AIR}
    for xyz, state in changes.items():
        edits.put(*kit.to_local(xyz), state)
    packet = kit.to_dict()
    portable = fit_from_dict(slope, packet, voxel_recipe(edits)['voxels'])
    assert portable['passed'] and {tuple(row[:3]): row[3] for row in portable['delta']} == changes
    before = sparse_layer(slope, '20_parts')
    assert trial_fit_part(slope, kit, edits)['delta'] == changes
    assert assemble_part(slope, kit, edits)['delta'] == changes
    assert sparse_layer(slope, '20_parts') == before | changes
    reader = GeometryReader(str(slope.world.world))
    assert {p: reader.block(*p) for p in changes} == changes


def test_invalid_edit_index_is_rejected_before_publication(slope):
    kit = extract_part(slope, 'arc')
    edits = VoxelPatch()
    edits._section((0, 0, 0))[0, 1, 0] = len(edits.palette)
    for operation in (trial_fit_part, assemble_part):
        with pytest.raises(ValueError, match='outside its palette'):
            operation(slope, kit, edits)
    assert slope.check_published() == kit.base_revision


@pytest.mark.parametrize(('reason', 'xyz', 'state'), [
    ('unsupported_foot', (-4, 1, -3), 'air'),
    ('open_sky_obstruction', (-4, 6, 1), 'quartz_block'),
    ('stale_revision', (-4, 2, -3), 'tuff'),
    ('read_only_halo', (2, 4, 0), 'air'),
    ('outside_sandbox', (-11, 1, -3), 'air'),
    ('read_only_column', (1, 4, 0), 'tuff'),
    ('unauthorized_overwrite', (-2, 2, 0), 'tuff'),
    ('unauthorized_carve', (-2, 2, 0), 'air'),
])
def test_refused_fit_and_assembly_write_nothing(slope, reason, xyz, state):
    kit = extract_part(slope, 'arc')
    edits = kit.export_patch()
    edits.put(*kit.to_local(xyz), state)
    if reason == 'stale_revision':
        later = VoxelPatch()
        later.put(14, 3, 3, 'bricks')
        stage(slope, '30_later', later)
    before, revision = files(slope), slope.check_published()
    for operation in (trial_fit_part, assemble_part):
        result = operation(slope, kit, edits)
        assert not result['passed']
        hit = next(d for d in result['diagnostics'] if d['reason'] == reason)
        if reason == 'unsupported_foot':
            assert hit['gap_xyz'] == xyz and hit['xyz'] == (-4, 2, -3)
        else:
            assert hit['xyz'] == xyz
        if reason != 'stale_revision':
            assert result['endpoint_access']['instances'][0]['instance_id'] == 'arc'
        assert slope.check_published() == revision and files(slope) == before


def test_foundation_is_vertical_and_cannot_extend_below_core(slope):
    kit = extract_part(slope, 'arc')
    edits = kit.export_patch()
    edits.put(*kit.to_local((-3, 5, 0)), 'bricks')
    result = assemble_part(slope, kit, edits, foundation='tuff')
    assert result['passed']
    assert result['delta'] == {(-3, 5, 0): 'minecraft:bricks',
                               **{(-3, y, 0): 'minecraft:tuff' for y in (2, 3, 4)}}
    # Move the envelope upward. The support gap now extends below its lower edge.
    high = VoxelPatch()
    high.put(-6, 5, -3, 'bricks')
    stage(slope, '30_high', high, [dict(id='high', kind='pier', bbox=[-6, 3, -3, -6, 6, -3])])
    kit = extract_part(slope, 'high')
    before = files(slope)
    result = assemble_part(slope, kit, kit.export_patch(), foundation='tuff')
    assert not result['passed'] and result['diagnostics'][0]['reason'] == 'unsupported_foot'
    assert files(slope) == before


@pytest.mark.parametrize(('state', 'allowed', 'clearances', 'passed'), [
    ('air', [], [], False),
    ('air', ['20_parts'], [], True),
    ('air', [], [[-3, 2, 0, -3, 2, 0]], True),
    ('bricks', ['20_parts'], [], False),
])
def test_registered_carving_and_protected_layer_holes(slope, state, allowed, clearances, passed):
    patch = VoxelPatch()
    patch.put(-3, 2, 0, 'gold_block')
    stage(slope, '15_arch', patch, [dict(id='arch', kind='arch', bbox=[-3, 2, -1, -3, 2, 0],
                                        protection='carve_only_registered', allowed_carvers=allowed,
                                        clearances=clearances)])
    kit = extract_part(slope, 'arc')
    edits = VoxelPatch()
    edits.put(*kit.to_local((-3, 2, 0)), state)
    edits.put(*kit.to_local((-3, 2, -1)), 'tuff')  # UNSET in the protected layer.
    before = files(slope)
    result = assemble_part(slope, kit, edits)
    assert result['passed'] is passed
    if passed:
        assert result['delta_count'] == 2
    else:
        assert [hit['xyz'] for hit in result['diagnostics']] == [(-3, 2, 0)]
        assert files(slope) == before


def test_road_below_halo_and_explicit_road_mask(slope):
    high = VoxelPatch()
    stage(slope, '30_span', high, [dict(id='span', kind='arch', bbox=[-5, 6, 1, -4, 6, 1])])
    kit = extract_part(slope, 'span', halo=4, road_surfaces={'lane': [(-4, 0, 1)]})
    assert kit.halo_bbox[1] == 2 and kit.roads[0]['id'] == 'lane'
    edits = kit.export_patch()
    edits.paint((0, 0, 0, 1, 0, 0), 'stone')
    result = trial_fit_part(slope, kit, edits)
    assert result['roadway_airspace']['checked_cells'] == 1
    road_hit, = result['roadway_airspace']['violations']
    assert road_hit['samples'] == [(-4, 6, 1)]


def test_same_layer_locked_sibling_cannot_be_carved(slope):
    post = dict(id='inset', kind='post', bbox=[-4, 2, -3, -4, 2, -3], protection='locked')
    slope.commit_site(slope.database.parent / 'site.json', mcp_server._json, name='20_parts', sections=None,
                      palette=None, terrain=None, features=None, rollback=None, scene_edit=('upsert', post))
    kit = extract_part(slope, 'arc')
    before = files(slope)
    edits = kit.export_patch()
    edits.put(*kit.to_local((-4, 2, -3)), 'air')
    result = assemble_part(slope, kit, edits)
    assert not result['passed']
    assert dict(reason='unauthorized_carve', xyz=(-4, 2, -3), node_id='inset') in result['diagnostics']
    assert files(slope) == before


def test_automatic_footing_checks_every_added_cell(slope):
    cut = VoxelPatch()
    cut.put(-3, 3, 0, 'air')
    stage(slope, '40_opening', cut)
    kit = extract_part(slope, 'arc')
    edits = kit.export_patch()
    edits.put(*kit.to_local((-3, 5, 0)), 'bricks')
    before = files(slope)
    result = assemble_part(slope, kit, edits, foundation='tuff')
    assert not result['passed']
    assert dict(reason='occluded_by_layer', xyz=(-3, 3, 0), layer='40_opening') in result['diagnostics']
    assert files(slope) == before


def test_edit_shadowed_by_upper_layer_is_rejected(slope):
    patch = VoxelPatch()
    patch.put(-4, 2, -3, 'air')
    stage(slope, '40_cut', patch)
    kit = extract_part(slope, 'arc')
    edits = VoxelPatch()
    edits.put(*kit.to_local((-4, 2, -3)), 'bricks')
    before = files(slope)
    result = assemble_part(slope, kit, edits)
    assert not result['passed']
    assert result['diagnostics'] == [dict(reason='occluded_by_layer', xyz=(-4, 2, -3), layer='40_cut')]
    assert files(slope) == before


def test_publication_between_fit_and_commit_keeps_new_sibling(slope, monkeypatch):
    kit = extract_part(slope, 'arc')
    edits = VoxelPatch()
    edits.put(*kit.to_local((-4, 2, -3)), 'bricks')
    commit_site = slope.commit_site
    published = {}

    def intervene(*args, **options):
        other_store = mcp_server._store(slope.database.parent)
        sibling = extract_part(other_store, 'east')
        another = sibling.export_patch()
        another.put(*sibling.to_local((2, 4, 0)), 'tuff')
        newer = assemble_part(other_store, sibling, another)
        assert newer['passed']
        published.update(files(slope))
        return commit_site(*args, **options)

    monkeypatch.setattr(slope, 'commit_site', intervene)
    result = assemble_part(slope, kit, edits)
    assert not result['passed'] and result['diagnostics'][0]['reason'] == 'stale_revision'
    assert files(slope) == published
