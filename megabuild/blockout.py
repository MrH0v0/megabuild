"""Build a disposable massing layer with a matching scene outline."""

from .geometry import VoxelPatch
from .scene import SceneNode

MATERIALS = dict(
    building='white_concrete',
    roof='white_concrete',
    stair='orange_concrete',
    road='yellow_concrete',
    plaza='yellow_concrete',
    promenade='yellow_concrete',
    bridge='yellow_concrete',
    park='lime_concrete',
    garden='lime_concrete',
    water='light_blue_concrete',
    water_court='light_blue_concrete',
)


def build(records, bounds, layer='05_blockout'):
    patch = VoxelPatch()
    nodes = []
    for record in records:
        kind = record['kind']
        use = record.get('land_use', kind)
        node = SceneNode(**dict(record, layer=layer, land_use=use)).record(bounds)
        material = MATERIALS.get(use, MATERIALS.get(kind, 'white_concrete'))
        patch.paint(node['bbox'], material)
        nodes.append(node)
    return patch, nodes
