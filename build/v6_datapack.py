"""Write the V6 massing as a datapack: thousands of fills run server-side per function call,
so the per-fill RCON round trip disappears.

Run:  python build/v6_datapack.py
      then in game:  reload ; function v6:p01 ; ...
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from v6_massing import geometry, split

WORLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'mcserver', 'lab',
                     'toolchain-audit', 'instance', 'server', 'world-v6')
PACK = os.path.join(WORLD, 'datapacks', 'v6')
PART = 800


def main():
    cmds = []
    for box in geometry():
        for x1, y1, z1, x2, y2, z2, block in split(box):
            cmds.append(f'fill {x1} {y1} {z1} {x2} {y2} {z2} minecraft:{block} strict')
    fn_dir = os.path.join(PACK, 'data', 'v6', 'function')
    os.makedirs(fn_dir, exist_ok=True)
    with open(os.path.join(PACK, 'pack.mcmeta'), 'w', encoding='utf-8') as f:
        f.write('{"pack":{"pack_format":75,"description":"V6 massing"}}')
    parts = [cmds[i:i + PART] for i in range(0, len(cmds), PART)]
    for i, part in enumerate(parts, 1):
        with open(os.path.join(fn_dir, f'p{i:02d}.mcfunction'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(part) + '\n')
    with open(os.path.join(PACK, 'data', 'minecraft', 'tags', 'function', 'load.json'), 'w') as f:
        f.write('{"values":[]}')
    print(f'{len(cmds)} fills -> {len(parts)} functions in {fn_dir}')
    print('run: reload ; ' + ' ; '.join(f'function v6:p{i:02d}' for i in range(1, len(parts) + 1))[:400])


if __name__ == '__main__':
    main()
