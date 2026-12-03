from collections import Counter
from time import perf_counter
from types import SimpleNamespace

import pytest

from megabuild import walk
from megabuild.access import check_endpoint_access


LIMIT = 100
SIZE = 1_000_000
BOUNDS = (0, 0, 0, SIZE - 1, 4, 1)
GOAL = (SIZE - 1, 4, 1)


def million_points(counts):
    for x in range(SIZE):
        counts['pulled'] += 1
        # One uninspected lookahead distinguishes a truncated iterator from
        # an exhausted one whose last candidate exactly fits the budget.
        assert counts['pulled'] <= LIMIT + 1
        yield (x, 0, 0)


@pytest.fixture
def heaps(monkeypatch):
    sizes = []
    heapify = walk.heapify

    def count(queue):
        sizes.append(len(queue))
        assert len(queue) <= LIMIT
        heapify(queue)

    monkeypatch.setattr(walk, 'heapify', count)
    return sizes


@pytest.mark.parametrize('via', ['bbox', 'mask', 'direct'])
@pytest.mark.parametrize('floor', ['full', 'empty', 'blocked', 'isolated'])
def test_million_starts(via, floor, heaps, monkeypatch):
    counts = Counter()
    solid = walk._WalkMaterials.is_solid

    def count_surface(materials, *point):
        counts['inspected'] += 1
        assert counts['inspected'] <= LIMIT
        return solid(materials, *point)

    def state(x, y, z):
        if z == 0 and 0 <= x < SIZE:
            if floor == 'blocked' and y in (0, 1, 2):
                return 'stone'
            if y == 0 and (floor == 'full' or floor == 'isolated' and x == 0):
                return 'stone'
        return 'air'

    monkeypatch.setattr(walk._WalkMaterials, 'is_solid', count_surface)
    source = SimpleNamespace(state=state)
    since = perf_counter()
    if via == 'direct':
        result = walk.find_endpoint_path(source, million_points(counts), GOAL, BOUNDS, LIMIT)
    else:
        nodes = [dict(id='road', kind='road', bbox=(0, 0, 0, SIZE - 1, 0, 0)),
                 dict(id='hall', kind='room', expected_endpoints=[GOAL])]
        mask = {'road': million_points(counts)} if via == 'mask' else None
        report = check_endpoint_access(source, nodes, BOUNDS, road_surfaces=mask, max_visited=LIMIT)
        result, = report['instances'][0]['endpoints']
        assert counts['inspected'] == LIMIT
    assert perf_counter() - since < 5
    if via != 'bbox':
        assert counts['pulled'] == LIMIT + 1
    assert heaps == {'full': [LIMIT], 'isolated': [1], 'empty': [], 'blocked': []}[floor]
    assert result['status'] == 'undetermined'
    assert result['reason'] == ('search_budget' if floor == 'full' else 'start_budget')


def test_exact_budget_keeps_complete_search_reasons():
    source = SimpleNamespace(state=lambda x, y, z: 'stone' if (x, y, z) == (0, 0, 0) else 'air')
    seeds = [(0, 0, 0), (1, 0, 0)]
    result = walk.find_endpoint_path(source, iter(seeds), GOAL, BOUNDS, 2)
    assert result['status'] == 'unreachable' and result['blocking_xyz'] == (1, 0, 0)
    blocked = walk.find_endpoint_path(source, iter(seeds[1:]), GOAL, BOUNDS, 1)
    assert blocked == dict(status='undetermined', reason='no_walkable_road')
    hall = dict(id='hall', kind='room', expected_endpoints=[GOAL])
    empty = dict(id='road', kind='road', bbox=(1, 0, 0, 2, 0, 0))
    report = check_endpoint_access(source, [empty, hall], BOUNDS, max_visited=2)
    assert report['instances'][0]['reason'] == 'no_registered_road'


def test_overlapping_roads_and_outside_mask_entries_share_one_budget():
    counts = Counter()

    def outside_mask():
        for p in million_points(counts):
            yield (p[0], 0, -1)

    road = dict(id='road', kind='road', bbox=(0, 0, 0, 9, 0, 0))
    mask = {'mask': outside_mask()}
    hall = dict(id='hall', kind='room', expected_endpoints=[GOAL])
    nodes = [road, dict(road, id='overlap'), dict(road, id='mask'), hall]
    world = SimpleNamespace(state=lambda *p: 'air')
    report = check_endpoint_access(world, nodes, BOUNDS, road_surfaces=mask, max_visited=LIMIT)
    result, = report['instances'][0]['endpoints']
    assert result['reason'] == 'start_budget' and result['status'] == 'undetermined'
    assert counts['pulled'] == LIMIT - 20 + 1


def test_one_scan_and_material_cache_across_goals_and_instances():
    reads = Counter()

    def state(x, y, z):
        reads[x, y, z] += 1
        return 'stone' if y == z == 0 and 0 <= x <= 6 else 'air'

    source = SimpleNamespace(state=state)
    counts = Counter()
    road = dict(id='road', kind='road', bbox=BOUNDS)
    goals = [(4, 0, 0), (6, 0, 0)]
    halls = [dict(id=str(i), kind='room', expected_endpoints=goals) for i in range(2)]
    # First two cells share a chunk and the third seed is blocked. Each
    # endpoint has five settled stances available independently of seed cost.
    def mask():
        for p in [(0, 0, 0), (2, 0, 0), (1, 0, 1)]:
            counts['pulled'] += 1
            yield p

    report = check_endpoint_access(source, [road, *halls], BOUNDS, road_surfaces={'road': mask()}, max_visited=5)
    assert counts['pulled'] == 3 and max(reads.values()) == 1
    for hall in report['instances']:
        for result, goal in zip(hall['endpoints'], goals, strict=True):
            assert result['path'] == [(x, 0, 0) for x in range(2, goal[0] + 1)]
            assert result['visited'] == len(result['path'])
