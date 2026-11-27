"""Compare live-world tool behavior on a repeatable high-altitude audit fixture."""
import argparse
import base64
from hashlib import sha256
import io
import json
import re
import time
from unittest.mock import patch

from PIL import Image

import lab
from lab import mc
from smoke import box, mcp


Y = 2029
SHAPES = {
    (-19, Y, -17): 'quartz_slab[type=bottom]',
    (-17, Y, -17): 'quartz_slab[type=top]',
    (-15, Y, -17): 'quartz_stairs[facing=north,half=bottom]',
    (-13, Y, -17): 'quartz_stairs[facing=east,half=bottom]',
    (-11, Y, -17): 'quartz_stairs[facing=north,half=top]',
    (-9, Y, -17): 'quartz_stairs[facing=north,half=bottom,shape=outer_right]',
}


def fixture():
    commands = ['fill -20 2028 -20 -8 2028 -16 minecraft:polished_andesite',
                'fill -8 2021 -21 8 2031 -20 minecraft:quartz_block']
    # A small independent sample with a real opening at the top build height.
    for x, top in enumerate((2026, 2028, 2029, 2030, 2029, 2028, 2026), start=-3):
        commands.append(f'fill {x} 2021 -21 {x} {top} -20 minecraft:air')
    for (x, y, z), state in SHAPES.items():
        commands.append(f'setblock {x} {y} {z} minecraft:{state}')
    commands.extend(['fill -3 2030 -17 -1 2030 -17 minecraft:gold_block',
                     'setblock -5 2031 -17 minecraft:air'])
    with lab.lifecycle_lock(), mc.loaded_area((-20, -21, 8, -16)):
        bad = [(cmd, out) for cmd, out in mc.cmds(commands)
               if not out.startswith(('Successfully filled', 'Changed the block',
                                      'No blocks were filled', 'Could not set the block'))]
        if bad:
            raise RuntimeError(bad)


def run(report):
    if lab.INSTANCE != 'audit' or not mc.is_running():
        raise RuntimeError('Start the isolated audit instance before running this probe')
    fixture()
    reader = mc.WorldReader()
    report['saved_shapes'] = {str(pos): reader.block(*pos) for pos in SHAPES}
    report['height_limit_block'] = reader.block(8, 2031, -20)
    report['arch_inside'] = reader.block(0, 2030, -21)
    report['arch_crown'] = reader.block(0, 2031, -21)

    import isorender
    sprites = isorender.Sprites(16)
    sprite_hashes = [sha256(sprites.get(state).tobytes()).hexdigest() for state in SHAPES.values()]
    report['different_stair_facings'] = sprite_hashes[2] != sprite_hashes[3]
    report['different_stair_halves'] = sprite_hashes[2] != sprite_hashes[4]
    report['different_slab_halves'] = sprite_hashes[0] != sprite_hashes[1]
    report['different_stair_corner'] = sprite_hashes[2] != sprite_hashes[5]

    with mcp() as request:
        request('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                               'clientInfo': {'name': 'toolchain-audit', 'version': '1'}})
        request('notifications/initialized', notification=True)

        def call(tool, **params):
            return request('tools/call', {'name': tool, 'arguments': params})

        def render(name, bounds, **params):
            start = time.perf_counter()
            result = call('render', **bounds, **params)
            evidence = {'error': result['isError'], 'seconds': round(time.perf_counter() - start, 3)}
            for item in result['content']:
                if item['type'] == 'image':
                    raw = base64.b64decode(item['data'], validate=True)
                    with Image.open(io.BytesIO(raw)) as im:
                        im.load()
                        evidence.update(size=im.size, sha256=sha256(raw).hexdigest(), bytes=len(raw))
                    path = lab.STATE / 'audit-evidence' / f'{report["label"]}-{name}.png'
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(raw)
                elif item['type'] == 'text':
                    evidence.setdefault('text', []).append(item['text'])
            return evidence

        bounds = box(-8, 2021, -21, 17, 11, 2)
        report['iso'] = render('iso', bounds, view='iso')
        report['south'] = render('south', bounds, view='south')
        report['east_section'] = render('east-section', box(0, 2021, -21, 1, 11, 2), view='east')
        report['perspective'] = render('perspective', bounds, view='perspective', max_px=640,
                                       camera={'position': [0.5, 2025, -9], 'target': [0.5, 2025, -21]})
        report['shape_image'] = render('shapes', box(-20, 2028, -20, 13, 3, 5))
        report['stair_top'] = render('stair-top', box(-15, Y, -17, 1, 1, 1), view='top')
        with Image.open(lab.STATE / 'audit-evidence' / f'{report["label"]}-stair-top.png') as im:
            report['stair_top_pixel'] = im.getpixel((0, 0))
        report['unknown_view'] = render('unknown', bounds, view='invalid-view')
        report['oversize'] = render('oversize', box(0, 0, 0, 350, 350, 350))
        result = call('build_layers', x=-3, y=2030, z=-17, legend={'a': 'air'}, layers=[['a. ']])
        report['carve'] = {'status': result['isError'],
                           'saved': [mc.WorldReader().block(x, 2030, -17) for x in (-3, -2, -1)]}
        result = call('place_blocks', blocks=[[-5, 2031, -17, 'quartz_block'],
                                              [-4, 2032, -17, 'quartz_block']])
        report['partial_write'] = {'status': result['isError'], 'content': result['content'],
                                   'valid_saved': mc.WorldReader().block(-5, 2031, -17)}
        result = call('build_layers', x=-3, y=2032, z=-17, legend={'q': 'quartz_block'}, layers=[['q']])
        report['layers_above_ceiling'] = {'status': result['isError'], 'content': result['content']}

        assert not call('place_blocks', blocks=[[0, 2016, 300, 'gold_block'], [40, 2016, 300, 'diamond_block'],
                                                [80, 2016, 300, 'amethyst_block']])['isError']
        source = box(0, 2016, 300, 65, 16, 32)
        overlap = call('clone', **source, dx=40, dy=2016, dz=300)
        reader = mc.WorldReader()
        report['clone_overlap'] = {'result': overlap, 'source_at_40': reader.block(40, 2016, 300),
                                   'destination_at_80': reader.block(80, 2016, 300)}
        disjoint = call('clone', **source, dx=160, dy=2016, dz=300)
        report['clone_disjoint'] = {'result': disjoint,
                                    'copied_marker': mc.WorldReader().block(200, 2016, 300)}
        report['clone_above_ceiling'] = call('clone', **box(0, 2016, 300, 1, 1, 1), dx=0, dy=2032, dz=300)

    with patch.object(mc.time, 'strftime', return_value='render-fixed-time.png'):
        _, p1 = mc.render(-19, Y, -17, -19, Y, -17, 'top')
        _, p2 = mc.render(-17, Y, -17, -17, Y, -17, 'top')
    report['render_files_distinct_same_second'] = p1 != p2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('label')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9_-]+', args.label):
        parser.error('label must contain lowercase letters, digits, hyphens or underscores')
    result = {'label': args.label}
    run(result)
    lab.json_file(lab.STATE / 'audit-evidence' / f'{args.label}.json', result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
