"""Example of a BIG procedural build on the live server: a floating island with a tree.

The MCP tools are great for buildings; for organic terrain an AI agent (Claude Code / Codex) can write a
generator like this one and send the result with mc.place_array - thousands of blocks in a few seconds.

    python examples/floating_island.py               # in front of the first online player
    python examples/floating_island.py 40 110 -30    # at x y z (centre of the island top)
    python examples/floating_island.py 40 110 -30 14 # ... with radius 14
"""
import math, os, random, sys
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'mcp_minecraft'))
import mc  # noqa: E402


def smooth_noise(shape, scale, rng):
    """Cheap 2D value noise (bilinear) in [-1, 1]."""
    gx, gz = shape[0] // scale + 2, shape[1] // scale + 2
    g = rng.uniform(-1, 1, (gx, gz))
    xs = np.arange(shape[0]) / scale
    zs = np.arange(shape[1]) / scale
    x0, z0 = xs.astype(int), zs.astype(int)
    fx, fz = (xs - x0)[:, None], (zs - z0)[None, :]
    fx, fz = fx * fx * (3 - 2 * fx), fz * fz * (3 - 2 * fz)
    a, b = g[x0][:, z0], g[x0 + 1][:, z0]
    c, d = g[x0][:, z0 + 1], g[x0 + 1][:, z0 + 1]
    return (a * (1 - fx) + b * fx) * (1 - fz) + (c * (1 - fx) + d * fx) * fz


def island(R=11, seed=None):
    rng = np.random.default_rng(seed)
    r = random.Random(seed)
    pal = ['air', 'grass_block', 'dirt', 'stone', 'andesite', 'moss_block', 'oak_log[axis=y]', 'oak_leaves',
           'flowering_azalea_leaves', 'short_grass', 'poppy', 'dandelion', 'hanging_roots', 'lantern[hanging=true]',
           'iron_chain[axis=y]', 'coarse_dirt']
    P = {n.split('[')[0]: i for i, n in enumerate(pal)}
    S = 2 * R + 9
    depth = int(R * 1.3) + 4
    H = depth + 16
    ids = np.zeros((S, H, S), np.int32)
    c = S // 2
    edge = smooth_noise((S, S), 5, rng) * 0.25
    bump = smooth_noise((S, S), 4, rng)
    top_y = depth                                      # array y of the grass surface at the centre
    for x in range(S):
        for z in range(S):
            d = math.hypot(x - c, z - c) / (R * (1 + edge[x, z]))
            if d >= 1:
                continue
            surf = top_y + int(round(1.5 * (1 - d * d) + bump[x, z]))
            bottom = top_y - int((1 - d) ** 0.7 * depth * (0.75 + 0.35 * rng.random())) - 1
            for y in range(max(0, bottom), surf + 1):
                k = surf - y
                ids[x, y, z] = P['grass_block'] if k == 0 else P['dirt'] if k < 3 else (
                    P['andesite'] if rng.random() < 0.25 else P['stone'])
            if d > 0.7 and rng.random() < 0.4 and bottom > 0:
                ids[x, bottom, z] = P['moss_block']
                ids[x, bottom - 1, z] = P['hanging_roots']
            roll = rng.random()
            if roll < 0.3:
                ids[x, surf + 1, z] = P['short_grass']
            elif roll < 0.34:
                ids[x, surf + 1, z] = P[r.choice(['poppy', 'dandelion'])]
    # tree
    tx, tz = c + r.randint(-2, 2), c + r.randint(-2, 2)
    base = max(y for y in range(H) if ids[tx, y, tz] == P['grass_block']) + 1
    h = r.randint(5, 7)
    for y in range(base, base + h):
        ids[tx, y, tz] = P['oak_log']
    for dx in range(-4, 5):
        for dy in range(-2, 4):
            for dz in range(-4, 5):
                if dx * dx + (dy * 1.6) ** 2 + dz * dz <= 14 + rng.random() * 4:
                    x, y, z = tx + dx, base + h - 1 + dy, tz + dz
                    if 0 <= x < S and 0 <= y < H and 0 <= z < S and ids[x, y, z] in (0, P['short_grass']):
                        ids[x, y, z] = P['flowering_azalea_leaves'] if rng.random() < 0.25 else P['oak_leaves']
    # a lantern hanging under the canopy
    lx, lz = tx + 3, tz
    ly = base + h - 3
    if ids[lx, ly + 1, lz] in (P['oak_leaves'], P['flowering_azalea_leaves']) and ids[lx, ly, lz] == 0:
        ids[lx, ly, lz] = P['lantern']
    return ids, pal, (c, top_y, c)


def main():
    a = sys.argv[1:]
    R = int(a[3]) if len(a) > 3 else 11
    if len(a) >= 3:
        x, y, z = map(int, a[:3])
    else:
        info = mc.player_info()
        if not info.get('online'):
            sys.exit('No player online - pass coordinates: python examples/floating_island.py X Y Z')
        px, py, pz = info['block_pos']
        yaw = math.radians(info['yaw'])
        dist = R + 12
        x, y, z = int(px - math.sin(yaw) * dist), int(py) + 2, int(pz + math.cos(yaw) * dist)
    ids, pal, (cx, cy, cz) = island(R)
    res = mc.place_array(x - cx, y - cy, z - cz, ids, pal)
    print(f'island at {x} {y} {z}: {res}')


if __name__ == '__main__':
    main()
