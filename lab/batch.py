"""Write a NumPy voxel tile synchronously or as a durable placement job."""
import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np

import lab


def load_tile(parser, args):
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
    return array, palette


def require_server():
    if not lab.mc.is_running():
        raise RuntimeError('Start the lab before writing tiles')


def wait_for_job(manager, status, *, cancelling=False):
    print(json.dumps(status, ensure_ascii=False), flush=True)
    job_id = status['job_id']
    active = ('running', 'cancelling')
    if status['state'] in active:
        while status['state'] in active:
            try:
                time.sleep(.25)
                status = manager.status(job_id)
            except KeyboardInterrupt:
                status = manager.cancel(job_id)
        print(json.dumps(status, ensure_ascii=False), flush=True)
    if status['state'] == 'cancelled':
        return 0 if cancelling else 130
    return 0 if status['state'] == 'completed' else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('voxels', type=Path, nargs='?', help='uncompressed .npy integer array indexed [x,y,z]')
    parser.add_argument('palette', type=Path, nargs='?', help='JSON array of Minecraft block names and states')
    for axis in 'xyz':
        parser.add_argument(axis, type=int, nargs='?')
    parser.add_argument('--write-air', action='store_true')
    parser.add_argument('--expected-revision', help='world_revision from a render of these exact tile bounds')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--durable', action='store_true', help='save the plan before placing blocks')
    mode.add_argument('--resume', metavar='JOB_ID', help='resume from the stored plan')
    mode.add_argument('--status', metavar='JOB_ID', help='read the durable checkpoint')
    mode.add_argument('--cancel', metavar='JOB_ID', help='cancel and settle a job')
    args = parser.parse_args(argv)
    tile_args = (args.voxels, args.palette, args.x, args.y, args.z)
    if any(value is not None for value in (args.resume, args.status, args.cancel)):
        if any(value is not None for value in tile_args) or args.write_air or args.expected_revision is not None:
            parser.error('job control requires only a job ID')
        from jobs import Jobs

        manager = Jobs()
        if args.status is not None:
            print(json.dumps(manager.status(args.status), ensure_ascii=False), flush=True)
            return 0
        if args.cancel is not None:
            return wait_for_job(manager, manager.cancel(args.cancel), cancelling=True)
        with lab.lifecycle_lock():
            require_server()
            status = manager.resume(args.resume)
        return wait_for_job(manager, status)

    if any(value is None for value in tile_args):
        parser.error('submit a tile using voxels palette x y z')
    array, palette = load_tile(parser, args)
    if args.durable:
        from jobs import Jobs

        with lab.lifecycle_lock():
            require_server()
            manager = Jobs()
            status = manager.start_array(args.x, args.y, args.z, array, palette, skip_air=not args.write_air,
                                         expected_revision=args.expected_revision)
        del array
        return wait_for_job(manager, status)

    with lab.lifecycle_lock():
        require_server()
        result = lab.mc.place_array(args.x, args.y, args.z, array, palette, skip_air=not args.write_air,
                                    expected_revision=args.expected_revision)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    return 1 if result['error_count'] else 0


if __name__ == '__main__':
    sys.exit(main())
