import json
from time import perf_counter
from unittest.mock import Mock

import pytest
from PIL import Image

from megabuild import inspect, mcp_server, wireframe
from megabuild.anvil import AIR
from megabuild.geometry import VoxelPatch


def test_million_samples_rejected_before_chunk_reads_and_retry(tmp_path, monkeypatch):
    probe = inspect.Probe(tmp_path, None, (-10, 0, 3, 989, 15, 1002))
    with monkeypatch.context() as patch:
        read = Mock(side_effect=AssertionError('read chunk during preflight'))
        patch.setattr(probe.reader, 'chunk', read)
        start = perf_counter()
        result = probe.query('surface_map', dict(stride=1))
        assert perf_counter() - start < 1
        read.assert_not_called()

    assert (result['rows'], result['columns'], result['samples']) == (1000, 1000, 1_000_000)
    assert result['status'] == 'sample_budget_exceeded'
    assert len(json.dumps(result)) < 512
    budget = result['max_samples']
    stride = result['recommended_stride']
    samples = len(range(0, 1000, stride)) ** 2
    assert samples <= budget < len(range(0, 1000, stride - 1)) ** 2
    retry = probe.surface_map(stride=stride)
    assert retry['class_counts'] == {'air': samples}
    assert len(retry['heights']) * len(retry['heights'][0]) == samples


def test_tile_suggestion_preserves_stride_and_clips_to_narrow_bounds(tmp_path):
    probe = inspect.Probe(tmp_path, None, (-5, -10, 20, 5, 22, 10**12 + 20))
    result = probe.surface_map(stride=4, max_samples=10)
    assert (result['rows'], result['columns']) == (250_000_000_001, 3)
    assert result['samples'] == 750_000_000_003
    assert result['recommended_stride'] == 100_000_000_001
    assert result['tiling'] == dict(side_blocks=12, columns=1, rows=10**12 // 12 + 1,
                                    first_bounds=[-5, -10, 20, 5, 22, 31])
    assert len(json.dumps(result)) < 512
    tile = probe.surface_map(result['tiling']['first_bounds'], stride=4, max_samples=10)
    assert tile['class_counts'] == {'air': 9}


def test_exact_sample_budget_preserves_published_top_map(worksite):
    store = mcp_server._store(worksite)
    voxels = VoxelPatch()
    voxels.put(-1, 1, 3, 'water')
    voxels.put(-1, 9, 3, 'gold_block')
    voxels.put(1, 2, 5, 'oak_log')
    store.replace_layer('tops', voxels, voxels.palette)
    store.commit()
    bounds = [-1, 0, 3, 3, 12, 5]
    assert inspect.surface_map(worksite.name, bounds, stride=2, max_samples=6) == dict(
        heights=[[9, None, None], [None, 2, None]],
        materials=[['minecraft:gold_block', AIR, AIR], [AIR, 'minecraft:oak_log', AIR]],
        classes=[['building', 'air', 'air'], ['air', 'vegetation', 'air']],
        stride=2, top_range=[2, 9], class_counts={'building': 1, 'air': 4, 'vegetation': 1},
    )
    result = inspect.surface_map(worksite.name, bounds, stride=2, max_samples=5)
    assert result['samples'] == 6 and result['recommended_stride'] == 3


def calibration(size, **options):
    return wireframe.CalibrationSpec('perspective', {'eye': [0, 0, 0], 'target': [0, 0, -1]},
                                     size, **options)


@pytest.mark.parametrize('invalid', [0, -1, 2.5, True])
def test_budgets_require_positive_integers(tmp_path, invalid):
    probe = inspect.Probe(tmp_path, None, (0, 0, 0, 0, 0, 0))
    with pytest.raises(ValueError, match='max_samples'):
        probe.surface_map(max_samples=invalid)
    with pytest.raises(ValueError, match='max_pixels'):
        wireframe.render_wireframe_overlay(calibration((1, 1)), [], max_pixels=invalid)


def test_oversized_blank_and_reference_rejected_before_rgba(tmp_path, monkeypatch):
    ref = tmp_path / 'reference.png'
    Image.new('RGB', (65, 32)).save(ref)
    allocated = Mock(side_effect=AssertionError('allocated image during preflight'))
    converted = Mock(side_effect=AssertionError('converted reference during preflight'))
    monkeypatch.setattr(Image, 'new', allocated)
    monkeypatch.setattr(Image.Image, 'convert', converted)
    guidance = 'Scale down the reference image and its annotations proportionally'
    with pytest.raises(ValueError, match=f'8192x8192.*{guidance}'):
        calibration((8192, 8192))
    size = (64, 32)
    with pytest.raises(ValueError, match=f'64x32.*{guidance}'):
        wireframe.render_wireframe_overlay(calibration(size), [], max_pixels=2047)
    with pytest.raises(ValueError, match=f'65x32.*{guidance}'):
        wireframe.render_wireframe_overlay(calibration(size, reference_image_path=ref), [], max_pixels=2048)
    allocated.assert_not_called()
    converted.assert_not_called()


@pytest.mark.parametrize('reference', [False, True])
def test_exact_pixel_budget_keeps_png_and_mark_location(tmp_path, reference):
    size = (63, 32)
    background = (25, 31, 40, 255)
    ref = None
    if reference:
        ref = tmp_path / 'reference.png'
        background = (23, 35, 90, 255)
        Image.new('RGB', size, background[:3]).save(ref)
    spec = calibration(size, reference_image_path=ref, anchors={'spire': (11, 18)})
    path = tmp_path / 'overlay.png'
    wireframe.render_wireframe_overlay(spec, [], max_pixels=2016, output_path=path)
    with Image.open(path) as png:
        assert (png.format, png.mode, png.size) == ('PNG', 'RGBA', size)
        assert png.getpixel((62, 31)) == background
        # The two-pixel marker ring is centered on the original hand-marked pixel.
        assert png.getpixel((11, 18)) == background
        for xy in [(9, 18), (13, 18), (11, 16), (11, 20)]:
            assert png.getpixel(xy) == (255, 255, 255, 255)
