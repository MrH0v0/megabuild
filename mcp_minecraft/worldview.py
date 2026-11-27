"""Axis-aligned projections of saved block geometry."""
import numpy as np
from PIL import Image


ORTHO_VIEWS = {
    'south': (0, '+X'),
    'east': (1, '-Z'),
    'north': (2, '-X'),
    'west': (3, '+Z'),
}
SKY = (25, 35, 60)


def elevation(ids, palette, colors, invisible, view):
    """Render nearest occupied half-cells from the named side of the box."""
    from isorender import parse, stair_slab_shape

    rotation, _ = ORTHO_VIEWS[view]
    ids = np.rot90(ids, rotation, axes=(0, 2))
    width, height, depth = ids.shape
    shapes = np.ones((len(palette), 2, 2, 2), bool)
    for index, state in enumerate(palette):
        if invisible[index]:
            shapes[index] = False
        else:
            shape = stair_slab_shape(*parse(state), rotation=rotation)
            if shape is not None:
                shapes[index] = shape

    # Only expand one depth plane to half-block resolution at a time.
    visible = np.full((2 * width, 2 * height), -1, np.int32)
    for z in range(depth - 1, -1, -1):
        plane = ids[:, :, z]
        if invisible[plane].all():
            continue
        covered = shapes[plane].any(axis=-1).transpose(0, 2, 1, 3).reshape(visible.shape)
        fill = covered & (visible < 0)
        if fill.any():
            expanded = plane.repeat(2, axis=0).repeat(2, axis=1)
            visible[fill] = expanded[fill]
        if (visible >= 0).all():
            break
    image = colors[np.maximum(visible, 0)].astype(np.uint8)
    image[visible < 0] = SKY
    return Image.fromarray(image[:, ::-1].transpose(1, 0, 2))
