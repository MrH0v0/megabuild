"""Write one NumPy voxel tile to the live lab and report RCON command failures."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

import lab


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('voxels', type=Path, help='uncompressed .npy integer array indexed [x,y,z]')
    parser.add_argument('palette', type=Path, help='JSON array of Minecraft block names and states')
    parser.add_argument('x', type=int)
    parser.add_argument('y', type=int)
    parser.add_argument('z', type=int)
    parser.add_argument('--write-air', action='store_true')
    args = parser.parse_args()
    palette = json.loads(args.palette.read_text(encoding='utf-8'))
    if not isinstance(palette, list) or not palette or not all(isinstance(p, str) and p for p in palette):
        parser.error('palette must be a nonempty JSON list of block strings')
    array = np.load(args.voxels, mmap_mode='r', allow_pickle=False)
    if not isinstance(array, np.ndarray) or array.ndim != 3 or not array.size or array.dtype.kind not in 'iu':
        parser.error('voxels must be a nonempty, three-dimensional integer .npy array')
    width, height, depth = array.shape
    if array.size > 1_048_576 or max(width, depth) > 128:
        parser.error('tile limit is 1,048,576 voxels and 128 blocks per horizontal axis')
    if not lab.MIN_Y <= args.y <= args.y + height - 1 <= lab.MAX_Y:
        parser.error(f'tile must fit between Y={lab.MIN_Y} and Y={lab.MAX_Y}')
    if int(array.min()) < 0 or int(array.max()) >= len(palette):
        parser.error('array contains palette indexes outside the declared palette')
    with lab.lifecycle_lock():
        if not lab.mc.is_running():
            raise RuntimeError('Start the lab before writing tiles')
        result = lab.mc.place_array(args.x, args.y, args.z, array, palette, skip_air=not args.write_air)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    sys.exit(1 if result['error_count'] else 0)


if __name__ == '__main__':
    main()
