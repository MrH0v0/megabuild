"""Part capture budgets and bounded diagnostics on published, on-disk worlds."""

from collections import Counter, defaultdict
import hashlib
import json
from time import perf_counter
from unittest.mock import Mock

import pytest

from megabuild import mcp_server, part_kit
from megabuild.access import check_roadway_airspace
from megabuild.anvil import AIR, MAX_Y, MIN_Y, UNSET, GeometryReader, Palette
from megabuild.geometry import VoxelPatch
from megabuild.part_kit import assemble_part, extract_part, fit_from_dict, trial_fit_part
from megabuild.prefab import voxel_recipe


def site(worksite, bounds):
    mcp_server._json(worksite / 'site.json', {'bounds': bounds})
    return mcp_server._store(worksite)


def stage(store, layer, blocks, *nodes):
    store.commit_site(store.database.parent / 'site.json', mcp_server._json, name=layer,
                      sections=blocks, palette=blocks.palette, nodes=nodes,
                      terrain=None, features=[], rollback=None)


def digest(root):
    return {p.relative_to(root): hashlib.sha256(p.read_bytes()).digest()
            for p in root.rglob('*') if p.is_file()}


def test_sparse_giant_rejected_before_box_or_voxel_allocation(worksite, monkeypatch):
    bounds = [0, 0, 0, 999, 255, 999]
    store = site(worksite, bounds)
    patch = VoxelPatch()
    patch.put(0, 0, 0, 'stone')
    stage(store, 'parts', patch, dict(id='giant', kind='wall', bbox=bounds),
          dict(id='tiny', kind='post', bbox=[0] * 6))
    with store.reading() as db:
        assert db.execute('SELECT count(*) FROM patches').fetchone() == (1,)

    # Only the authoritative node is large. A small portable envelope cannot hide its cost.
    packet = extract_part(store, 'tiny', halo=0, max_cells=1).to_dict()
    packet['node']['id'] = 'giant'
    box = Mock(side_effect=AssertionError('box was read'))
    snapshot = Mock(side_effect=AssertionError('snapshot was allocated'))
    decode = Mock(side_effect=AssertionError('voxel data was decoded'))
    monkeypatch.setattr(GeometryReader, 'box', box)
    monkeypatch.setattr(part_kit, 'VoxelPatch', snapshot)
    monkeypatch.setattr(part_kit, 'patch_from_voxels', decode)
    for call, limit in [(lambda: extract_part(store, 'giant', halo=0), part_kit.DEFAULT_MAX_CELLS),
                        (lambda: fit_from_dict(store, packet, max_cells=4096), 4096)]:
        with pytest.raises(ValueError) as raised:
            call()
        message = str(raised.value)
        assert all(s in message for s in ('1000x256x1000', '256000000', str(limit)))
        assert 'split' in message.lower() and 'halo' in message.lower()
    for invalid in (0, -1, True, 3.5, '16'):
        with pytest.raises(ValueError, match='max_cells must be a positive integer'):
            extract_part(store, 'tiny', max_cells=invalid)
        with pytest.raises(ValueError, match='max_cells must be a positive integer'):
            fit_from_dict(store, packet, max_cells=invalid)
    box.assert_not_called()
    snapshot.assert_not_called()
    decode.assert_not_called()


