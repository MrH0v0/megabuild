"""Mutate two saved chunks during a real render on a disposable Minecraft server."""
import argparse
from contextlib import closing
import io
import json
import os
from pathlib import Path
import sys
from tempfile import mkdtemp
from time import perf_counter
from unittest.mock import patch

import numpy as np
from PIL import Image

from job_recovery_probe import tickets, vanilla, wait_for
from maintainer_probe import EVIDENCE, INSTALL, ROOT, VERSION, available_ports


BOUNDS = (-1, 80, 0, 0, 80, 0)


def render(mc, max_px=16):
    started = perf_counter()
    raw, path, info = mc.render_view(*BOUNDS, view='south', max_px=max_px, style='flat')
    with Image.open(io.BytesIO(raw)) as pixels:
        colors = [pixels.getpixel((x, pixels.height // 2)) for x in (pixels.width // 4, 3 * pixels.width // 4)]
    return {'colors': colors, 'seconds': perf_counter() - started, 'info': info, 'path': path}


def guarded_writes(mc, stale, fresh):
    import mcp_server

    before = tickets(mc)
    started = perf_counter()
    try:
        mcp_server.t_fill(*BOUNDS, 'diamond_block', expected_revision=stale)
    except ValueError as exc:
        assert 'World revision conflict' in str(exc), exc
    else:
        raise AssertionError('The stale render was allowed to overwrite newer blocks')
    stale_seconds = perf_counter() - started
    assert tickets(mc) == before
    assert [mc.WorldReader().block(x, 80, 0) for x in (-1, 0)] == ['minecraft:stone'] * 2

    started = perf_counter()
    mcp_server.t_fill(*BOUNDS, 'diamond_block', expected_revision=fresh)
    guarded_seconds = perf_counter() - started
    diamond = render(mc)
    assert diamond['colors'] == [mc.color('diamond_block')] * 2
    mcp_server.t_place([[-1, 80, 0, 'red_concrete'], [0, 80, 0, 'red_concrete']],
                       expected_revision=diamond['info']['world_revision'])
    red = render(mc)
    assert red['colors'] == [mc.color('red_concrete')] * 2
    placed = mc.place_array(-1, 80, 0, np.zeros((2, 1, 1), dtype=np.uint8), ['quartz_block'],
                            expected_revision=red['info']['world_revision'])
    assert placed['error_count'] == 0 and render(mc)['colors'] == [mc.color('quartz_block')] * 2
    started = perf_counter()
    mcp_server.t_fill(*BOUNDS, 'diamond_block')
    unguarded_seconds = perf_counter() - started
    assert render(mc)['colors'] == [mc.color('diamond_block')] * 2
    assert tickets(mc) == before
    return {'stale_write_rejected': True, 'preserved_tickets': sorted(before),
            'guarded_fill_seconds': guarded_seconds, 'unguarded_fill_seconds': unguarded_seconds,
            'stale_check_seconds': stale_seconds, 'successful_guarded_writes': ['fill', 'place_blocks', 'place_array']}


def durable_writes(mc, stale):
    import mcp_server

    before = tickets(mc)

    def submit(material, **guard):
        operations = [{'from': list(BOUNDS[:3]), 'to': list(BOUNDS[3:]), 'block': material}]
        started = perf_counter()
        active = json.loads(mcp_server.t_job_start(operations, **guard)[0]['text'])

        def finished():
            state = json.loads(mcp_server.t_job_status(active['job_id'])[0]['text'])
            return state if state['state'] in ('completed', 'failed') else None

        return wait_for(finished, 20, 'durable revision probe'), perf_counter() - started

    stale_result, stale_time = submit('minecraft:stone', expected_revision=stale)
    assert stale_result['state'] == 'failed' and 'revision conflict' in stale_result['error'], stale_result
    assert stale_result['checkpoint'] == 0 and not stale_result['ticket_cleanup_pending']
    assert tickets(mc) == before
    preview = render(mc)
    assert preview['colors'] == [mc.color('diamond_block')] * 2
    guarded, guarded_time = submit('minecraft:stone', expected_revision=preview['info']['world_revision'])
    assert guarded['state'] == 'completed' and guarded['checkpoint'] == 2, guarded
    assert render(mc)['colors'] == [mc.color('stone')] * 2
    plain, plain_time = submit('minecraft:diamond_block')
    assert plain['state'] == 'completed' and plain['checkpoint'] == 2, plain
    assert render(mc)['colors'] == [mc.color('diamond_block')] * 2
    assert tickets(mc) == before
    return {'stale_status': stale_result, 'guarded_status': guarded,
            'seconds': {'stale': stale_time, 'guarded': guarded_time, 'unguarded': plain_time},
            'preserved_tickets': sorted(before)}


def run(java, jar, eula):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    root = Path(mkdtemp(prefix='state-audit-', dir=EVIDENCE))
    server = root / 'server'
    server.mkdir()
    (server / 'jvm-temp').mkdir()
    assert 'eula=true' in eula.read_text(encoding='utf-8').splitlines()
    (server / 'eula.txt').write_bytes(eula.read_bytes())
    os.environ.update(MC_SERVER_DIR=str(server), MC_VERSION=VERSION)
    options = os.environ.get('JDK_JAVA_OPTIONS', '')
    os.environ['JDK_JAVA_OPTIONS'] = f'{options} -Djava.io.tmpdir=jvm-temp -Djna.tmpdir=jvm-temp'
    sys.path.insert(0, str(ROOT / 'mcp_minecraft'))
    import mc

    def replace(material):
        assert mc.cmd('fill -1 80 0 0 80 0 ' + material + ' strict').startswith('Successfully filled ')
        with closing(mc.rcon()) as connection:
            mc.flush_world(connection)

    game, rcon = available_ports()
    props = mc.ensure_server_dir()
    props.update({'server-port': str(game), 'rcon.port': str(rcon),
                  'view-distance': '3', 'simulation-distance': '3'})
    mc.write_props(props)
    print(f'Evidence in {root}', flush=True)
    with vanilla(mc, java, jar, root, 'vanilla'):
        with mc.loaded_area((-1, 0, 0, 0)):
            replace('minecraft:gold_block')
        assert mc.cmd('forceload add -1 0 0 0').startswith('Marked')
        first = render(mc)
        original = mc.WorldReader.chunk
        overwritten = False

        def concurrent_write(reader, cx, cz):
            nonlocal overwritten
            chunk = original(reader, cx, cz)
            if (cx, cz) == (-1, 0) and not overwritten:
                overwritten = True
                # Raw RCON models a write outside MCB's coordinating lock.
                replace('minecraft:stone')
            return chunk

        images_before = set((server / 'renders').glob('*.png'))
        with patch.object(mc.WorldReader, 'chunk', concurrent_write):
            try:
                during = render(mc, max_px=20)
            except ValueError as exc:
                during = {'error': str(exc), 'published_images': len(set((server / 'renders').glob('*.png')) - images_before)}
        assert overwritten
        last = render(mc)
        assert first['colors'] == [mc.color('gold_block')] * 2
        assert last['colors'] == [mc.color('stone')] * 2
        assert mc.WorldReader().block(-1, 80, 0) == 'minecraft:stone'
        assert mc.WorldReader().block(0, 80, 0) == 'minecraft:stone'
        if 'error' in during:
            assert 'changed' in during['error'] and during['published_images'] == 0, during
            assert first['info']['world_revision'] != last['info']['world_revision']
        else:
            assert during['colors'] == [mc.color('gold_block'), mc.color('stone')], during
        guarded = None
        durable = None
        if hasattr(mc.loaded_area, 'expect_revision'):
            guarded = guarded_writes(mc, first['info']['world_revision'], last['info']['world_revision'])
            durable = durable_writes(mc, first['info']['world_revision'])
        assert mc.cmd('forceload remove -1 0 0 0').startswith('Unmarked')
    report = {'before': first, 'during': during, 'after': last, 'guarded_writes': guarded, 'durable_writes': durable}
    (root / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--java', type=Path, default=next(iter(INSTALL.glob('java25/*/bin/java.exe')), None))
    parser.add_argument('--jar', type=Path, default=INSTALL / f'server-{VERSION}.jar')
    parser.add_argument('--eula', type=Path, default=INSTALL / 'toolchain-audit/instance/server/eula.txt')
    args = parser.parse_args()
    run(args.java.resolve(), args.jar.resolve(), args.eula.resolve())
