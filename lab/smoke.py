"""Run repeatable probes against a disposable lab world. Writes synthetic test blocks."""
import argparse
import base64
from contextlib import contextmanager
import io
import json
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

import numpy as np
from PIL import Image

import lab
from lab import mc


@contextmanager
def mcp():
    with subprocess.Popen([sys.executable, '-u', lab.__file__, 'mcp'],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        sequence = 0

        def request(method, params=None, notification=False):
            nonlocal sequence
            sequence += 1
            msg = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
            if not notification:
                msg['id'] = sequence
            child.stdin.write(json.dumps(msg).encode() + b'\n')
            child.stdin.flush()
            if notification:
                return
            line = child.stdout.readline()
            if not line:
                raise RuntimeError('MCB closed stdout')
            response = json.loads(line)
            if response.get('id') != sequence or 'error' in response:
                raise RuntimeError(response)
            return response['result']

        try:
            yield request
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.terminate()


def box(x, y, z, width, height, depth):
    return dict(x1=x, y1=y, z1=z, x2=x + width - 1, y2=y + height - 1, z2=z + depth - 1)


def has_geometry(im):
    # Sky gradients vary by row. Look for pixels that differ within a row.
    pixels = np.asarray(im.convert('RGB'))
    return bool(np.any(pixels != pixels[:, :1]))


def probe(metrics, tiles, legacy_fill_errors):
    if not mc.is_running() or 'file/lab-height' not in mc.cmd('datapack list enabled'):
        raise RuntimeError('Start the independent lab first')
    with mcp() as request:
        init = request('initialize', {'protocolVersion': '2025-06-18',
                                       'capabilities': {}, 'clientInfo': {'name': 'lab-smoke', 'version': '1'}})
        assert init['protocolVersion'] == '2025-06-18', init
        request('notifications/initialized', notification=True)
        assert request('ping') == {}
        tools = request('tools/list')['tools']
        metrics['mcp'] = {'protocol': init['protocolVersion'], 'tool_count': len(tools)}

        def call(name, **args):
            start = time.perf_counter()
            result = request('tools/call', {'name': name, 'arguments': args})
            return result, round(time.perf_counter() - start, 3)

        def content(name, **args):
            result, elapsed = call(name, **args)
            assert not result['isError'], result
            return result['content'], elapsed

        initial_chunks = mc.cmd('forceload query')
        # Unique throwaway coordinates avoid overwriting previous runs and expose cold chunk cost.
        x = random.SystemRandom().randrange(4096, 16384) * 512
        z = -512
        metrics['origin'] = [x, z]
        assert mc.WorldReader().chunk(x >> 4, z >> 4) is None, 'Choose an unused probe location'
        edge = box(x, 2031, z, 4, 1, 4)
        good, _ = content('fill', **edge, block='gold_block')
        assert re.search(r'~16 blocks changed', good[0]['text']), good
        bad, _ = call('fill', **{**edge, 'y1': 2032, 'y2': 2032}, block='stone')
        assert 'out of this world' in bad['content'][0]['text'], bad
        metrics['invalid_y_is_error'] = bad['isError']
        assert bad['isError'] != legacy_fill_errors, bad
        read, _ = content('get_blocks', **edge)
        assert json.loads(read[0]['text'])['counts'] == {'minecraft:gold_block': 16}, read
        parts, elapsed = content('render', **box(x - 2, 2028, z - 2, 8, 4, 8))
        png = base64.b64decode(next(p['data'] for p in parts if p['type'] == 'image'), validate=True)
        with Image.open(io.BytesIO(png)) as im:
            im.load()
            assert im.format == 'PNG' and has_geometry(im)
            metrics['high_render'] = dict(seconds=elapsed, size=im.size, bytes=len(png))
        (lab.STATE / 'smoke-high.png').write_bytes(png)

        stripe = np.ones((64, 8, 32), dtype=np.uint8)
        stripe[::8, :, :] = 2
        started = time.perf_counter()
        built = mc.place_array(x, 1700, z, stripe, ['air', 'stone', 'quartz_block'])
        elapsed = time.perf_counter() - started
        assert built['error_count'] == 0, built
        mc.cmd('save-all flush')
        actual = mc.WorldReader()
        for dx in range(64):
            assert actual.block(x + dx, 1700, z) == ('minecraft:quartz_block' if dx % 8 == 0
                                                     else 'minecraft:stone')
        metrics['procedural'] = dict(blocks=stripe.size, seconds=round(elapsed, 3),
                                     blocks_per_second=round(stripe.size / elapsed), **{
                                         k: v for k, v in built.items() if k != 'seconds'
                                     })
        print(json.dumps({'procedural': metrics['procedural']}), flush=True)

        metrics['dense_tiles'] = []
        for tile in range(tiles):
            bounds = box(x + 512 * (tile + 1), 1600, z, 128, 64, 128)
            changed, elapsed = content('fill', **bounds, block='stone')
            assert '~1048576 blocks changed' in changed[0]['text'], changed
            metrics['dense_tiles'].append(dict(blocks=1048576, seconds=elapsed,
                                               blocks_per_second=round(1048576 / elapsed)))
            print(json.dumps(metrics['dense_tiles'][-1]), flush=True)
            if tile == 0:
                # Include the whole 1M-voxel volume in a real isometric render.
                picture, elapsed = content('render', **bounds)
                png = base64.b64decode(next(p['data'] for p in picture if p['type'] == 'image'))
                with Image.open(io.BytesIO(png)) as im:
                    im.load()
                    assert im.format == 'PNG' and has_geometry(im), 'Immediate render missed the filled tile'
                    metrics['dense_render'] = dict(seconds=elapsed, size=im.size, bytes=len(png))
                (lab.STATE / 'smoke-dense.png').write_bytes(png)
        assert mc.cmd('forceload query') == initial_chunks, 'Probe leaked force-loaded chunks'
        metrics['tick_query'] = mc.cmd('tick query')
        metrics['players'] = mc.players()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tiles', type=int, choices=range(11), default=1,
                        metavar='0–10', help='number of 1,048,576-block dense cubes')
    parser.add_argument('--report', default='smoke')
    parser.add_argument('--legacy-fill-errors', action='store_true',
                        help='expect upstream fill to return invalid Y as a successful MCP result')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_-]+', args.report):
        parser.error('--report must be a simple file stem')
    metrics = {'utc': datetime.now(timezone.utc).isoformat(), 'version': lab.VERSION}
    try:
        probe(metrics, args.tiles, args.legacy_fill_errors)
        metrics['passed'] = True
    except Exception as exc:
        metrics.update(passed=False, error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        report = lab.STATE / f'{args.report}.json'
        lab.json_file(report, metrics)
        print(json.dumps(metrics, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
