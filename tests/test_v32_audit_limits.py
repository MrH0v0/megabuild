"""Scale and exactness checks for audit sampling and streamed layer conflicts."""

from collections import Counter, defaultdict
from itertools import islice, product
import json
from time import perf_counter
import tracemalloc

from megabuild import audit, scene
from megabuild.geometry import VoxelPatch
from megabuild.world_store import LayerStore


def test_ten_thousand_floating_crumbs(monkeypatch):
    patch = VoxelPatch().paint((0, 8, 0, 198, 8, 198), 'stone',
                               where=lambda x, y, z: (x % 2 == 0) & (z % 2 == 0))
    calls = Counter()
    gap, finding = audit._Source.gap, audit._finding

    def counted_gap(*args):
        calls['gap'] += 1
        return gap(*args)

    def counted_finding(kind, box, **details):
        calls[kind] += 1
        return finding(kind, box, **details)

    monkeypatch.setattr(audit._Source, 'gap', counted_gap)
    monkeypatch.setattr(audit, '_finding', counted_finding)
    start = perf_counter()
    report = audit.audit(patch, (0, 0, 0, 198, 8, 198), facade_span=None)
    assert perf_counter() - start < 30
    stats = report['stats']
    assert stats['components'] == stats['floating_components'] == stats['floating_voxels'] == 10_000
    assert stats['crumb_floating'] == stats['total_errors'] == 10_000
    assert stats['visible_floating'] == stats['small_floating'] == 0
    assert stats['error_counts'] == {'floating_component': 10_000}
    assert not report['passed']
    assert calls == {'gap': 50, 'floating_component': 50}
    assert len(report['errors']) == len(report['closeup_cameras']) == 50
    assert len(report['floating_closeups']) == 20
    assert all(e['gap_to_ground'] == 8 and e['visibility'] == 'crumb' for e in report['errors'])
    assert stats['truncated_count'] == report['omitted_count'] == 9950
    assert len(json.dumps(report, separators=(',', ':'), ensure_ascii=False).encode('utf-8')) < 256 * 1024


def test_mixed_visibility_priorities_and_independent_error_counts():
    patch = VoxelPatch()
    for x in range(5):
        patch.put(3 * x, 4, 0, 'stone')
    patch.paint((18, 4, 0, 19, 5, 0), 'stone')  # Four blocks, span one: small.
    patch.paint((24, 4, 0, 26, 4, 0), 'stone')  # Three blocks with a visible span.
    patch.paint((30, 4, 0, 31, 5, 1), 'stone')
    bounds = (0, 0, 0, 35, 8, 3)
    barriers = [(x * 3, 0, 3) for x in range(11)]
    for limit in (2, 0):
        report = audit.audit(patch, bounds, facade_span=None, max_errors_per_kind=limit, walk_mask=barriers)
        stats = report['stats']
        assert not report['passed']
        assert stats['error_counts'] == {'floating_component': 8, 'unregistered_barrier': 11}
        assert stats['unregistered_barrier'] == 11
        assert stats['floating_voxels'] == 20
        assert (stats['crumb_floating'], stats['small_floating'], stats['visible_floating']) == (5, 1, 2)
        assert stats['total_errors'] == 19
        assert stats['truncated_count'] == report['omitted_count'] == 19 - 2 * limit
        assert len(report['errors']) == len(report['closeup_cameras']) == 2 * limit
        floating = [e for e in report['errors'] if e['kind'] == 'floating_component']
        assert [e['voxel_count'] for e in floating] == [3, 8][:limit]


def test_intents_outside_world_still_fail_with_no_samples():
    bounds = (0, 2100, 0, 7, 2101, 1)
    report = audit.audit(VoxelPatch(), bounds, intents=[bounds], max_errors_per_kind=0)
    assert not report['passed'] and not report['errors'] and not report['closeup_cameras']
    assert report['stats']['out_of_bounds'] == 32
    assert report['stats']['total_errors'] == report['stats']['truncated_count'] == report['omitted_count'] == 1


