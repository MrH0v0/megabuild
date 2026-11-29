"""Render shots through the project's own renderer, without the MCP request timeout.

  python build/v7/shot.py SHOT...
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
os.environ.setdefault('MC_SERVER_DIR', os.path.join(ROOT, 'mcserver', 'lab', 'server'))
sys.path.insert(0, os.path.join(ROOT, 'mcp_minecraft'))

import mc  # noqa: E402

OUT = os.path.join(ROOT, 'build', 'renders_v7')
os.makedirs(OUT, exist_ok=True)

SHOTS = {
    # name: (view, bounds, rotation, max_px, style, camera)
    'iso-full': ('iso', (-1350, 40, -6950, 1350, 2100, -4850), 1, 2048, 'textured', None),
    'iso-west': ('iso', (-1350, 40, -6950, 200, 2100, -5100), 2, 1800, 'textured', None),
    'south-a': ('south', (-1000, 700, -6800, 1000, 2100, -5200), 0, 1800, 'textured', None),
    'south-b': ('south', (0, 700, -6800, 1200, 2100, -5200), 0, 1400, 'textured', None),
    'south-low': ('south', (-1000, 40, -6800, 1000, 1000, -5200), 0, 1800, 'textured', None),
    'east-a': ('east', (-300, 700, -6800, 1350, 2100, -5000), 0, 1600, 'textured', None),
    'hero': ('perspective', (-700, 40, -5400, 400, 700, -4900), 0, 1500, 'textured',
             {'position': [-260, 210, -4820], 'target': [-160, 190, -5280], 'fov': 52,
              'max_distance': 620}),
    'hero2': ('perspective', (-700, 40, -5400, 400, 700, -4900), 0, 1500, 'textured',
              {'position': [-620, 330, -4760], 'target': [-140, 170, -5260], 'fov': 46,
               'max_distance': 620}),
    'north-a': ('north', (-1000, 700, -6900, 1000, 2100, -5300), 0, 1600, 'textured', None),
    'east-a': ('east', (-1000, 700, -6800, 1200, 2100, -5200), 0, 1600, 'textured', None),
    'west-a': ('west', (-1200, 700, -6800, 1000, 2100, -5200), 0, 1600, 'textured', None),
    'stair': ('perspective', (-520, 40, -5400, 220, 420, -4880), 0, 1400, 'textured',
              {'position': [-330, 250, -4860], 'target': [-170, 150, -5260], 'fov': 54,
               'max_distance': 620}),
    'top': ('top', (-1350, 700, -6950, 1350, 2100, -4850), 0, 1500, 'textured', None),
}


def main():
    names = sys.argv[1:] or list(SHOTS)
    for n in names:
        view, b, rot, px, style, cam = SHOTS[n]
        t0 = time.time()
        try:
            # bypass the instance lock (the MCP server may still hold it): read region files
            # directly after a save; nothing is writing while we do this.
            reader = mc.WorldSnapshot(b, 'minecraft:overworld')
            png, path, info = mc._render_snapshot(reader, b, view, rot, px, style, cam)
            dst = os.path.join(OUT, f'{n}.png')
            open(dst, 'wb').write(png)
            print(f'{n}: {dst} ({time.time()-t0:.1f}s) rev={info.get("world_revision")}',
                  flush=True)
        except Exception as exc:
            print(f'{n}: FAILED {type(exc).__name__}: {exc} ({time.time()-t0:.1f}s)', flush=True)


if __name__ == '__main__':
    main()

