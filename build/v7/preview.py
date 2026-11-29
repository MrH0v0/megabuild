"""Offline orthographic preview of a fill-box list - design loop without touching the server.

python build/v7/preview.py south east iso top [--mono] [--px 1600]
"""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib import (WHITE, WHITE2, WHITE3, TRIM, TRIM2, SLOT, SLOT2, GLASS, GOLD, GOLD2, ROCK,
                 ROCK_DARK, GRASS, MOSS, LEAF, LEAF2, TRUNK, WATER, LANTERN, SEA)

COL = {
    WHITE: (226, 220, 212), WHITE2: (214, 208, 201), WHITE3: (241, 237, 231),
    TRIM: (205, 199, 190), TRIM2: (176, 174, 172),
    SLOT: (44, 46, 54), SLOT2: (96, 100, 106), GLASS: (135, 180, 210),
    GOLD: (238, 196, 78), GOLD2: (196, 122, 84),
    'deepslate': (60, 62, 68), 'tuff': (108, 106, 96), 'stone': (124, 124, 124),
    'andesite': (132, 132, 130), 'cobbled_deepslate': (72, 74, 80),
    GRASS: (96, 148, 66), MOSS: (86, 122, 54), LEAF: (86, 132, 62), LEAF2: (64, 104, 54),
    TRUNK: (78, 58, 40), WATER: (58, 96, 168), LANTERN: (240, 200, 120), SEA: (200, 226, 210),
}
DEFAULT = (190, 190, 190)

VIEWS = {
    'south': (0.0, 0.0, -1.0),
    'north': (0.0, 0.0, 1.0),
    'east': (-1.0, 0.0, 0.0),
    'west': (1.0, 0.0, 0.0),
    'iso': (-0.62, -0.48, -0.62),
    'iso2': (0.62, -0.48, -0.62),
    'iso3': (0.62, -0.48, 0.62),
    'top': (0.0, -1.0, 0.0),
}
LIGHT = np.array([-0.28, 0.62, 0.73])
LIGHT = LIGHT / np.linalg.norm(LIGHT)

FACES = [((1, 0, 0), (1, 0, 0), (1, 0, 0)),
         ((-1, 0, 0), (-1, 0, 0), (-1, 0, 0)),
         ((0, 1, 0), (0, 1, 0), (0, 1, 0)),
         ((0, -1, 0), (0, -1, 0), (0, -1, 0)),
         ((0, 0, 1), (0, 0, 1), (0, 0, 1)),
         ((0, 0, -1), (0, 0, -1), (0, 0, -1))]


def camera(view):
    d = np.array(VIEWS[view], float)
    d /= np.linalg.norm(d)
    if view == 'top':
        r = np.array([1.0, 0.0, 0.0])
        u = np.array([0.0, 0.0, -1.0])
    else:
        r = np.cross(d, np.array([0.0, 1.0, 0.0]))
        if np.linalg.norm(r) < 1e-6:
            r = np.array([1.0, 0.0, 0.0])
        r /= np.linalg.norm(r)
        u = np.cross(r, d)
        u /= np.linalg.norm(u)
    return d, r, u


def shade(rgb, n, mono=False):
    if mono:
        v = 0.55 + 0.45 * max(0.0, float(np.dot(n, LIGHT)))
        return (int(255 * (0.35 + 0.65 * v)),) * 3
    k = float(np.dot(n, LIGHT))
    lit = 0.62 + 0.48 * max(0.0, k)
    cool = max(0.0, -k)
    r = rgb[0] * lit
    g = rgb[1] * lit
    b = rgb[2] * lit + 46 * cool * (rgb[0] / 255.0)
    return (min(255, int(r)), min(255, int(g)), min(255, int(b)))