def _brute_conflicts(base, overlay, rules, bounds, *, force_lock=False):
    """Scalar reference using block names and independent, inclusive per-node checks."""
    cells = defaultdict(list)
    for p in product(*(range(a, b + 1) for a, b in zip(bounds[:3], bounds[3:]))):
        old, new = base.state(*p), overlay.state(*p)
        if old in (None, 'minecraft:air') or new is None or old == new:
            continue

        def contains(box):
            return all(lo <= value <= hi for value, lo, hi in zip(p, box[:3], box[3:]))

        covering = [r for r in rules if r['protection'] != 'writable' and contains(r['bbox'])]
        if not covering and not force_lock:
            continue
        if new != 'minecraft:air':
            kind = 'unauthorized_overwrite'
        else:
            allowed = all(r['protection'] == 'carve_only_registered' and
                          ('z' in r.get('allowed_carvers', ()) or any(map(contains, r.get('clearances', ()))))
                          for r in covering)
            kind = 'registered_carve' if allowed and not force_lock else 'unauthorized_carve'
        cells[kind].append(p)

    events = [dict(kind=kind, origin_layer='a', culprit_layer='z', voxel_count=len(points),
                   bbox=[*map(min, zip(*points)), *map(max, zip(*points))], samples=points[:16])
              for kind, points in cells.items()]
    return dict(events=events, registered_carve=len(cells['registered_carve']))


def _measure_conflicts(db, **options):
    tracemalloc.start()
    try:
        start = perf_counter()
        report = scene.conflicts(db, **options)
        seconds = perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert seconds < 30, (seconds, peak)
    return report, peak


def test_million_conflicts_match_scalar_rules_and_bound_workspace(tmp_path):
    small_peaks = {}
    for scale in (1, 16):
        # Misaligned section boundaries make the first 16 global samples span several sections.
        x, y, z = -17, -2, -1
        y1, z1 = y + 4 * scale - 1, z + 8 * scale - 1

        def slab(first, stop):
            return (x + first, y, z, x + stop - 1, y1, z1)

        width = 8 * scale
        bounds = slab(0, width)
        rules = [
            dict(id='owner', protection='carve_only_registered', bbox=bounds, allowed_carvers=['z']),
            dict(id='opening', protection='carve_only_registered', bbox=bounds, clearances=[slab(0, 2 * scale)]),
            dict(id='lock', protection='locked', bbox=slab(scale, 3 * scale), allowed_carvers=['z']),
            dict(id='second_lock', protection='locked', bbox=slab(scale, 2 * scale)),
        ]
        base = VoxelPatch().paint(bounds, 'stone')
        overlay = VoxelPatch().paint(slab(4 * scale, width), 'gold_block').paint(slab(0, 4 * scale), 'air')
        # ID 1 is stone in the base, gold in the stored overlay, and an unknown solid in the preview.
        preview = VoxelPatch().paint(slab(4 * scale, width - 2), 'tuff').paint(slab(0, 4 * scale), 'air')
        preview.paint(slab(width - 2, width - 1), 'stone')  # Last column is UNSET.
        store = LayerStore(tmp_path / str(scale))
        with store._open() as db:
            # Stage the two conflicting versions before registering protections to inspect them together.
            version = store._replace_layer(db, 'a', base, base.palette)
            store._replace_layer(db, 'z', overlay, overlay.palette)
            scene.save_nodes(db, version, 'a', [dict(r, kind='wall') for r in rules], bounds)
            for mode, patch, options in [('stored', overlay, {}), ('preview', preview, {'candidate': ('z', preview)})]:
                report, peak = _measure_conflicts(db, **options)
                if scale == 1:
                    assert report == _brute_conflicts(base, patch, rules, bounds)
                    small_peaks[mode] = peak
                else:
                    # Same group count, 4096 times as many voxels. Exclude input staging from the peak.
                    assert peak < small_peaks[mode] + 512 * 1024
                right = width if patch is overlay else width - 2
                spans = [('registered_carve', 0, scale), ('unauthorized_carve', scale, 4 * scale),
                         ('unauthorized_overwrite', 4 * scale, right)]
                assert len(report['events']) == len(spans)
                for event, (kind, first, stop) in zip(report['events'], spans):
                    box = slab(first, stop)
                    assert event['kind'] == kind and event['bbox'] == list(box)
                    assert event['voxel_count'] == (stop - first) * (y1 - y + 1) * (z1 - z + 1)
                    axes = [range(lo, hi + 1) for lo, hi in zip(box[:3], box[3:])]
                    assert event['samples'] == list(islice(product(*axes), 16))
                assert report['registered_carve'] == report['events'][0]['voxel_count']
            if scale == 1:
                assert scene.conflicts(db, candidate=('z', preview), layer_pairs=[('a', 'z')]) == (
                    _brute_conflicts(base, preview, rules, bounds, force_lock=True))
                # Replacing the origin drops its other persisted sections, and air cannot be a protected solid.
                new_base = VoxelPatch().paint(slab(0, 1), 'tuff')
                new_base.put(x, y, z, 'air')
                assert scene.conflicts(db, candidate=('a', new_base), layer_pairs=[('a', 'other')]) == (
                    _brute_conflicts(new_base, overlay, rules, bounds))
                assert scene.conflicts(db, layer_pairs=None) == _brute_conflicts(base, overlay, rules, bounds)
