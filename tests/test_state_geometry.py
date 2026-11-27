import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp_minecraft'))
from isorender import Sprites, stair_slab_shape


def test_stair_occupancy_and_rotation():
    north = stair_slab_shape('quartz_stairs', {'facing': 'north'})
    assert north[:, 0, :].all()
    assert north[:, 1, 0].all() and not north[:, 1, 1].any()
    east = stair_slab_shape('quartz_stairs', {'facing': 'north'}, rotation=1)
    assert np.array_equal(east, np.rot90(north, axes=(0, 2)))
    assert east[1, 1, :].all() and not east[0, 1, :].any()

    inner = stair_slab_shape('quartz_stairs', {'facing': 'north', 'shape': 'inner_right'})
    assert set(zip(*inner[:, 1, :].nonzero())) == {(0, 0), (1, 0), (1, 1)}
    outer_top = stair_slab_shape('quartz_stairs', {'half': 'top', 'shape': 'outer_right'})
    assert outer_top[:, 1, :].all()
    assert set(zip(*outer_top[:, 0, :].nonzero())) == {(1, 0)}


def test_slab_occupancy_and_sprite_vertical_position():
    bottom = stair_slab_shape('quartz_slab', {'type': 'bottom'})
    top = stair_slab_shape('quartz_slab', {'type': 'top'})
    assert (top[:, 1, :].all() and not top[:, 0, :].any()
            and bottom[:, 0, :].all() and not bottom[:, 1, :].any())
    assert stair_slab_shape('quartz_slab', {'type': 'double'}).all()

    sprite = Sprites.__new__(Sprites)
    sprite.a = 16
    y, x = np.mgrid[0:32, 0:32]
    sprite.px = np.stack([x + .5, y + .5], axis=-1).reshape(-1, 2)
    tex = np.full((16, 16, 4), 255, np.float32)
    bottom_pixels = sprite.steps(bottom, tex, tex)[..., 3]
    top_pixels = sprite.steps(top, tex, tex)[..., 3]
    np.testing.assert_array_equal(np.roll(top_pixels, 8, axis=0), bottom_pixels)