def render(boxes, view='south', px=(1500, 1000), mono=False, bounds=None, ss=1, bg=(126, 172, 236)):
    d, r, u = camera(view)
    xs = np.array([b[0] for b in boxes] + [b[3] for b in boxes], float)
    ys = np.array([b[1] for b in boxes] + [b[4] for b in boxes], float)
    zs = np.array([b[2] for b in boxes] + [b[5] for b in boxes], float)
    if bounds is None:
        lo = np.array([xs.min(), ys.min(), zs.min()])
        hi = np.array([xs.max() + 1, ys.max() + 1, zs.max() + 1])
    else:
        lo = np.array(bounds[0], float)
        hi = np.array(bounds[1], float)
    # screen coords of the 8 bounds corners
    corners = [np.array([x, y, z]) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    su = [float(np.dot(c, r)) for c in corners]
    sv = [float(np.dot(c, u)) for c in corners]
    smin, smax = min(su), max(su)
    vmin, vmax = min(sv), max(sv)
    W, H = px[0] * ss, px[1] * ss
    pad = 8 * ss
    scale = min((W - 2 * pad) / max(1e-6, smax - smin), (H - 2 * pad) / max(1e-6, vmax - vmin))
    img = Image.new('RGB', (W, H), bg)
    dr = ImageDraw.Draw(img)

    def proj(x, y, z):
        sx = (x * r[0] + y * r[1] + z * r[2] - smin) * scale + (W - (smax - smin) * scale) / 2
        sy = H - ((x * u[0] + y * u[1] + z * u[2] - vmin) * scale + (H - (vmax - vmin) * scale) / 2)
        return sx, sy

    order = []
    for i, b in enumerate(boxes):
        cxx = (b[0] + b[3] + 1) * 0.5
        cyy = (b[1] + b[4] + 1) * 0.5
        czz = (b[2] + b[5] + 1) * 0.5
        order.append((cxx * d[0] + cyy * d[1] + czz * d[2], i))
    order.sort(reverse=True)
    for _, i in order:
        x0, y0, z0, x1, y1, z1, mat = boxes[i]
        x1 += 1
        y1 += 1
        z1 += 1
        rgb = COL.get(mat, DEFAULT)
        # pick the outward faces this view can see
        if x1 - x0 > 0 and y1 - y0 > 0 and z1 - z0 > 0:
            pass
        face_specs = []
        if d[0] < 0:
            face_specs.append((x1, np.array([1.0, 0, 0])))
        elif d[0] > 0:
            face_specs.append((x0, np.array([-1.0, 0, 0])))
        if d[1] < 0:
            face_specs.append((y1, np.array([0, 1.0, 0])))
        elif d[1] > 0:
            face_specs.append((y0, np.array([0, -1.0, 0])))
        if d[2] < 0:
            face_specs.append((z1, np.array([0, 0, 1.0])))
        elif d[2] > 0:
            face_specs.append((z0, np.array([0, 0, -1.0])))
        for val, n in face_specs:
            if abs(n[0]) > 0:
                quad = [(val, y0, z0), (val, y1, z0), (val, y1, z1), (val, y0, z0), ]
                quad = [(val, y0, z0), (val, y1, z0), (val, y1, z1), (val, y0, z1)]
            elif abs(n[1]) > 0:
                quad = [(x0, val, z0), (x1, val, z0), (x1, val, z1), (x0, val, z1)]
            else:
                quad = [(x0, y0, val), (x1, y0, val), (x1, y1, val), (x0, y1, val)]
            pts = [proj(*p) for p in quad]
            dr.polygon(pts, fill=shade(rgb, n, mono))
    if ss > 1:
        img = img.resize((px[0], px[1]), Image.LANCZOS)
    return img


def main():
    from city import build
    args = [a for a in sys.argv[1:] if a in VIEWS]
    mono = '--mono' in sys.argv
    px = 1500
    for i, a in enumerate(sys.argv[1:]):
        if a == '--px' and i + 2 <= len(sys.argv[1:]):
            px = int(sys.argv[1:][i + 1])
    views = args or ['south']
    t0 = __import__('time').time()
    bx = build()
    print(f'{len(bx)} boxes {bx.volume()/1e6:.1f}M blocks  build {__import__("time").time()-t0:.2f}s')
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'build', 'renders_v7')
    os.makedirs(out, exist_ok=True)
    for v in views:
        t1 = __import__('time').time()
        img = render(bx.items, v, px=(px, int(px * 0.66)), mono=mono)
        p = os.path.join(out, f'preview-{v}{"-mono" if mono else ""}.png')
        img.save(p)
        print(f'  {v}: {p}  ({__import__("time").time()-t1:.2f}s)')


if __name__ == '__main__':
    main()
