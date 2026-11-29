"""V6 massing v2 — terraces that read as steps, a connected rock base, and districts that
dominate the plate. Shells only (thin plates, 3-thick risers, hollow district volumes).

Site: (0,-6000), W 2400 x D 1300, y 830..2028, H/W 0.50.

Run:  python build/v6_massing.py --stats
      python build/v6_massing.py --write     (tiled, save per tile)
"""
import argparse
import time
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'mcp_minecraft'))

CX, CZ = 0, -6000
W, D = 2400, 1300
CELL = 40
Y_BASE = 830
SHELF_STEPS = (110, 140, 160, 150, 120, 90)
SHELVES = []
_y = 1090
for s in SHELF_STEPS:
    _y += s
    SHELVES.append(_y)
PALACE_TOP = min(2028, SHELVES[-1] + 168)
Y_TOP = PALACE_TOP


def h2(x, z, s=0):
    v = (x * 374761393 + z * 668265263 + s * 2246822519) & 0xFFFFFFFF
    v = (v ^ (v >> 13)) * 1274126177 & 0xFFFFFFFF
    return (v ^ (v >> 16)) / 4294967295.0


def half_width(z, shrink=0.0):
    t = (z - (CZ - D // 2)) / D
    return W / 2 - 200 * (1 - t) ** 1.4 - shrink


def inside(x, z, shrink=0.0):
    return abs(z - CZ) <= D // 2 - shrink and abs(x - CX) <= half_width(z, shrink)


def shelf_of(x, z):
    """Height rises toward a peak left of the axis; noise keeps the terraces off rings."""
    t = (CZ + D // 2 - z) / D                 # 0 front .. 1 back
    t = max(0.0, min(1.0, t)) ** 0.55         # compress: the front half climbs most of the height
    peak = 0.4 * math.exp(-((x - (CX - 260)) ** 2) / (2 * 560 ** 2))
    wobble = 0.35 * math.sin(x / 240.0) * math.cos(z / 260.0)
    return int(max(0, min(5, round(t * 5.4 + peak + wobble))))


def box(x0, y0, z0, x1, y1, z1, block):
    return (x0, y0, z0, x1, y1, z1, block)


def geometry():
    g = []

    # ---- rock base: four stepped plates, each with a 4-thick perimeter wall
    courses = [(830, 900, 0), (900, 970, 70), (970, 1030, 140), (1030, SHELVES[0], 210)]
    for lo, hi, shrink in courses:
        for gx in range(-W // 2, W // 2, CELL):
            for gz in range(-D // 2, D // 2, CELL):
                x, z = CX + gx + CELL // 2, CZ + gz + CELL // 2
                if not inside(x, z, shrink):
                    continue
                if hi == SHELVES[0]:
                    g.append(box(x - CELL // 2, hi - 1, z - CELL // 2, x + CELL // 2 - 1, hi,
                                 z + CELL // 2 - 1, 'stone'))                 # only the top plate
                for dx, dz in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    if not inside(x + dx * CELL, z + dz * CELL, shrink):
                        x0, x1 = x - CELL // 2, x + CELL // 2 - 1
                        z0, z1 = z - CELL // 2, z + CELL // 2 - 1
                        if dx == -1:
                            x1 = x0 + 3
                        elif dx == 1:
                            x0 = x1 - 3
                        elif dz == -1:
                            z1 = z0 + 3
                        else:
                            z0 = z1 - 3
                        g.append(box(x0, lo, z0, x1, hi - 2, z1, 'deepslate'))

    # ---- six shelves: 2-thick plate plus a 3-thick riser on every exposed edge
    for gx in range(-W // 2, W // 2, CELL):
        for gz in range(-D // 2, D // 2, CELL):
            x, z = CX + gx + CELL // 2, CZ + gz + CELL // 2
            if not inside(x, z):
                continue
            k = shelf_of(x, z)
            floor = SHELVES[k]
            g.append(box(x - CELL // 2, floor - 1, z - CELL // 2, x + CELL // 2 - 1, floor,
                         z + CELL // 2 - 1, 'smooth_quartz'))
            below = SHELVES[k - 1] if k else SHELVES[0]
            if floor - below < 8:
                continue
            for dx, dz in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, nz = x + dx * CELL, z + dz * CELL
                if (not inside(nx, nz)) or shelf_of(nx, nz) < k:
                    x0, x1 = x - CELL // 2, x + CELL // 2 - 1
                    z0, z1 = z - CELL // 2, z + CELL // 2 - 1
                    if dx == -1:
                        x1 = x0 + 2
                    elif dx == 1:
                        x0 = x1 - 2
                    elif dz == -1:
                        z1 = z0 + 2
                    else:
                        z0 = z1 - 2
                    g.append(box(x0, below, z0, x1, floor - 2, z1,
                                 'calcite' if k >= 3 else 'stone'))

    # ---- districts: 85% of the cells, 32 wide, 50-170 tall, hollow shells
    for gx in range(-W // 2, W // 2, CELL):
        for gz in range(-D // 2, D // 2, CELL):
            x, z = CX + gx + CELL // 2, CZ + gz + CELL // 2
            if not inside(x, z):
                continue
            r = h2(x, z, 7)
            if r < 0.15:
                continue
            k = shelf_of(x, z)
            floor = SHELVES[k]
            h = int(50 + r * 120)
            if floor + h > Y_TOP - 30:
                h = max(40, Y_TOP - 30 - floor)
            w = CELL // 2
            blk = 'quartz_block' if r > 0.5 else 'calcite'
            x0, x1 = x - w, x + w
            z0, z1 = z - w, z + w
            g.append(box(x0, floor + h - 1, z0, x1, floor + h, z1, blk))          # roof
            g.append(box(x0, floor + 1, z0, x1, floor + h - 2, z0 + 1, blk))
            g.append(box(x0, floor + 1, z1 - 1, x1, floor + h - 2, z1, blk))
            g.append(box(x0, floor + 1, z0, x0 + 1, floor + h - 2, z1, blk))
            g.append(box(x1 - 1, floor + 1, z0, x1, floor + h - 2, z1, blk))

    # ---- tower clusters: the vertical massing that carries the silhouette
    for i in range(22):
        a = math.radians(i * 360 / 22 + 7)
        r = 260 + (i % 4) * 240
        x = int(CX - 420 + r * math.cos(a))
        z = int(CZ - 60 + r * math.sin(a) * 0.6)
        if not inside(x, z):
            continue
        floor = SHELVES[shelf_of(x, z)]
        top = min(Y_TOP - 2, floor + 260 + (i % 5) * 45)
        hw = 14 + (i % 3) * 4
        g.append(box(x - hw, floor + 1, z - hw, x + hw, top, z + hw, 'quartz_pillar'))
        g.append(box(x - hw - 2, top + 1, z - hw - 2, x + hw + 2, top + 3, z + hw + 2,
                     'chiseled_quartz_block'))

    # ---- the gate on the axis: piers on L4, deck at the citadel platform
    spring, radius = 1700, 230
    z0, z1 = CZ + 250, CZ + 370
    for sx in (-1, 1):
        px0, px1 = sorted((CX + sx * 250, CX + sx * 320))
        g.append(box(px0, 1600, z0, px1, spring + radius + 30, z1, 'quartz_block'))
    for deg in range(0, 181, 2):
        a = math.radians(deg)
        x = int(CX - radius * math.cos(a))
        y = int(spring + radius * math.sin(a))
        g.append(box(x - 9, y, z0, x + 9, y + 26, z1, 'quartz_block'))
    return g


def split(b, limit=32000):
    x1, y1, z1, x2, y2, z2, block = b
    vol = (x2 - x1 + 1) * (y2 - y1 + 1) * (z2 - z1 + 1)
    if vol <= limit:
        return [b]
    dx, dy, dz = x2 - x1 + 1, y2 - y1 + 1, z2 - z1 + 1
    if dx >= dy and dx >= dz:
        mid = (x1 + x2) // 2
        return split((x1, y1, z1, mid, y2, z2, block)) + split((mid + 1, y1, z1, x2, y2, z2, block))
    if dy >= dz:
        mid = (y1 + y2) // 2
        return split((x1, y1, z1, x2, mid, z2, block)) + split((x1, mid + 1, z1, x2, y2, z2, block))
    mid = (z1 + z2) // 2
    return split((x1, y1, z1, x2, y2, mid, block)) + split((x1, y1, mid + 1, x2, y2, z2, block))


def write(g, tile=256, batch=400, start=0):
    import mc
    cmds = []
    for b in g:
        cmds.extend(split(b))
    tiles = {}
    for c in cmds:
        key = (((c[0] + c[3]) // 2) // tile, ((c[2] + c[5]) // 2) // tile)
        tiles.setdefault(key, []).append(c)
    progress = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'v6_massing_progress.json')
    ok, done = 0, 0
    for idx, key in enumerate(sorted(tiles)):
        if idx < start:
            continue
        x0, z0 = key[0] * tile, key[1] * tile
        part = tiles[key]
        with mc.loaded_area((x0, z0, x0 + tile - 1, z0 + tile - 1)):
            for i in range(0, len(part), batch):
                chunk = part[i:i + batch]
                res = mc.cmds([f'fill {c[0]} {c[1]} {c[2]} {c[3]} {c[4]} {c[5]} minecraft:{c[6]} strict'
                               for c in chunk])
                bad = []
                for item in res:
                    out = item[1] if isinstance(item, tuple) else item
                    if out and not str(out).lower().startswith(
                            ('successfully', 'changed the block', 'no blocks', 'could not')):
                        bad.append(item)
                ok += len(chunk) - len(bad)
                if bad:
                    print('  error:', bad[0], flush=True)
        try:
            mc.cmd('save-all')
        except Exception as exc:
            print('  save deferred:', exc, flush=True)
        time.sleep(8)
        done += 1
        with open(progress, 'w', encoding='utf-8') as fh:
            json.dump({'tiles': done, 'tile_total': len(tiles), 'commands_ok': ok,
                       'commands_total': len(cmds)}, fh)
        print(f'  tile {done}/{len(tiles)} ({x0},{z0}) ok={ok}/{len(cmds)}', flush=True)
    p = mc.read_props()
    conn = mc.Rcon('127.0.0.1', int(p.get('rcon.port', 25575)), p['rcon.password'], timeout=300)
    try:
        conn.command('save-all flush')
    finally:
        conn.close()
    print('massing written')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stats', action='store_true')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--start', type=int, default=0)
    a = ap.parse_args()
    g = geometry()
    cum = sum((b[3] - b[0] + 1) * (b[4] - b[1] + 1) * (b[5] - b[2] + 1) for b in g)
    xs = [min(b[0], b[3]) for b in g], [max(b[0], b[3]) for b in g]
    ys = [min(b[1], b[4]) for b in g], [max(b[1], b[4]) for b in g]
    zs = [min(b[2], b[5]) for b in g], [max(b[2], b[5]) for b in g]
    print(f'boxes {len(g):,}  cumulative {cum/1e6:.1f}M')
    print(f'bounds x {min(xs[0])}..{max(xs[1])}  y {min(ys[0])}..{max(ys[1])}  z {min(zs[0])}..{max(zs[1])}')
    print(f'height {max(ys[1]) - min(ys[0]) + 1}  H/W {(max(ys[1]) - min(ys[0]) + 1) / W:.2f}')
    if a.write:
        write(g, start=a.start)


if __name__ == '__main__':
    main()