@pytest.mark.parametrize('edge', [MIN_Y, MAX_Y])
def test_clipped_halo_sparse_round_trip_at_height_limit(worksite, edge):
    level = max(MIN_Y + 1, edge)
    core = [0, edge, 0, 2, level, 0]
    store = site(worksite, [-2, MIN_Y, -2, 5, MAX_Y, 2])
    ground = VoxelPatch()
    ground.paint((1, level - 1, 0, 2, level - 1, 0), 'stone')
    ground.put(3, edge, 0, 'gold_block')
    stage(store, 'ground', ground, dict(id='neighbor', kind='post', bbox=[3, edge, 0] * 2))
    part = VoxelPatch(Palette(['tuff', 'bricks']))
    part.put(0, edge, 0, 'bricks')
    part.put(1, level, 0, 'bricks')
    part.put(2, level, 0, 'tuff')
    stage(store, 'part', part, dict(id='piece', kind='wall', bbox=core))

    height = 3 if edge == MIN_Y else 2
    limit = 5 * height * 3
    with pytest.raises(ValueError, match=f'5x{height}x3 requires {limit} cells'):
        extract_part(store, 'piece', halo=1, max_cells=limit - 1)
    kit = extract_part(store, 'piece', halo=1, max_cells=limit)
    snapshot = kit.export_patch()
    edited = VoxelPatch(Palette(reversed(snapshot.palette.states)))
    assert edited.palette.id('bricks') != snapshot.palette.id('bricks')
    carve, replace, preserve, neighbor = (0, edge, 0), (1, level, 0), (2, level, 0), (3, edge, 0)
    assert snapshot.state(*kit.to_local(neighbor)) == 'minecraft:gold_block'
    edited.put(*kit.to_local(carve), 'air')
    edited.put(*kit.to_local(replace), 'calcite')
    assert edited.get(*kit.to_local(carve)) == 0 and edited.get(*kit.to_local(preserve)) == UNSET

    before = digest(worksite)
    edited.put(*kit.to_local(neighbor), 'bricks')
    refusal = assemble_part(store, kit, edited)
    assert refusal['diagnostics'] == [dict(reason='read_only_halo', xyz=neighbor)]
    assert digest(worksite) == before
    edited.put(*kit.to_local(neighbor), 'gold_block')
    expected = {carve: AIR, replace: 'minecraft:calcite'}
    assert trial_fit_part(store, kit, edited)['delta'] == expected
    packet, voxels = kit.to_dict(), voxel_recipe(edited)['voxels']
    result = fit_from_dict(store, packet, voxels, dry_run=False, max_cells=limit)
    assert result['passed'] and result['diagnostics'] == []
    assert {tuple(row[:3]): row[3] for row in result['delta']} == expected
    assert result['world_revision'] == store.check_published() != kit.base_revision
    reader = GeometryReader(str(store.world.world))
    assert [reader.block(*p) for p in (carve, replace, preserve, neighbor)] == [
        AIR, 'minecraft:calcite', 'minecraft:tuff', 'minecraft:gold_block']
    stale = fit_from_dict(store, packet, voxels, dry_run=False)
    assert stale['diagnostic_summary']['groups'] == [
        dict(reason='stale_revision', hits=1, affected_cells=1, omitted=0)]


def group_key(row):
    return (row['reason'], row.get('node_id'), row.get('layer'), row.get('road_id'),
            tuple(row.get('candidates', ())))


def test_ten_thousand_overlapping_refusals_are_exact_bounded_and_read_only(worksite):
    store = site(worksite, [-50, 0, -50, 49, 3, 49])
    core = [-50, 2, -50, 49, 2, 49]
    roads = [dict(id=name, kind='road', bbox=[lo, 0, 0, hi, 0, 0])
             for name, lo, hi in [('street', -50, 49), ('junction', -29, 29)]]
    floor = VoxelPatch().paint(roads[0]['bbox'], 'stone')
    stage(store, '00_floor', floor, *roads)
    stage(store, '10_part', VoxelPatch(), dict(id='piece', kind='wall', bbox=core))
    covers = [dict(id=name, kind='wall', bbox=[lo, 2, -50, hi, 2, 49], protection='locked')
              for name, lo, hi in [('west', -50, -1), ('east', 0, 49)]]
    roof = VoxelPatch().paint(core, 'bricks')
    stage(store, '20_roof', roof, *covers)
    kit = extract_part(store, 'piece', halo=0)
    edited = VoxelPatch().paint((*kit.to_local(core[:3]), *kit.to_local(core[3:])), 'tuff')

    # Enumerate the fixture independently, including each rule that hits the same XYZ.
    expected = defaultdict(set)
    for x in range(-50, 50):
        owner = 'west' if x < 0 else 'east'
        for z in range(-50, 50):
            expected['unauthorized_overwrite', owner, None, None, ()].add((x, 2, z))
            expected['occluded_by_layer', None, '20_roof', None, ()].add((x, 2, z))
        for road in roads:
            if road['bbox'][0] <= x <= road['bbox'][3]:
                candidates = tuple(sorted(('piece', owner)))
                expected['insufficient_clearance', None, None, road['id'], candidates].add((x, 2, 0))
    total = sum(map(len, expected.values()))
    assert len(set.union(*expected.values())) == 10_000 < total
    before, revision = digest(worksite), store.check_published()
    reference_roads = check_roadway_airspace(floor.merge(roof), kit.nodes)
    for fit in (trial_fit_part, assemble_part):
        start = perf_counter()
        result = fit(store, kit, edited)
        assert perf_counter() - start < 30
        assert not result['passed'] and result['delta_count'] == 0
        assert result['roadway_airspace'] == reference_roads
        summary = result['diagnostic_summary']
        assert (summary['hits'], summary['affected_cells']) == (total, 10_000)
        samples = Counter(group_key(row) for row in result['diagnostics'])
        assert all(row['xyz'] in expected[group_key(row)] for row in result['diagnostics'])
        groups = {group_key(row): row for row in summary['groups']}
        assert groups.keys() == expected.keys() == samples.keys()
        for key, cells in expected.items():
            assert groups[key]['hits'] == groups[key]['affected_cells'] == len(cells)
            assert 1 <= samples[key] <= 16
            assert groups[key]['omitted'] == len(cells) - samples[key]
        assert summary['omitted'] == total - sum(samples.values())
        assert len(json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode()) < 128 * 1024
        assert digest(worksite) == before and result['world_revision'] == store.check_published() == revision
