"""Небесные Сады — floating-island lobby/arena map generator."""
import math, random, sys, os
import numpy as np
from world import World, Perlin, fbm

SEED = 20261104
rng = random.Random(SEED)
nrng = np.random.RandomState(SEED)

X0 = Z0 = -160
SIZE = 320
W = World(X0, Z0, SIZE, 0, 192)
B = W.bid
SURF = np.full((SIZE, SIZE), -999, np.int32)
THEME = np.zeros((SIZE, SIZE), np.int8)
TH = {'meadow': 1, 'cherry': 2, 'frost': 3, 'desert': 4, 'volcano': 5, 'rock': 6}
ISLANDS = []


def surf(x, z):
    ix, iz = x - X0, z - Z0
    if 0 <= ix < SIZE and 0 <= iz < SIZE:
        v = SURF[ix, iz]
        return int(v) if v > -999 else None
    return None


def theme_at(x, z):
    ix, iz = x - X0, z - Z0
    if 0 <= ix < SIZE and 0 <= iz < SIZE:
        return int(THEME[ix, iz])
    return 0


def wchoice(pairs, r=None):
    r = rng.random() if r is None else r
    tot = sum(w for _, w in pairs)
    acc = 0
    for v, w in pairs:
        acc += w / tot
        if r <= acc:
            return v
    return pairs[-1][0]


# ------------------------------------------------------------------ ids
I = {n: B(n) for n in [
    'stone', 'andesite', 'tuff', 'cobblestone', 'mossy_cobblestone', 'gravel', 'coal_ore', 'copper_ore', 'iron_ore',
    'dirt', 'coarse_dirt', 'rooted_dirt', 'grass_block', 'moss_block', 'calcite', 'diorite', 'dripstone_block',
    'snow_block', 'packed_ice', 'blue_ice', 'sand', 'sandstone', 'smooth_sandstone', 'red_sand',
    'terracotta', 'orange_terracotta', 'yellow_terracotta', 'white_terracotta', 'red_terracotta',
    'light_gray_terracotta', 'brown_terracotta', 'blackstone', 'basalt[axis=y]', 'cobbled_deepslate', 'deepslate',
    'magma_block', 'smooth_basalt', 'water', 'lava', 'clay', 'mud', 'amethyst_block', 'budding_amethyst',
    'polished_andesite', 'stone_bricks', 'mossy_stone_bricks', 'cracked_stone_bricks', 'cobbled_deepslate',
    'white_wool', 'obsidian', 'crying_obsidian', 'packed_mud', 'podzol']}

SOILS = {I['grass_block'], I['dirt'], I['coarse_dirt'], I['rooted_dirt'], I['moss_block'], I['podzol'],
         I['snow_block'], I['sand'], I['red_sand'], I['gravel'], I['blackstone'], I['tuff'], I['basalt[axis=y]']}


# ------------------------------------------------------------------ island columns
def column(theme, x, z, y0, y1, t, slope, r, pn):
    n = y1 - y0 + 1
    ys = np.arange(y0, y1 + 1)
    dd = y1 - ys
    rr = r.rand(n)
    off = int(4 * pn(x * 0.05 + 300, z * 0.05))
    band = (ys + off) % 13
    col = np.full(n, I['stone'], np.uint16)
    edge = t > 0.86

    if theme in ('meadow', 'cherry', 'rock'):
        col[band < 2] = I['andesite']
        col[band == 6] = I['tuff']
        if theme == 'cherry':
            col[(band == 9) | (band == 10)] = I['calcite']
        col[rr < 0.04] = I['cobblestone']
        col[(rr > 0.04) & (rr < 0.055)] = I['gravel']
        col[(rr > 0.055) & (rr < 0.07)] = I['coal_ore']
        col[(rr > 0.07) & (rr < 0.078)] = I['copper_ore']
        col[(rr > 0.078) & (rr < 0.083)] = I['iron_ore']
        low = ys - y0
        col[(low < 2) & (rr > 0.5)] = I['tuff']
        k = 2 if edge else 3 + int(r.rand() * 2)
        dirt = (dd >= 1) & (dd <= k)
        col[dirt] = I['dirt']
        col[dirt & (rr < 0.12)] = I['coarse_dirt']
        col[(dd == k) & (rr < 0.35)] = I['rooted_dirt']
        if slope > 2.2:
            col[dd == 0] = I['stone'] if r.rand() < 0.5 else I['andesite']
            col[(dd == 0) & (rr < 0.3)] = I['mossy_cobblestone']
        else:
            col[dd == 0] = I['grass_block']
        if t > 0.65 and r.rand() < 0.45 and n > 3:
            col[0] = I['moss_block']
        if r.rand() < 0.12 and n > 3:
            col[0] = I['dripstone_block']

    elif theme == 'frost':
        col[band < 2] = I['packed_ice']
        col[band == 5] = I['calcite']
        col[band == 9] = I['andesite']
        col[rr < 0.03] = I['blue_ice']
        col[(rr > 0.03) & (rr < 0.05)] = I['iron_ore']
        sub = (dd >= 2) & (dd <= 3)
        col[sub] = I['snow_block']
        col[sub & (rr < 0.4)] = I['packed_ice']
        if slope > 2.0:
            col[dd <= 1] = I['stone']
            col[(dd <= 1) & (rr < 0.4)] = I['packed_ice']
            col[(dd == 0) & (rr < 0.25)] = I['snow_block']
        else:
            col[dd <= 1] = I['snow_block']
        col[(ys - y0) < 2] = I['packed_ice']

    elif theme == 'desert':
        strata = [I['terracotta'], I['orange_terracotta'], I['orange_terracotta'], I['yellow_terracotta'],
                  I['white_terracotta'], I['terracotta'], I['red_terracotta'], I['light_gray_terracotta'],
                  I['orange_terracotta'], I['brown_terracotta'], I['yellow_terracotta'], I['terracotta']]
        sidx = ((ys + off) // 2) % len(strata)
        col[:] = np.array(strata, np.uint16)[sidx]
        col[(dd >= 3) & (dd <= 6)] = I['sandstone']
        if slope > 2.0:
            col[dd <= 2] = I['sandstone']
            col[(dd == 0) & (rr < 0.3)] = I['smooth_sandstone']
        else:
            col[dd <= 2] = I['sand']

    elif theme == 'volcano':
        col[:] = I['blackstone']
        col[band < 3] = I['basalt[axis=y]']
        col[band == 7] = I['cobbled_deepslate']
        col[band == 10] = I['deepslate']
        col[rr < 0.035] = I['magma_block']
        col[(rr > 0.035) & (rr < 0.05)] = I['obsidian']
        topm = wchoice([(I['blackstone'], 35), (I['basalt[axis=y]'], 20), (I['tuff'], 18),
                        (I['coarse_dirt'], 10), (I['smooth_basalt'], 10), (I['gravel'], 7)], r.rand())
        col[dd == 0] = topm
        col[(dd == 1) & (rr < 0.5)] = I['tuff']
        col[(ys - y0) < 3] = I['basalt[axis=y]']
    return col


def island(cx, cz, R, top, theme, seed, dome=5, hill=2.5, depth=1.0, shape=None, edge_amp=0.35):
    pn = Perlin(seed)
    r = int(R * (1 + edge_amp)) + 4
    xs = np.arange(cx - r, cx + r + 1)
    zs = np.arange(cz - r, cz + r + 1)
    X, Z = np.meshgrid(xs, zs, indexing='ij')
    d = np.hypot(X - cx, Z - cz)
    en = fbm(pn, X * 0.045, Z * 0.045, 3)
    reff = R * (1 + edge_amp * en * 1.8)
    t = d / np.maximum(reff, 1)
    hills = fbm(pn, X * 0.035 + 91, Z * 0.035 - 13, 3)
    s = top + dome * np.clip(1 - t * t, 0, 1) + hill * hills * 2
    rim = np.clip((t - 0.84) / 0.16, 0, 1)
    s = s - rim * rim * 2.2
    if shape is not None:
        s = shape(X, Z, s, t, d)
    si = np.floor(s).astype(int)
    gx, gz = np.gradient(s)
    slope = np.hypot(gx, gz)
    dn = fbm(pn, X * 0.07 - 50, Z * 0.07 + 20, 4)
    sp = fbm(pn, X * 0.16 + 7, Z * 0.16 - 3, 2)
    base = R * 0.85 * depth * np.clip(1 - t, 0, 1) ** 0.7 * (0.8 + 0.6 * dn)
    spikes = np.clip(sp - 0.1, 0, None) * R * 1.5 * depth * np.clip(1 - t, 0, 1) ** 0.4
    bot = si - 2 - np.floor(base + spikes).astype(int)
    inside = t < 1
    r_ = np.random.RandomState(seed)
    for i, j in zip(*np.nonzero(inside)):
        x, z = int(X[i, j]), int(Z[i, j])
        y1, y0 = int(si[i, j]), int(bot[i, j])
        col = column(theme, x, z, y0, y1, t[i, j], slope[i, j], r_, pn)
        ix, iz = x - X0, z - Z0
        W.a[ix, y0:y1 + 1, iz] = col
        SURF[ix, iz] = y1
        THEME[ix, iz] = TH[theme]
    info = dict(cx=cx, cz=cz, R=R, top=top, theme=theme, X=X, Z=Z, inside=inside, si=si, bot=bot, t=t)
    ISLANDS.append(info)
    underside(info, r_)
    return info


def underside(info, r_):
    X, Z, inside, bot, t, si, theme = info['X'], info['Z'], info['inside'], info['bot'], info['t'], info['si'], info['theme']
    for i, j in zip(*np.nonzero(inside)):
        x, z, yb = int(X[i, j]), int(Z[i, j]), int(bot[i, j])
        tv = t[i, j]
        rv = r_.rand()
        b = W.get(x, yb, z)
        if theme in ('meadow', 'cherry', 'rock'):
            if b == I['moss_block'] and rv < 0.55:
                W.set(x, yb - 1, z, 'hanging_roots')
            elif rv < 0.05 and tv < 0.85:
                drip(x, yb - 1, z, r_.randint(1, 5))
            elif rv < 0.07:
                W.set(x, yb - 1, z, 'glow_lichen[up=true]')
        elif theme == 'frost':
            if rv < 0.06 and tv < 0.9:
                for k in range(r_.randint(1, 4)):
                    W.set(x, yb - 1 - k, z, 'packed_ice' if k < 2 else 'ice')
        elif theme == 'desert':
            if rv < 0.04 and tv < 0.85:
                drip(x, yb - 1, z, r_.randint(1, 4))
        elif theme == 'volcano':
            if rv < 0.07 and tv < 0.9:
                L = r_.randint(1, 6)
                for k in range(L):
                    W.set(x, yb - 1 - k, z, 'basalt[axis=y]')
                if r_.rand() < 0.4:
                    W.set(x, yb - L, z, 'magma_block')
    # vines down the rim
    if theme in ('meadow', 'cherry', 'rock'):
        for i, j in zip(*np.nonzero(inside)):
            if r_.rand() > 0.3:
                continue
            x, z = int(X[i, j]), int(Z[i, j])
            for dx, dz, face in ((1, 0, 'west'), (-1, 0, 'east'), (0, 1, 'north'), (0, -1, 'south')):
                if surf(x + dx, z + dz) is None:
                    y = int(si[i, j]) - 1
                    L = r_.randint(2, 10)
                    for k in range(L):
                        if W.get(x, y - k, z) == 0 or W.get(x + dx, y - k, z) != 0:
                            break
                        W.set(x + dx, y - k, z, f'vine[{face}=true]')
                    break


def drip(x, y, z, L):
    if W.get(x, y + 1, z) == 0:
        return
    names = []
    if L == 1:
        names = ['tip']
    elif L == 2:
        names = ['frustum', 'tip']
    else:
        names = ['base'] + ['middle'] * (L - 3) + ['frustum', 'tip']
    for k, th in enumerate(names):
        W.set(x, y - k, z, f'pointed_dripstone[thickness={th},vertical_direction=down]')


# ------------------------------------------------------------------ shapes
def blob(cx, cy, cz, rx, ry, rz, pick, only_air=True, jitter=0.25, seed=0):
    """Fill a noisy ellipsoid. pick: block id, or fn(x,y,z)->id."""
    x0, x1 = int(math.floor(cx - rx - 1)), int(math.ceil(cx + rx + 1))
    y0, y1 = int(math.floor(cy - ry - 1)), int(math.ceil(cy + ry + 1))
    z0, z1 = int(math.floor(cz - rz - 1)), int(math.ceil(cz + rz + 1))
    xs = np.arange(x0, x1 + 1); ys = np.arange(y0, y1 + 1); zs = np.arange(z0, z1 + 1)
    Xg, Yg, Zg = np.meshgrid(xs, ys, zs, indexing='ij')
    q = ((Xg - cx) / rx) ** 2 + ((Yg - cy) / ry) ** 2 + ((Zg - cz) / rz) ** 2
    rnd = np.random.RandomState((seed * 7919 + x0 * 31 + z0 * 17 + y0) & 0x7fffffff).rand(*q.shape)
    mask = q <= 1 - jitter * rnd
    for x, y, z in zip(Xg[mask], Yg[mask], Zg[mask]):
        x, y, z = int(x), int(y), int(z)
        if only_air and W.get(x, y, z) != 0:
            continue
        b = pick(x, y, z) if callable(pick) else pick
        if b is not None:
            W.set(x, y, z, b)


def tube(p0, p1, r0, r1, pick, only_air=False):
    p0 = np.array(p0, float); p1 = np.array(p1, float)
    L = np.linalg.norm(p1 - p0)
    n = max(2, int(L * 2.5))
    for k in range(n + 1):
        f = k / n
        c = p0 + (p1 - p0) * f
        r = r0 + (r1 - r0) * f
        if r < 0.7:
            x, y, z = (int(round(v)) for v in c)
            if not (only_air and W.get(x, y, z)):
                W.set(x, y, z, pick(x, y, z) if callable(pick) else pick)
            continue
        ri = int(math.ceil(r))
        for dx in range(-ri, ri + 1):
            for dy in range(-ri, ri + 1):
                for dz in range(-ri, ri + 1):
                    if dx * dx + dy * dy + dz * dz <= r * r + 0.3:
                        x, y, z = int(round(c[0] + dx)), int(round(c[1] + dy)), int(round(c[2] + dz))
                        if only_air and W.get(x, y, z):
                            continue
                        W.set(x, y, z, pick(x, y, z) if callable(pick) else pick)


def curve(pts, steps=12):
    """Quadratic/cubic bezier through control points -> list of points."""
    pts = [np.array(p, float) for p in pts]
    out = []
    for k in range(steps + 1):
        t = k / steps
        ps = pts[:]
        while len(ps) > 1:
            ps = [ps[i] * (1 - t) + ps[i + 1] * t for i in range(len(ps) - 1)]
        out.append(ps[0])
    return out


def tube_path(pts, r0, r1, pick, only_air=False):
    n = len(pts) - 1
    for k in range(n):
        tube(pts[k], pts[k + 1], r0 + (r1 - r0) * k / n, r0 + (r1 - r0) * (k + 1) / n, pick, only_air)


LEAFP = Perlin(77)


def oak_leaf_pick(x, y, z):
    v = LEAFP((x + y * 0.6) * 0.13, (z - y * 0.4) * 0.13)
    if v > 0.28:
        return 'flowering_azalea_leaves[persistent=true]'
    if v < -0.22:
        return 'azalea_leaves[persistent=true]'
    return 'oak_leaves[persistent=true]'


def hang_from_leaves(box, chance, kinds, r_):
    """Hang cave vines below leaf blocks in a box."""
    (x0, y0, z0), (x1, y1, z1) = box
    leaf_ids = {i for i, n in enumerate(W.palette) if n.endswith('leaves[persistent=true]') or '_leaves[' in n}
    sub = W.a[x0 - X0:x1 - X0 + 1, y0:y1 + 1, z0 - Z0:z1 - Z0 + 1]
    isleaf = np.isin(sub, list(leaf_ids))
    below_air = np.zeros_like(isleaf)
    below_air[:, 1:, :] = sub[:, :-1, :] == 0
    cand = np.argwhere(isleaf & below_air)
    for ix, iy, iz in cand:
        if r_.random() > chance:
            continue
        x, y, z = x0 + ix, y0 + iy, z0 + iz
        L = r_.randint(1, 6)
        kind = r_.choice(kinds)
        for k in range(1, L + 1):
            if W.get(x, y - k, z) != 0:
                L = k - 1
                break
        if L <= 0:
            continue
        for k in range(1, L + 1):
            if kind == 'cave':
                last = k == L
                berries = 'true' if r_.random() < 0.45 else 'false'
                W.set(x, y - k, z, f'cave_vines[age=25,berries={berries}]' if last else f'cave_vines_plant[berries={berries}]')
            elif kind == 'leaf':
                if k <= 2:
                    W.set(x, y - k, z, W.getn(x, y, z))
            elif kind == 'spore':
                W.set(x, y - 1, z, 'spore_blossom')
                break


# ------------------------------------------------------------------ trees
def giant_tree(x0, y0, z0, seed):
    r_ = random.Random(seed)
    H = 27
    wood = lambda x, y, z: 'dark_oak_wood[axis=y]'
    trunk_c = []
    for h in range(H + 1):
        f = h / H
        rad = 4.8 - 2.9 * f ** 0.75
        cx = x0 + 1.6 * math.sin(h * 0.13)
        cz = z0 + 1.1 * math.cos(h * 0.11 + 1.0)
        trunk_c.append((cx, y0 + h, cz, rad))
        ri = int(math.ceil(rad))
        for dx in range(-ri - 1, ri + 2):
            for dz in range(-ri - 1, ri + 2):
                if dx * dx + dz * dz <= rad * rad:
                    x, z = int(round(cx + dx)), int(round(cz + dz))
                    edge = dx * dx + dz * dz > (rad - 1.2) ** 2
                    b = 'dark_oak_wood[axis=y]'
                    if edge and h < 12 and r_.random() < 0.18 * (1 - h / 12):
                        b = 'moss_block'
                    elif edge and r_.random() < 0.08:
                        b = 'oak_wood[axis=y]'
                    W.set(x, y0 + h, z, b)
    # roots
    for k in range(8):
        a = k * 2 * math.pi / 8 + r_.uniform(-0.25, 0.25)
        L = r_.uniform(6.5, 9.5)
        p0 = (x0 + math.cos(a) * 3.0, y0 + 3.5, z0 + math.sin(a) * 3.0)
        p1 = (x0 + math.cos(a) * (3 + L * 0.5), y0 + 1.2, z0 + math.sin(a) * (3 + L * 0.5))
        p2 = (x0 + math.cos(a + 0.15) * (3 + L), y0 - 1.5, z0 + math.sin(a + 0.15) * (3 + L))
        tube_path(curve([p0, p1, p2], 8), 2.0, 0.6, wood)
    # branches
    ends = []
    nb = 7
    for k in range(nb):
        a = k * 2 * math.pi / nb + r_.uniform(-0.3, 0.3)
        hb = r_.uniform(13, 23)
        c = trunk_c[int(hb)]
        L = r_.uniform(11, 17)
        rise = r_.uniform(0.35, 0.7)
        p0 = (c[0], c[1], c[2])
        p1 = (c[0] + math.cos(a) * L * 0.5, c[1] + L * rise * 0.35, c[2] + math.sin(a) * L * 0.5)
        p2 = (c[0] + math.cos(a + 0.2) * L, c[1] + L * rise, c[2] + math.sin(a + 0.2) * L)
        pts = curve([p0, p1, p2], 10)
        tube_path(pts, 2.0, 0.8, wood)
        ends.append((p2, r_.uniform(5.8, 7.4)))
        for s in (-1, 1):
            m = pts[r_.randint(4, 7)]
            a2 = a + s * r_.uniform(0.6, 1.1)
            L2 = L * r_.uniform(0.4, 0.6)
            q = (m[0] + math.cos(a2) * L2, m[1] + L2 * r_.uniform(0.4, 0.9), m[2] + math.sin(a2) * L2)
            tube_path(curve([m, ((m[0] + q[0]) / 2, m[1] + 1, (m[2] + q[2]) / 2), q], 6), 1.1, 0.5, wood)
            ends.append((q, r_.uniform(3.8, 5.0)))
    top = trunk_c[-1]
    ends.append(((top[0], top[1] + 3, top[2]), 9.5))
    for (p, rad) in ends:
        blob(p[0], p[1] + 1, p[2], rad, rad * 0.62, rad, oak_leaf_pick, only_air=True, jitter=0.35, seed=int(p[0] * 13 + p[2]))
        for _ in range(2):
            blob(p[0] + r_.uniform(-rad, rad) * 0.7, p[1] + r_.uniform(-1, 1.5), p[2] + r_.uniform(-rad, rad) * 0.7,
                 rad * 0.55, rad * 0.4, rad * 0.55, oak_leaf_pick, only_air=True, jitter=0.4, seed=r_.randint(0, 99999))
    R = 30
    hang_from_leaves(((x0 - R, y0 + 8, z0 - R), (x0 + R, y0 + 50, z0 + R)), 0.10, ['cave', 'cave', 'leaf'], r_)
    # hanging lanterns from a few branch tips
    for (p, rad) in ends[:-1]:
        if r_.random() < 0.55:
            x, z = int(round(p[0])), int(round(p[2]))
            y = int(round(p[1])) - int(rad * 0.62) - 1
            while W.get(x, y, z) != 0 and y > y0:
                y -= 1
            if W.get(x, y + 1, z) == 0:
                continue
            L = r_.randint(1, 3)
            for k in range(L):
                W.set(x, y - k, z, 'iron_chain[axis=y]')
            W.set(x, y - L, z, 'lantern[hanging=true]')
    return ends


def cherry_tree(x, y, z, r_, size=1.0):
    wood = 'cherry_wood[axis=y]'
    h = int(r_.uniform(4, 6) * size)
    lean = r_.uniform(0, 2 * math.pi)
    top = (x + math.cos(lean) * 1.2, y + h, z + math.sin(lean) * 1.2)
    tube_path(curve([(x, y, z), (x, y + h * 0.5, z), top], 6), 0.8 * size + 0.2, 0.5, wood)
    nb = r_.randint(2, 4)
    for k in range(nb):
        a = lean + k * 2 * math.pi / nb + r_.uniform(-0.5, 0.5)
        L = r_.uniform(3, 5) * size
        e = (top[0] + math.cos(a) * L, top[1] + r_.uniform(1.5, 3) * size, top[2] + math.sin(a) * L)
        tube_path(curve([top, ((top[0] + e[0]) / 2, top[1] + 0.5, (top[2] + e[2]) / 2), e], 5), 0.5, 0.5, wood)
        rr = r_.uniform(3.5, 4.8) * size
        blob(e[0], e[1] + 1, e[2], rr, rr * 0.5, rr, 'cherry_leaves[persistent=true]', jitter=0.35, seed=r_.randint(0, 1 << 20))
    rr = 4.2 * size
    blob(top[0], top[1] + 3, top[2], rr, rr * 0.55, rr, 'cherry_leaves[persistent=true]', jitter=0.3, seed=r_.randint(0, 1 << 20))
    R = int(9 * size)
    hang_from_leaves(((x - R, y + 2, z - R), (x + R, y + 14, z + R)), 0.22, ['leaf'], r_)
    # petals under
    for _ in range(int(55 * size)):
        a = r_.uniform(0, 2 * math.pi); d = r_.uniform(0, 7 * size)
        px, pz = int(round(x + math.cos(a) * d)), int(round(z + math.sin(a) * d))
        sy = surf(px, pz)
        if sy is not None and W.get(px, sy, pz) == I['grass_block'] and W.get(px, sy + 1, pz) == 0:
            W.set(px, sy + 1, pz, f'pink_petals[flower_amount={r_.randint(1, 4)},facing={r_.choice(["north", "south", "east", "west"])}]')


def spruce(x, y, z, h, r_, snow=True):
    for k in range(h):
        W.set(x, y + k, z, 'spruce_log[axis=y]')
    maxr = h * 0.33
    start = 2
    for k in range(start, h + 2):
        f = (k - start) / (h + 1 - start)
        rad = maxr * (1 - f) ** 0.9
        if (k % 2) == 0:
            rad *= 0.65
        rad = max(rad, 0.6 if k < h + 1 else 0.0)
        ri = int(math.ceil(rad))
        for dx in range(-ri, ri + 1):
            for dz in range(-ri, ri + 1):
                if dx * dx + dz * dz <= rad * rad + 0.5 and (dx or dz or k >= h):
                    if r_.random() < 0.92:
                        W.set(x + dx, y + k, z + dz, 'spruce_leaves[persistent=true]', only_air=True)
    W.set(x, y + h + 1, z, 'spruce_leaves[persistent=true]', only_air=True)
    W.set(x, y + h + 2, z, 'spruce_leaves[persistent=true]', only_air=True)
    if snow:
        R = int(maxr) + 2
        for dx in range(-R, R + 1):
            for dz in range(-R, R + 1):
                tx, tz = x + dx, z + dz
                for yy in range(y + h + 3, y + 1, -1):
                    n = W.getn(tx, yy, tz)
                    if n.startswith('minecraft:spruce_leaves'):
                        if W.get(tx, yy + 1, tz) == 0 and r_.random() < 0.85:
                            W.set(tx, yy + 1, tz, f'snow[layers={r_.randint(1, 2)}]')
                        break
                    if n != 'minecraft:air':
                        break


def palm(x, y, z, r_):
    h = r_.randint(8, 12)
    a = r_.uniform(0, 2 * math.pi)
    lean = r_.uniform(2, 4)
    last = None
    pts = []
    for k in range(h + 1):
        f = k / h
        px = int(round(x + math.cos(a) * lean * f * f))
        pz = int(round(z + math.sin(a) * lean * f * f))
        py = y + k
        if last and (abs(px - last[0]) + abs(pz - last[2])) > 0:
            W.set(px, py - 1, pz, 'jungle_log[axis=y]')  # keep face-connected
        W.set(px, py, pz, 'jungle_log[axis=y]')
        last = (px, py, pz)
        pts.append(last)
    tx, ty, tz = last
    W.set(tx, ty + 1, tz, 'jungle_leaves[persistent=true]')
    for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        W.set(tx + dx, ty + 1, tz + dz, 'jungle_leaves[persistent=true]', only_air=True)
    nf = r_.randint(6, 8)
    for k in range(nf):
        fa = k * 2 * math.pi / nf + r_.uniform(-0.2, 0.2)
        L = r_.randint(4, 6)
        prof = [1, 1, 1, 0, 0, -1, -1, -2][:L + 1]
        hy = ty + 1
        for s in range(1, L + 1):
            fx = int(round(tx + math.cos(fa) * s))
            fz = int(round(tz + math.sin(fa) * s))
            fy = ty + 1 + (prof[s] if s < len(prof) else -2) + (1 if s <= 2 else 0)
            W.set(fx, fy, fz, 'jungle_leaves[persistent=true]', only_air=True)
            if s == L:
                W.set(fx, fy - 1, fz, 'jungle_leaves[persistent=true]', only_air=True)
    # coconuts (cocoa pods facing the trunk)
    for (dx, dz, face) in ((1, 0, 'west'), (-1, 0, 'east'), (0, 1, 'north'), (0, -1, 'south')):
        if r_.random() < 0.4 and W.get(tx + dx, ty - 1, tz + dz) == 0:
            W.set(tx + dx, ty - 1, tz + dz, f'cocoa[age=2,facing={face}]')


def ice_spike(x, y, z, h, r_):
    rad = h * 0.18 + 0.8
    for k in range(-2, h):
        rr = rad * (1 - max(k, 0) / h) ** 1.1
        ri = int(math.ceil(rr))
        for dx in range(-ri, ri + 1):
            for dz in range(-ri, ri + 1):
                if dx * dx + dz * dz <= rr * rr:
                    b = 'blue_ice' if dx * dx + dz * dz <= (rr * 0.45) ** 2 else 'packed_ice'
                    W.set(x + dx, y + k, z + dz, b)
    W.set(x, y + h, z, 'packed_ice')


def dead_tree(x, y, z, r_):
    h = r_.randint(4, 7)
    for k in range(h):
        W.set(x, y + k, z, 'dark_oak_log[axis=y]')
    for _ in range(r_.randint(2, 3)):
        a = r_.uniform(0, 2 * math.pi)
        hy = y + r_.randint(2, h - 1)
        L = r_.randint(2, 3)
        for s in range(1, L + 1):
            bx = int(round(x + math.cos(a) * s)); bz = int(round(z + math.sin(a) * s))
            ax = 'x' if abs(math.cos(a)) > abs(math.sin(a)) else 'z'
            W.set(bx, hy + (s // 2), bz, f'dark_oak_log[axis={ax}]')


def bush(x, y, z, r_, kind='oak'):
    leaf = {'oak': oak_leaf_pick, 'azalea': 'azalea_leaves[persistent=true]',
            'spruce': 'spruce_leaves[persistent=true]'}[kind]
    rr = r_.uniform(1.2, 2.0)
    blob(x, y + 0.6, z, rr, rr * 0.75, rr, leaf, jitter=0.4, seed=r_.randint(0, 1 << 20))


# ------------------------------------------------------------------ paths & lamps
PLANT_WORDS = ('grass', 'fern', 'flower', 'petals', 'tulip', 'poppy', 'dandelion', 'daisy', 'bluet', 'allium',
               'orchid', 'cornflower', 'lily_of', 'bush', 'snow[', 'dry_grass', 'lilac', 'peony', 'rose', 'sunflower',
               'leaf_litter', 'cactus_flower', 'mushroom')


def is_plant(n):
    n = n.replace('minecraft:', '')
    return any(w in n for w in PLANT_WORDS) and not n.startswith('grass_block')


def clear_above(x, y, z, h=3):
    for k in range(1, h + 1):
        if is_plant(W.getn(x, y + k, z)):
            W.set(x, y + k, z, 'air')


def draw_path(pts, width, mats, r_):
    for a, b in zip(pts[:-1], pts[1:]):
        L = math.dist(a, b)
        n = max(1, int(L * 2))
        for k in range(n + 1):
            px = a[0] + (b[0] - a[0]) * k / n
            pz = a[1] + (b[1] - a[1]) * k / n
            ri = int(math.ceil(width))
            for dx in range(-ri, ri + 1):
                for dz in range(-ri, ri + 1):
                    if dx * dx + dz * dz > width * width:
                        continue
                    x, z = int(round(px + dx)), int(round(pz + dz))
                    y = surf(x, z)
                    if y is None or W.get(x, y, z) not in SOILS:
                        continue
                    edge = dx * dx + dz * dz > (width - 0.8) ** 2
                    if edge and r_.random() < 0.45:
                        continue
                    W.set(x, y, z, wchoice(mats, r_.random()))
                    clear_above(x, y, z)


def lamp(x, z, r_, base='stone_brick_wall', post='spruce_fence', light='lantern[hanging=false]', h=2):
    y = surf(x, z)
    if y is None:
        return
    clear_above(x, y, z)
    W.set(x, y + 1, z, base)
    for k in range(h):
        W.set(x, y + 2 + k, z, post)
    W.set(x, y + 2 + h, z, light)


# ------------------------------------------------------------------ build: islands
print('islands...')
P = 103  # plaza level (top block y)


def center_shape(X, Z, s, t, d):
    w = np.clip((23 - d) / 6.5, 0, 1)
    return s * (1 - w) + (P + 0.5) * w


C = island(0, 0, 40, 98, 'meadow', 11, dome=6, hill=2.0, depth=1.25, shape=center_shape)

FX, FZ = -7, -103


def frost_shape(X, Z, s, t, d):
    dp = np.hypot(X - FX, Z - FZ)
    pk = Perlin(5)
    rid = 1 - np.abs(fbm(pk, X * 0.08, Z * 0.08, 3)) * 1.6
    peak = 19 * np.clip(1 - dp / 17, 0, 1) ** 1.4 * (0.75 + 0.35 * rid)
    return s + peak


Fi = island(0, -98, 27, 104, 'frost', 22, dome=5, hill=2.0, depth=1.1, shape=frost_shape)

OX, OZ = 2, 99


def desert_shape(X, Z, s, t, d):
    pk = Perlin(9)
    dune = (1 - np.abs(fbm(pk, X * 0.05 + Z * 0.02, Z * 0.05, 2))) ** 2 * 3.5
    s2 = s + dune
    do = np.hypot(X - OX, Z - OZ)
    basin = np.clip((9 - do) / 4, 0, 1)
    return s2 * (1 - basin) + (92.2 - 2) * basin


Di = island(0, 98, 26, 90, 'desert', 33, dome=4, hill=1.5, depth=1.0, shape=desert_shape)

VX, VZ = -101, 2
CRATER = 6.5


def volcano_shape(X, Z, s, t, d):
    dv = np.hypot(X - VX, Z - VZ)
    cone = 25 * np.clip(1 - dv / 22, 0, 1) ** 1.25
    rim = 25 * (1 - CRATER / 22) ** 1.25
    bowl = rim - (CRATER - dv) * 1.1 - 1
    cone = np.where(dv < CRATER, bowl, cone)
    return s + cone


Vi = island(-99, 0, 27, 99, 'volcano', 44, dome=3, hill=1.5, depth=1.15, shape=volcano_shape)

KX, KZ = 98, 0
Ki = island(98, 0, 27, 95, 'cherry', 55, dome=5, hill=2.2, depth=1.05)

# small floating rocks
rock_spots = []
tries = 0
while len(rock_spots) < 20 and tries < 2000:
    tries += 1
    a = rng.uniform(0, 2 * math.pi)
    dd = rng.uniform(45, 145)
    x, z = int(math.cos(a) * dd), int(math.sin(a) * dd)
    if abs(x) < 12 or abs(z) < 12:
        continue  # keep bridge lanes clear
    if max(abs(x), abs(z)) > 148:
        continue
    ok = True
    for isl in ISLANDS:
        if math.hypot(x - isl['cx'], z - isl['cz']) < isl['R'] * 1.45 + 9:
            ok = False
    for (rx, rz, rR, ry) in rock_spots:
        if math.hypot(x - rx, z - rz) < 16:
            ok = False
    if ok:
        rock_spots.append((x, z, rng.uniform(3, 7.5), rng.randint(78, 128)))
for k, (x, z, R, y) in enumerate(rock_spots):
    island(x, z, R, y, 'rock', 100 + k, dome=1.5, hill=0.8, depth=1.6, edge_amp=0.3)

# lava-fall catch rock under volcano's west side
LAVA_DIR = (-1, 0)

# ------------------------------------------------------------------ central plaza
print('plaza...')
pr = random.Random(5)
for x in range(-18, 19):
    for z in range(-18, 19):
        d = math.hypot(x, z)
        if d > 17.5 or surf(x, z) is None:
            continue
        y = surf(x, z)
        # flatten to P
        for yy in range(min(y, P) - 3, P + 1):
            if W.get(x, yy, z) == 0 or yy > y - 1:
                W.set(x, yy, z, 'dirt' if yy >= P - 2 else 'stone')
        for yy in range(P + 1, P + 6):
            W.set(x, yy, z, 'air')
        ix, iz = x - X0, z - Z0
        SURF[ix, iz] = P
        ang = math.atan2(z, x)
        spoke = min(abs(((ang * 8 / (2 * math.pi)) % 1) - 0.5) for _ in [0]) > 0.43  # near multiples of 45°
        if d < 9.5:
            b = 'grass_block' if pr.random() > 0.25 else 'moss_block'
        elif d < 10.5:
            b = 'polished_andesite'
        elif d < 14.5:
            if spoke and d > 11:
                b = 'calcite'
            else:
                b = wchoice([('stone_bricks', 45), ('mossy_stone_bricks', 18), ('cracked_stone_bricks', 10),
                             ('polished_andesite', 15), ('andesite', 8), ('tuff_bricks', 4)], pr.random())
        elif d < 15.5:
            b = 'polished_andesite'
        else:
            b = 'grass_block'
        W.set(x, P, z, b)
# hedge ring + lamps
for x in range(-18, 19):
    for z in range(-18, 19):
        d = math.hypot(x, z)
        if 15.5 <= d < 16.6 and abs(x) > 2 and abs(z) > 2:
            W.set(x, P + 1, z, 'flowering_azalea_leaves[persistent=true]' if pr.random() < 0.3 else 'azalea_leaves[persistent=true]')
for k in range(8):
    a = math.pi / 8 + k * math.pi / 4
    x, z = int(round(math.cos(a) * 14.2)), int(round(math.sin(a) * 14.2))
    lamp(x, z, pr)
# benches facing the tree (stairs) in four diagonal-free spots along the ring
for (bx, bz, face, axis) in ((-7, 12, 'south', 'x'), (7, 12, 'south', 'x'), (-7, -12, 'north', 'x'), (7, -12, 'north', 'x'),
                             (12, -7, 'east', 'z'), (12, 7, 'east', 'z'), (-12, -7, 'west', 'z'), (-12, 7, 'west', 'z')):
    for o in (-1, 0, 1):
        x, z = (bx + o, bz) if axis == 'x' else (bx, bz + o)
        W.set(x, P + 1, z, f'spruce_stairs[facing={face},half=bottom,shape=straight]')
    # armrests
    for o in (-2, 2):
        x, z = (bx + o, bz) if axis == 'x' else (bx, bz + o)
        W.set(x, P + 1, z, f'spruce_trapdoor[facing={face},half=bottom,open=true]' if False else 'spruce_slab[type=bottom]')

# ------------------------------------------------------------------ central pond + waterfall
print('pond & waterfall...')
PX, PZ = -21, 19
WL = None
for x in range(PX - 7, PX + 8):
    for z in range(PZ - 7, PZ + 8):
        y = surf(x, z)
        if y is not None:
            WL = y if WL is None else min(WL, y)
WL = WL - 1
pondp = Perlin(3)
pond_cells = set()
for x in range(PX - 8, PX + 9):
    for z in range(PZ - 8, PZ + 9):
        d = math.hypot(x - PX, z - PZ)
        rr = 5.5 + 1.8 * pondp(x * 0.2, z * 0.2)
        y = surf(x, z)
        if y is None:
            continue
        if d < rr:
            depth = 2 if d < rr - 1.5 else 1
            for yy in range(WL - depth + 1, y + 4):
                W.set(x, yy, z, 'air')
            W.set(x, WL - depth, z, 'clay' if pr.random() < 0.5 else 'gravel')
            for yy in range(WL - depth + 1, WL + 1):
                W.set(x, yy, z, 'water')
            pond_cells.add((x, z))
            SURF[x - X0, z - Z0] = WL - depth
        elif d < rr + 1.3:
            for yy in range(WL + 1, y + 1):
                W.set(x, yy, z, 'air')
            for yy in range(y + 1, y + 4):
                if is_plant(W.getn(x, yy, z)):
                    W.set(x, yy, z, 'air')
            W.set(x, WL, z, wchoice([('grass_block', 50), ('sand', 15), ('gravel', 10), ('moss_block', 15), ('mud', 10)]))
            SURF[x - X0, z - Z0] = WL
# lily pads and sugar cane
for (x, z) in pond_cells:
    if pr.random() < 0.12:
        W.set(x, WL + 1, z, 'lily_pad')
for x in range(PX - 9, PX + 10):
    for z in range(PZ - 9, PZ + 10):
        y = surf(x, z)
        if y is None or (x, z) in pond_cells:
            continue
        if W.getn(x, y, z) in ('minecraft:grass_block', 'minecraft:sand') and pr.random() < 0.25:
            if any((x + dx, z + dz) in pond_cells for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1))) and y == WL:
                for k in range(pr.randint(1, 3)):
                    W.set(x, y + 1 + k, z, 'sugar_cane')

# stream to the SW rim then waterfall
cells = []
x, z = PX, PZ
dx, dz = -1, 1
toggle = 0
while surf(x, z) is not None:
    cells.append((x, z))
    if toggle % 3 < 2:
        x += dx
    else:
        z += dz
    toggle += 1
    if len(cells) > 80:
        break
fall_cells = []
wl = WL
stream_cells = []
for (x, z) in cells:
    for (ox, oz) in ((0, 0), (0, 1)):
        cx, cz = x + ox, z + oz
        y = surf(cx, cz)
        if y is None:
            fall_cells.append((cx, cz))
            continue
        if (cx, cz) in pond_cells:
            continue
        wl = min(wl, y - 1)
        for yy in range(wl + 1, y + 4):
            W.set(cx, yy, cz, 'air')
        W.set(cx, wl - 1, cz, 'gravel' if pr.random() < 0.6 else 'stone')
        W.set(cx, wl, cz, 'water')
        stream_cells.append((cx, cz, wl))
        SURF[cx - X0, cz - Z0] = wl - 1
        for (bx, bz) in ((cx + 1, cz), (cx - 1, cz), (cx, cz + 1), (cx, cz - 1)):
            by = surf(bx, bz)
            if by is not None and by > wl + 1 and (bx, bz) not in pond_cells:
                pass
# make stream banks: ensure channel walls exist (solid) next to the water
for (cx, cz, wl_) in stream_cells:
    for (bx, bz) in ((cx + 1, cz), (cx - 1, cz), (cx, cz + 1), (cx, cz - 1)):
        if W.get(bx, wl_, bz) == 0 and surf(bx, bz) is not None and not any(
                (bx == sx and bz == sz) for sx, sz, _ in stream_cells):
            W.set(bx, wl_, bz, 'mossy_cobblestone')
# waterfall columns
fall_cells = list(dict.fromkeys(fall_cells))
WF_BOTTOM = 49
fall_info = []
for (fx, fz) in fall_cells:
    # level from adjacent stream
    lvl = min([w for (sx, sz, w) in stream_cells if abs(sx - fx) + abs(sz - fz) == 1] or [wl])
    W.set(fx, lvl, fz, 'water[level=1]')
    y = lvl - 1
    while y > WF_BOTTOM and W.get(fx, y, fz) == 0:
        W.set(fx, y, fz, 'water[level=8]')
        y -= 1
    fall_info.append((fx, fz, y))

# ------------------------------------------------------------------ volcano: lava lake & lavafall
print('volcano...')
vr = random.Random(9)
crater_top = None
for x in range(VX - 8, VX + 9):
    for z in range(VZ - 8, VZ + 9):
        d = math.hypot(x - VX, z - VZ)
        y = surf(x, z)
        if y is not None and CRATER - 0.5 < d < CRATER + 1.5:
            crater_top = y if crater_top is None else min(crater_top, y)
LV = crater_top - 2
for x in range(VX - 8, VX + 9):
    for z in range(VZ - 8, VZ + 9):
        d = math.hypot(x - VX, z - VZ)
        y = surf(x, z)
        if y is None:
            continue
        if d < CRATER + 1:
            for yy in range(y + 1, LV + 1):
                W.set(x, yy, z, 'lava')
            if y >= LV:
                for yy in range(LV, y + 1):
                    W.set(x, yy, z, 'lava' if d < CRATER - 0.5 else 'magma_block')
        elif d < CRATER + 3.5 and vr.random() < 0.55:
            W.set(x, y, z, 'magma_block')
# lava river: from crater rim to the west (away from the bridge), stepping down
lx, lz = VX - int(CRATER), VZ
lvl = LV
lava_cells = []
while True:
    y = surf(lx, lz)
    if y is None:
        break
    lvl = min(lvl, y)
    for yy in range(lvl, y + 3):
        W.set(lx, yy, lz, 'air')
    W.set(lx, lvl, lz, 'lava')
    W.set(lx, lvl - 1, lz, 'magma_block')
    for oz in (-1, 1):
        if W.get(lx, lvl, lz + oz) == 0:
            W.set(lx, lvl, lz + oz, 'blackstone')
        if vr.random() < 0.6:
            sy = surf(lx, lz + oz)
            if sy is not None:
                W.set(lx, sy, lz + oz, 'magma_block')
    lava_cells.append((lx, lz, lvl))
    lx -= 1
    if vr.random() < 0.3:
        lz += vr.choice((-1, 1))
# lavafall
lastx, lastz, lastlvl = lava_cells[-1]
W.set(lx, lastlvl, lz, 'lava[level=2]')
y = lastlvl - 1
fall_top = y
LAVA_ROCK_Y = 66
while y > LAVA_ROCK_Y + 2:
    W.set(lx, y, lz, 'lava[level=8]')
    y -= 1
lava_fall_xz = (lx, lz)
# obsidian/basalt catch rock with a lava pool
island(lx, lz, 6, LAVA_ROCK_Y, 'volcano', 777, dome=1, hill=0.5, depth=2.2, edge_amp=0.25)
ry = surf(lx, lz)
for x in range(lx - 3, lx + 4):
    for z in range(lz - 3, lz + 4):
        if math.hypot(x - lx, z - lz) < 2.4 and surf(x, z) is not None:
            W.set(x, surf(x, z), z, 'lava')
            W.set(x, surf(x, z) - 1, z, 'magma_block')
        elif math.hypot(x - lx, z - lz) < 3.6 and surf(x, z) is not None:
            W.set(x, surf(x, z), z, 'obsidian' if vr.random() < 0.5 else 'crying_obsidian')
for yy in range(ry + 1, y + 3):
    W.set(lx, yy, lz, 'lava[level=8]')

# basalt pillars & obsidian shards on the volcano
for _ in range(14):
    a = vr.uniform(0, 2 * math.pi); d = vr.uniform(10, 24)
    x, z = int(VX + math.cos(a) * d), int(VZ + math.sin(a) * d)
    if abs(z - VZ) < 4 and x > VX:
        continue
    y = surf(x, z)
    if y is None:
        continue
    h = vr.randint(2, 7)
    for k in range(1, h + 1):
        W.set(x, y + k, z, 'basalt[axis=y]' if vr.random() < 0.8 else 'polished_basalt[axis=y]')
    if vr.random() < 0.4:
        W.set(x + 1, y + 1, z, 'basalt[axis=y]')
for _ in range(6):
    a = vr.uniform(0, 2 * math.pi); d = vr.uniform(12, 22)
    x, z = int(VX + math.cos(a) * d), int(VZ + math.sin(a) * d)
    if abs(z - VZ) < 4 and x > VX:
        continue
    y = surf(x, z)
    if y is not None:
        dead_tree(x, y + 1, z, vr)

# ------------------------------------------------------------------ desert: oasis, palms, ruins
print('oasis...')
dr = random.Random(12)
OWL = 90
for x in range(OX - 10, OX + 11):
    for z in range(OZ - 10, OZ + 11):
        d = math.hypot(x - OX, z - OZ)
        y = surf(x, z)
        if y is None:
            continue
        rr = 6 + 1.2 * pondp(x * 0.25 + 50, z * 0.25)
        if d < rr:
            dep = 2 if d < rr - 1.5 else 1
            for yy in range(OWL - dep + 1, y + 4):
                W.set(x, yy, z, 'air')
            W.set(x, OWL - dep, z, 'sand')
            for yy in range(OWL - dep + 1, OWL + 1):
                W.set(x, yy, z, 'water')
            SURF[x - X0, z - Z0] = OWL - dep
            if dr.random() < 0.1:
                W.set(x, OWL + 1, z, 'lily_pad')
        elif d < rr + 2.5:
            for yy in range(OWL + 1, y + 1):
                W.set(x, yy, z, 'air')
            W.set(x, OWL, z, 'grass_block' if dr.random() < 0.7 else 'sand')
            SURF[x - X0, z - Z0] = OWL
            if dr.random() < 0.3 and d < rr + 1:
                for k in range(dr.randint(1, 3)):
                    W.set(x, OWL + 1 + k, z, 'sugar_cane')
for k in range(7):
    a = k * 2 * math.pi / 7 + dr.uniform(-0.3, 0.3)
    d = dr.uniform(8.5, 11)
    x, z = int(OX + math.cos(a) * d), int(OZ + math.sin(a) * d)
    y = surf(x, z)
    if y is not None:
        palm(x, y + 1, z, dr)
# ruins: broken colonnade in a half circle on the far (south) side
for k in range(9):
    a = math.pi * 0.15 + k * math.pi * 0.7 / 8
    x, z = int(round(OX + math.cos(a) * 17)), int(round(OZ + math.sin(a) * 17))
    y = surf(x, z)
    if y is None:
        continue
    h = dr.choice([1, 2, 3, 5, 6, 6, 7])
    W.set(x, y + 1, z, 'cut_sandstone')
    for kk in range(2, h + 1):
        W.set(x, y + kk, z, 'smooth_sandstone' if kk < h else 'chiseled_sandstone')
    if h >= 6:
        W.set(x, y + h + 1, z, 'sandstone_slab[type=bottom]')
    elif dr.random() < 0.6:
        fx, fz = x + dr.choice((-1, 1)), z + dr.choice((-1, 1))
        fy = surf(fx, fz)
        if fy is not None:
            W.set(fx, fy + 1, fz, dr.choice(['sandstone_slab[type=bottom]', 'smooth_sandstone',
                                              'sandstone_stairs[facing=east,half=bottom,shape=straight]']))
# a lintel across the two tallest neighbours
cols_ = []
for k in (3, 4, 5):
    a = math.pi * 0.15 + k * math.pi * 0.7 / 8
    cols_.append((int(round(OX + math.cos(a) * 17)), int(round(OZ + math.sin(a) * 17))))
ys_ = [surf(x, z) for x, z in cols_]
if all(v is not None for v in ys_):
    top_ = max(ys_) + 7
    for (x, z) in cols_:
        for yy in range(surf(x, z) + 1, top_):
            W.set(x, yy, z, 'smooth_sandstone' if yy > surf(x, z) + 1 else 'cut_sandstone')
        W.set(x, top_, z, 'chiseled_sandstone')
    (ax_, az_), (bx_, bz_) = cols_[0], cols_[-1]
    n = max(abs(bx_ - ax_), abs(bz_ - az_))
    for s in range(n + 1):
        W.set(round(ax_ + (bx_ - ax_) * s / n), top_ + 1, round(az_ + (bz_ - az_) * s / n), 'cut_sandstone')
    W.set(cols_[1][0], top_ + 2, cols_[1][1], 'sandstone_slab[type=bottom]')

# ------------------------------------------------------------------ frost: spruces, spikes, frozen pond, peak beacon
print('frost...')
fr = random.Random(21)
# frozen pond on the east side
FPX, FPZ = 12, -92
for x in range(FPX - 6, FPX + 7):
    for z in range(FPZ - 6, FPZ + 7):
        d = math.hypot(x - FPX, z - FPZ)
        y = surf(x, z)
        if y is None:
            continue
        rr = 4.5 + pondp(x * 0.3, z * 0.3 + 9)
        if d < rr:
            fl = None
        if d < rr:
            lvl = 106
            for yy in range(lvl + 1, y + 4):
                W.set(x, yy, z, 'air')
            for yy in range(lvl - 1, lvl + 1):
                W.set(x, yy, z, 'water')
            W.set(x, lvl, z, 'ice' if fr.random() < 0.85 else 'packed_ice')
            W.set(x, lvl - 2, z, 'gravel')
            SURF[x - X0, z - Z0] = lvl
        elif d < rr + 1.5:
            for yy in range(107, y + 1):
                W.set(x, yy, z, 'air')
            if y < 106:
                for yy in range(y, 107):
                    W.set(x, yy, z, 'snow_block')
            W.set(x, 106, z, 'snow_block')
            SURF[x - X0, z - Z0] = 106
for _ in range(5):
    a = fr.uniform(0, 2 * math.pi); d = fr.uniform(14, 22)
    x, z = int(math.cos(a) * d), int(-98 + math.sin(a) * d)
    if abs(x) < 5 and z > -98:
        continue
    y = surf(x, z)
    if y is not None and math.hypot(x - FPX, z - FPZ) > 8:
        ice_spike(x, y + 1, z, fr.randint(6, 13), fr)
placed = []
for _ in range(400):
    if len(placed) >= 22:
        break
    a = fr.uniform(0, 2 * math.pi); d = fr.uniform(4, 24)
    x, z = int(math.cos(a) * d), int(-98 + math.sin(a) * d)
    if abs(x) < 4 and z > -110:
        continue
    y = surf(x, z)
    if y is None or W.getn(x, y, z) != 'minecraft:snow_block' or W.get(x, y + 1, z) != 0:
        continue
    if any(math.hypot(x - px, z - pz) < 5 for px, pz in placed) or math.hypot(x - FPX, z - FPZ) < 8:
        continue
    placed.append((x, z))
    spruce(x, y + 1, z, fr.randint(7, 13), fr)
# summit: small stone cairn with a soul lantern
sy = max((surf(x, z) or 0, x, z) for x in range(FX - 4, FX + 5) for z in range(FZ - 4, FZ + 5))
_, sx, sz = sy
sy = surf(sx, sz)
W.set(sx, sy + 1, sz, 'cobblestone_wall')
W.set(sx, sy + 2, sz, 'spruce_fence')
W.set(sx, sy + 3, sz, 'soul_lantern[hanging=false]')

# ------------------------------------------------------------------ cherry: trees, pavilion, pond
print('cherry...')
cr = random.Random(31)
# pavilion on the far east side
GX, GZ = 108, 2
gy = surf(GX, GZ)
for x in range(GX - 5, GX + 6):
    for z in range(GZ - 5, GZ + 6):
        y = surf(x, z)
        if y is None:
            continue
        for yy in range(min(y, gy) - 2, gy + 1):
            W.set(x, yy, z, 'stone' if yy < gy else 'grass_block')
        for yy in range(gy + 1, gy + 12):
            W.set(x, yy, z, 'air')
        SURF[x - X0, z - Z0] = gy
fy = gy + 1
for x in range(GX - 4, GX + 5):
    for z in range(GZ - 4, GZ + 5):
        border = max(abs(x - GX), abs(z - GZ)) == 4
        W.set(x, fy, z, 'dark_oak_slab[type=bottom]' if border else 'cherry_slab[type=bottom]')
W.set(GX - 5, fy, GZ, 'cherry_slab[type=bottom]')
for (dx, dz) in ((-3, -3), (3, -3), (-3, 3), (3, 3)):
    for k in range(1, 5):
        W.set(GX + dx, fy + k - 1 if k == 1 else fy + k - 1, GZ + dz, 'stripped_cherry_log[axis=y]')
for x in range(GX - 3, GX + 4):
    for z in range(GZ - 3, GZ + 4):
        if max(abs(x - GX), abs(z - GZ)) == 3 and abs(x - GX) != 3 or abs(z - GZ) != 3:
            pass
# railings (open on west entrance)
for s in range(-2, 3):
    W.set(GX + 3, fy + 1, GZ + s, 'cherry_fence')
    W.set(GX + s, fy + 1, GZ - 3, 'cherry_fence')
    W.set(GX + s, fy + 1, GZ + 3, 'cherry_fence')
for s in (-2, 2):
    W.set(GX - 3, fy + 1, GZ + s, 'cherry_fence')
# roof
ry0 = fy + 4
for layer in range(4):
    half = 5 - layer
    yy = ry0 + layer
    for x in range(GX - half, GX + half + 1):
        for z in range(GZ - half, GZ + half + 1):
            ex, ez = abs(x - GX) == half, abs(z - GZ) == half
            if ex and ez:
                W.set(x, yy, z, 'deepslate_tile_slab[type=bottom]' if layer == 0 else 'deepslate_tiles')
            elif ex:
                W.set(x, yy, z, f"deepslate_tile_stairs[facing={'west' if x > GX else 'east'},half=bottom,shape=straight]")
            elif ez:
                W.set(x, yy, z, f"deepslate_tile_stairs[facing={'north' if z > GZ else 'south'},half=bottom,shape=straight]")
            elif layer == 3 or max(abs(x - GX), abs(z - GZ)) == half - 1:
                W.set(x, yy, z, 'deepslate_tiles')
# upturned corner tips
for (dx, dz) in ((-6, -6), (6, -6), (-6, 6), (6, 6)):
    W.set(GX + dx, ry0, GZ + dz, 'deepslate_tile_wall')
W.set(GX, ry0 + 4, GZ, 'deepslate_tile_slab[type=bottom]')
W.set(GX, ry0 - 1, GZ, 'iron_chain[axis=y]')
W.set(GX, ry0 - 2, GZ, 'lantern[hanging=true]')
for (dx, dz) in ((-5, -5), (5, -5), (-5, 5), (5, 5)):
    W.set(GX + dx, ry0 - 1, GZ + dz, 'lantern[hanging=true]')
# cherry pond (koi-like) on north side
CPX, CPZ = 96, -12
for x in range(CPX - 6, CPX + 7):
    for z in range(CPZ - 6, CPZ + 7):
        d = math.hypot(x - CPX, z - CPZ)
        y = surf(x, z)
        if y is None:
            continue
        rr = 4 + pondp(x * 0.3 + 20, z * 0.3)
        lvl = 98
        if d < rr:
            for yy in range(lvl + 1, y + 4):
                W.set(x, yy, z, 'air')
            W.set(x, lvl - 2, z, 'clay')
            W.set(x, lvl - 1, z, 'water'); W.set(x, lvl, z, 'water')
            SURF[x - X0, z - Z0] = lvl - 2
            if cr.random() < 0.15:
                W.set(x, lvl + 1, z, 'lily_pad')
        elif d < rr + 1.4:
            for yy in range(lvl + 1, y + 1):
                W.set(x, yy, z, 'air')
            for yy in range(min(y, lvl) - 1, lvl):
                W.set(x, yy, z, 'stone')
            W.set(x, lvl, z, 'mossy_cobblestone' if cr.random() < 0.4 else 'grass_block')
            SURF[x - X0, z - Z0] = lvl
# stone lanterns around pond
for (x, z) in ((CPX + 6, CPZ + 1), (CPX - 6, CPZ - 1), (CPX + 1, CPZ + 6)):
    y = surf(x, z)
    if y is not None:
        W.set(x, y + 1, z, 'stone_brick_wall')
        W.set(x, y + 2, z, 'lantern[hanging=false]')
        W.set(x, y + 3, z, 'stone_brick_slab[type=bottom]')
cplaced = []
for _ in range(500):
    if len(cplaced) >= 6:
        break
    a = cr.uniform(0, 2 * math.pi); d = cr.uniform(5, 24)
    x, z = int(KX + math.cos(a) * d), int(KZ + math.sin(a) * d)
    if abs(z) < 4 and x < GX - 6:
        continue
    if math.hypot(x - GX, z - GZ) < 9 or math.hypot(x - CPX, z - CPZ) < 8:
        continue
    y = surf(x, z)
    if y is None or W.getn(x, y, z) != 'minecraft:grass_block':
        continue
    if any(math.hypot(x - px, z - pz) < 11 for px, pz in cplaced):
        continue
    cplaced.append((x, z))
    cherry_tree(x, y + 1, z, cr, size=cr.uniform(0.9, 1.25))

# ------------------------------------------------------------------ central tree & meadow trees
print('giant tree...')
giant_tree(0, P + 1, 0, 1234)
mr = random.Random(41)
mplaced = []
for _ in range(600):
    if len(mplaced) >= 9:
        break
    a = mr.uniform(0, 2 * math.pi); d = mr.uniform(22, 36)
    x, z = int(math.cos(a) * d), int(math.sin(a) * d)
    if abs(x) < 5 or abs(z) < 5:
        continue
    if math.hypot(x - PX, z - PZ) < 11:
        continue
    y = surf(x, z)
    if y is None or W.getn(x, y, z) != 'minecraft:grass_block':
        continue
    if any(math.hypot(x - px, z - pz) < 9 for px, pz in mplaced):
        continue
    mplaced.append((x, z))
    if mr.random() < 0.5:
        # small oak/azalea tree
        h = mr.randint(4, 6)
        for k in range(1, h + 1):
            W.set(x, y + k, z, 'oak_log[axis=y]')
        blob(x, y + h + 1, z, 3.2, 2.4, 3.2, oak_leaf_pick, jitter=0.35, seed=mr.randint(0, 1 << 20))
    else:
        h = mr.randint(5, 7)
        for k in range(1, h + 1):
            W.set(x, y + k, z, 'birch_log[axis=y]')
        blob(x, y + h, z, 2.4, 3.0, 2.4, 'birch_leaves[persistent=true]', jitter=0.3, seed=mr.randint(0, 1 << 20))

# small trees/bushes on the rocks
for k, (x, z, R, y) in enumerate(rock_spots):
    sy = surf(x, z)
    if sy is None:
        continue
    rr_ = random.Random(500 + k)
    if R > 5.5 and rr_.random() < 0.6:
        h = rr_.randint(3, 5)
        for kk in range(1, h + 1):
            W.set(x, sy + kk, z, 'oak_log[axis=y]')
        blob(x, sy + h + 1, z, 2.6, 2.0, 2.6, oak_leaf_pick, jitter=0.35, seed=k)
    elif rr_.random() < 0.5:
        # amethyst geode crown
        for _ in range(6):
            ax_, az_ = x + rr_.randint(-2, 2), z + rr_.randint(-2, 2)
            ay = surf(ax_, az_)
            if ay is None:
                continue
            W.set(ax_, ay, az_, 'amethyst_block')
            W.set(ax_, ay + 1, az_, rr_.choice(['amethyst_cluster[facing=up]', 'large_amethyst_bud[facing=up]',
                                                'medium_amethyst_bud[facing=up]']))

# ------------------------------------------------------------------ paths
print('paths...')
pth = random.Random(61)
MEADOW_PATH = [('dirt_path', 60), ('coarse_dirt', 22), ('gravel', 10), ('rooted_dirt', 8)]


def edge_along(cx, cz, dx, dz, start):
    k = start
    last = None
    while True:
        x, z = cx + dx * k, cz + dz * k
        if surf(x, z) is None:
            return last
        last = k
        k += 1


eN = edge_along(0, 0, 0, -1, 0)
eS = edge_along(0, 0, 0, 1, 0)
eE = edge_along(0, 0, 1, 0, 0)
eW = edge_along(0, 0, -1, 0, 0)
draw_path([(0, -16), (0, -(eN - 2))], 1.7, MEADOW_PATH, pth)
draw_path([(0, 16), (0, eS - 2)], 1.7, MEADOW_PATH, pth)
draw_path([(16, 0), (eE - 2, 0)], 1.7, MEADOW_PATH, pth)
draw_path([(-16, 0), (-(eW - 2), 0)], 1.7, MEADOW_PATH, pth)
# satellites: from inner edge toward their centres
fN = edge_along(0, -98, 0, 1, 0)       # frost: south edge
dS = edge_along(0, 98, 0, -1, 0)       # desert: north edge
kE = edge_along(98, 0, -1, 0, 0)       # cherry: west edge
vW = edge_along(-99, 0, 1, 0, 0)       # volcano: east edge
draw_path([(0, -98 + fN - 2), (0, -100), (6, -96), (FPX - 4, FPZ)], 1.5,
          [('gravel', 45), ('snow_block', 25), ('cobblestone', 15), ('packed_ice', 15)], pth)
draw_path([(0, 98 - dS + 2), (0, OZ - 10)], 1.5, [('smooth_sandstone', 35), ('sand', 30), ('sandstone', 25), ('cut_sandstone', 10)], pth)
draw_path([(98 - kE + 2, 0), (GX - 6, 0)], 1.4, MEADOW_PATH, pth)
draw_path([(-99 + vW - 2, 0), (VX + 9, 1)], 1.5, [('gravel', 40), ('tuff', 25), ('cobbled_deepslate', 20), ('blackstone', 15)], pth)

# ------------------------------------------------------------------ vegetation scatter
print('vegetation...')
vg = random.Random(71)
fl = Perlin(123)
MEADOW_FLOWERS = ['dandelion', 'poppy', 'cornflower', 'oxeye_daisy', 'azure_bluet', 'allium', 'blue_orchid']
CHERRY_FLOWERS = ['pink_tulip', 'white_tulip', 'allium', 'lily_of_the_valley', 'oxeye_daisy']
DIRS = ['north', 'south', 'east', 'west']
for ix in range(SIZE):
    for iz in range(SIZE):
        y = SURF[ix, iz]
        if y <= -999:
            continue
        th = THEME[ix, iz]
        x, z = ix + X0, iz + Z0
        if W.get(x, y + 1, z) != 0:
            continue
        b = W.get(x, y, z)
        r = vg.random()
        patch = fl(x * 0.09, z * 0.09)
        if th in (1, 6) and b == I['grass_block']:
            if math.hypot(x, z) < 17.5:
                if r < 0.18 and math.hypot(x, z) < 9.5:
                    W.set(x, y + 1, z, 'short_grass')
                continue
            if r < 0.30:
                W.set(x, y + 1, z, 'short_grass')
            elif r < 0.36:
                W.set(x, y + 1, z, 'tall_grass[half=lower]'); W.set(x, y + 2, z, 'tall_grass[half=upper]')
            elif r < 0.36 + 0.10 * (patch > 0.15):
                W.set(x, y + 1, z, MEADOW_FLOWERS[int((patch * 7 + 7) * 3) % len(MEADOW_FLOWERS)])
            elif r < 0.50 and patch < -0.2:
                W.set(x, y + 1, z, f'wildflowers[flower_amount={vg.randint(1, 4)},facing={vg.choice(DIRS)}]')
            elif r < 0.515:
                dp = vg.choice(['lilac', 'peony', 'rose_bush'])
                W.set(x, y + 1, z, f'{dp}[half=lower]'); W.set(x, y + 2, z, f'{dp}[half=upper]')
            elif r < 0.525:
                W.set(x, y + 1, z, 'firefly_bush')
            elif r < 0.535:
                W.set(x, y + 1, z, 'bush')
            elif r < 0.545 and th == 1:
                bush(x, y + 1, z, vg, 'oak')
            elif r < 0.56:
                W.set(x, y + 1, z, f'leaf_litter[segment_amount={vg.randint(1, 4)},facing={vg.choice(DIRS)}]')
        elif th == 2 and b == I['grass_block']:
            if r < 0.22:
                W.set(x, y + 1, z, 'short_grass')
            elif r < 0.32:
                W.set(x, y + 1, z, f'pink_petals[flower_amount={vg.randint(1, 4)},facing={vg.choice(DIRS)}]')
            elif r < 0.37:
                W.set(x, y + 1, z, vg.choice(CHERRY_FLOWERS))
            elif r < 0.39:
                W.set(x, y + 1, z, 'tall_grass[half=lower]'); W.set(x, y + 2, z, 'tall_grass[half=upper]')
            elif r < 0.395:
                bush(x, y + 1, z, vg, 'azalea')
        elif th == 3 and b == I['snow_block']:
            if r < 0.35:
                W.set(x, y + 1, z, f'snow[layers={vg.randint(1, 3)}]')
            elif r < 0.37:
                W.set(x, y + 1, z, 'sweet_berry_bush[age=3]') if False else None
        elif th == 4 and b == I['sand']:
            if r < 0.03:
                W.set(x, y + 1, z, 'dead_bush')
            elif r < 0.08:
                W.set(x, y + 1, z, 'short_dry_grass')
            elif r < 0.10:
                W.set(x, y + 1, z, 'tall_dry_grass')
            elif r < 0.108 and math.hypot(x - OX, z - OZ) > 12:
                h = vg.randint(1, 3)
                ok = all(W.get(x + dx, y + 1 + k, z + dz) == 0 for k in range(h) for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                if ok:
                    for k in range(h):
                        W.set(x, y + 1 + k, z, 'cactus')
                    if vg.random() < 0.6:
                        W.set(x, y + 1 + h, z, 'cactus_flower')
        elif th == 4 and b == I['grass_block']:
            if r < 0.4:
                W.set(x, y + 1, z, 'short_grass')
            elif r < 0.5:
                W.set(x, y + 1, z, 'fern')
        elif th == 5 and b in (I['coarse_dirt'], I['gravel']):
            if r < 0.05:
                W.set(x, y + 1, z, 'dead_bush')

# ------------------------------------------------------------------ bridges & arches
print('bridges...')
br = random.Random(81)
LABELS = []


def bridge(ax, az, bx, bz, wood='spruce', light='lantern[hanging=false]', sag_k=1.0):
    """Axis-aligned rope bridge from (ax,az) to (bx,bz); ends on land."""
    along_x = az == bz
    L = abs(bx - ax) if along_x else abs(bz - az)
    sgn = 1 if (bx > ax if along_x else bz > az) else -1
    sa = surf(ax, az) + 1
    sb = surf(bx, bz) + 1
    sag = (2.0 + L / 22) * sag_k
    axis = 'x' if along_x else 'z'
    perp = 'z' if along_x else 'x'
    for u in range(L + 1):
        t = u / L
        s = sa + (sb - sa) * t - sag * math.sin(math.pi * t)
        k = math.floor(s); f = s - k
        if f < 0.25:
            ytop, half = k - 1, False
        elif f < 0.75:
            ytop, half = k, True
        else:
            ytop, half = k, False
        walk = ytop + (0.5 if half else 1.0)
        for v in range(-2, 3):
            x = ax + sgn * u if along_x else ax + v
            z = az + v if along_x else az + sgn * u
            # clear headroom
            for yy in range(int(math.floor(walk)), int(math.floor(walk)) + 4):
                if yy > ytop:
                    W.set(x, yy, z, 'air')
            if abs(v) <= 1:
                if half:
                    W.set(x, ytop, z, f'{wood}_slab[type=bottom]')
                else:
                    W.set(x, ytop, z, f'{wood}_planks' if br.random() > 0.08 else 'dark_oak_planks')
            else:
                if half:
                    W.set(x, ytop, z, f'{wood}_slab[type=bottom]')
                else:
                    W.set(x, ytop, z, f'stripped_{wood}_log[axis={axis}]')
                # posts / rope
                rope_y = int(math.floor(walk)) + 1
                if u % 4 == 0:
                    W.set(x, rope_y - 1, z, f'{wood}_fence')
                    W.set(x, rope_y, z, f'{wood}_fence')
                    if u % 8 == 0 and 0 < u < L:
                        W.set(x, rope_y + 1, z, light)
                else:
                    W.set(x, rope_y, z, f'iron_chain[axis={axis}]')
            # support beams under open spans
            if u % 4 == 2 and surf(x, z) is None:
                W.set(x, ytop - 1 if not half else ytop - 1, z, f'{wood}_log[axis={perp}]')
        # hanging lantern under deck center every 12
        cx_ = ax + sgn * u if along_x else ax
        cz_ = az if along_x else az + sgn * u
        if u % 12 == 6 and surf(cx_, cz_) is None:
            W.set(cx_, ytop - 1, cz_, 'iron_chain[axis=y]')
            W.set(cx_, ytop - 2, cz_, 'lantern[hanging=true]')
        # SURF update for decks over land
        for v in range(-2, 3):
            x = ax + sgn * u if along_x else ax + v
            z = az + v if along_x else az + sgn * u
            if surf(x, z) is not None:
                SURF[x - X0, z - Z0] = ytop


def arch(x, z, along_x, style, label=None, label_side=0):
    y = surf(x, z) + 1
    post, beam, cap, light = style
    for v in (-3, 3):
        px, pz = (x, z + v) if along_x else (x + v, z)
        g = surf(px, pz)
        gy = (g + 1) if g is not None else y - 6
        for yy in range(min(gy, y), y + 5):
            W.set(px, yy, pz, post if callable(post) is False else post())
        W.set(px, y + 5, pz, cap)
    for v in range(-4, 5):
        px, pz = (x, z + v) if along_x else (x + v, z)
        W.set(px, y + 5, pz, beam)
    for v in (-4, 4):
        px, pz = (x, z + v) if along_x else (x + v, z)
        W.set(px, y + 4, pz, 'air')
    W.set(x, y + 6, z, cap)
    W.set(x, y + 4, z, light)
    if label:
        LABELS.append((x + 0.5, y + 8.2, z + 0.5, label))


STY_STONE = ('stone_bricks', 'stone_bricks', 'chiseled_stone_bricks', 'lantern[hanging=true]')
STY_FROST = ('spruce_log[axis=y]', 'stripped_spruce_log[axis=x]', 'snow_block', 'soul_lantern[hanging=true]')
STY_FROSTZ = ('spruce_log[axis=y]', 'stripped_spruce_log[axis=x]', 'snow_block', 'soul_lantern[hanging=true]')
STY_SAND = ('cut_sandstone', 'smooth_sandstone', 'chiseled_sandstone', 'lantern[hanging=true]')
STY_CHERRY = ('stripped_cherry_log[axis=y]', 'dark_oak_planks', 'cherry_planks', 'lantern[hanging=true]')
STY_VOLC = ('polished_blackstone_bricks', 'polished_blackstone_bricks', 'gilded_blackstone', 'lantern[hanging=true]')

# North (frost): central edge -> frost south edge
nA = -(eN - 3); nB = -98 + fN - 3
bridge(0, nA, 0, nB, wood='spruce', light='soul_lantern[hanging=false]')
# South (desert)
sA = eS - 3; sB = 98 - dS + 3
bridge(0, sA, 0, sB, wood='birch')
# East (cherry)
eA = eE - 3; eB = 98 - kE + 3
bridge(eA, 0, eB, 0, wood='cherry')
# West (volcano)
wA = -(eW - 3); wB = -99 + vW - 3
bridge(wA, 0, wB, 0, wood='dark_oak', sag_k=0.9)

U = '\\u'
arch(0, nA + 1, False, STY_STONE, 'N')
arch(0, sA - 1, False, STY_STONE, 'S')
arch(eA - 1, 0, True, STY_STONE, 'E')
arch(wA + 1, 0, True, STY_STONE, 'W')
arch(0, nB - 1, False, ('spruce_log[axis=y]', 'stripped_spruce_log[axis=x]', 'snow_block', 'soul_lantern[hanging=true]'))
arch(0, sB + 1, False, STY_SAND)
arch(eB + 1, 0, True, ('stripped_cherry_log[axis=y]', 'dark_oak_planks', 'cherry_planks', 'lantern[hanging=true]'))
arch(wB - 1, 0, True, STY_VOLC)

# lamps along central paths
for k in range(20, 40, 7):
    for (x, z) in ((3, k), (-3, -k), (k, -3), (-k, 3)):
        if surf(x, z) is not None and abs(x) < 39 and abs(z) < 39:
            lamp(x, z, br)
# lamps on satellites
for (x, z) in ((3, -98 + fN - 8), (-3, -98 + fN - 14)):
    lamp(x, z, br, base='cobblestone_wall', light='soul_lantern[hanging=false]')
for (x, z) in ((3, 98 - dS + 8), (-3, 98 - dS + 14)):
    lamp(x, z, br, base='sandstone_wall')
for (x, z) in ((98 - kE + 8, 3), (98 - kE + 14, -3)):
    lamp(x, z, br, base='stone_brick_wall', post='cherry_fence')
for (x, z) in ((-99 + vW - 8, 3), (-99 + vW - 14, -3)):
    lamp(x, z, br, base='blackstone_wall', post='dark_oak_fence')

# ------------------------------------------------------------------ clouds
print('clouds...')
cn = Perlin(999)
xs = np.arange(X0, X0 + SIZE); zs = np.arange(Z0, Z0 + SIZE)
CX_, CZ_ = np.meshgrid(xs, zs, indexing='ij')
v = fbm(cn, CX_ * 0.016, CZ_ * 0.016, 4)
v2 = fbm(cn, CX_ * 0.07 + 3, CZ_ * 0.07, 2)
rr_ = np.hypot(CX_, CZ_)
fade = np.clip((152 - rr_) / 45, 0, 1)
thick = ((v - 0.17) * 48 + v2 * 4) * fade - (1 - fade) * 4
# guarantee a cloud under the waterfall
for (fx, fz, fy) in fall_info:
    pass
wfx = int(np.mean([f[0] for f in fall_info])) if fall_info else -40
wfz = int(np.mean([f[1] for f in fall_info])) if fall_info else 40
dwf = np.hypot(CX_ - wfx, CZ_ - wfz)
thick = np.maximum(thick, 9 * np.clip(1 - dwf / 13, 0, 1) ** 0.6 + v2 * 2)
dlv = np.hypot(CX_ - lava_fall_xz[0], CZ_ - lava_fall_xz[1])
thick = np.where(dlv < 12, -1, thick)  # no wool near lava
for ix, iz in zip(*np.nonzero(thick > 0)):
    tk = thick[ix, iz]
    top = int(48 + tk ** 0.85 * 0.75)
    bot = int(48 - tk * 0.2)
    col = W.a[ix, bot:top + 1, iz]
    col[col == 0] = I['white_wool']
# waterfall pool in the cloud
for (fx, fz, fy) in fall_info:
    pass
top_here = max(W.top(wfx + dx, wfz + dz, below=60) or 0 for dx in range(-1, 2) for dz in range(-1, 2))
for dx in range(-4, 5):
    for dz in range(-4, 5):
        if dx * dx + dz * dz <= 12:
            x, z = wfx + dx, wfz + dz
            t_ = W.top(x, z, below=60)
            if t_ is None:
                continue
            W.set(x, t_, z, 'water')
for (fx, fz, fy) in fall_info:
    t_ = W.top(fx, fz, below=60)
    y = (t_ or 50) + 1
    while y < 100 and W.get(fx, y, fz) == 0:
        W.set(fx, y, fz, 'water[level=8]')
        y += 1

# ------------------------------------------------------------------ connections (fences/walls)
print('connections...')
NONFULL = ('slab', 'stairs', 'fence', 'wall', 'pane', 'lantern', 'chain', 'grass', 'flower', 'petals', 'torch',
           'carpet', 'snow[', 'water', 'lava', 'vine', 'roots', 'button', 'door', 'sapling', 'bush', 'tulip', 'poppy',
           'dandelion', 'daisy', 'bluet', 'allium', 'orchid', 'lily', 'cane', 'cactus', 'dripstone[', 'amethyst_cluster',
           'bud', 'cocoa', 'litter', 'lichen', 'air', 'fern', 'rose', 'peony', 'lilac', 'cornflower')


def family(n):
    n = n.replace('minecraft:', '').split('[')[0]
    if n.endswith('_fence'):
        return 'fence'
    if n.endswith('_wall') and 'wall_' not in n:
        return 'wall'
    return None


def solid(n):
    s = n.replace('minecraft:', '')
    return not any(w in s for w in NONFULL)


fam_ids = {i: family(n) for i, n in enumerate(W.palette)}
targets = [i for i, f in fam_ids.items() if f]
pos = np.argwhere(np.isin(W.a, targets))
updates = []
for ix, iy, iz in pos:
    x, y, z = ix + X0, iy, iz + Z0
    n = W.palette[W.a[ix, iy, iz]]
    base = n.split('[')[0]
    f = family(n)
    con = {}
    for d, (dx, dz) in (('north', (0, -1)), ('south', (0, 1)), ('east', (1, 0)), ('west', (-1, 0))):
        nn = W.getn(x + dx, y, z + dz)
        nf = family(nn)
        con[d] = (nf == f) or (nf is None and solid(nn)) or (f == 'fence' and nf == 'fence')
    if f == 'fence':
        props = ','.join(f'{d}={"true" if c else "false"}' for d, c in con.items())
        updates.append((x, y, z, f'{base}[{props},waterlogged=false]'))
    else:
        above = W.getn(x, y + 1, z)
        straight = (con['north'] and con['south'] and not con['east'] and not con['west']) or \
                   (con['east'] and con['west'] and not con['north'] and not con['south'])
        up = not straight or (above != 'minecraft:air' and family(above) != 'wall' and 'lantern' not in above) is False and not straight
        up = (not straight) or ('lantern' in above) or (family(above) == 'wall' and not straight)
        tall = solid(above) and above != 'minecraft:air'
        props = ','.join(f'{d}={("tall" if tall else "low") if c else "none"}' for d, c in con.items())
        updates.append((x, y, z, f'{base}[{props},up={"true" if up else "false"},waterlogged=false]'))
for (x, y, z, s) in updates:
    W.set(x, y, z, s)

# ------------------------------------------------------------------ biomes
print('biomes...')
BIOME_OF = {'meadow': 'minecraft:flower_forest', 'cherry': 'minecraft:cherry_grove', 'frost': 'minecraft:snowy_taiga',
            'desert': 'minecraft:desert', 'volcano': 'minecraft:badlands', 'rock': None}
W.biomes = ['minecraft:flower_forest', 'minecraft:cherry_grove', 'minecraft:snowy_taiga', 'minecraft:desert',
            'minecraft:badlands']
main = [i for i in ISLANDS if i['theme'] != 'rock' and i['R'] > 10]
bc = np.zeros((SIZE // 4, SIZE // 4), int)
for bx in range(SIZE // 4):
    for bz in range(SIZE // 4):
        x, z = X0 + bx * 4 + 2, Z0 + bz * 4 + 2
        best = min(main, key=lambda i: math.hypot(x - i['cx'], z - i['cz']) / i['R'])
        bc[bx, bz] = W.biomes.index(BIOME_OF[best['theme']])
W.biome_cols = bc

# ------------------------------------------------------------------ let liquids flow
# Blocks written straight into region files have no scheduled ticks, so water/lava next to air would
# stand still as "cubes" forever. Schedule a fluid tick for every liquid that touches air; the server
# lets them settle naturally while finalize.py keeps the chunks loaded.
print('fluid ticks...')
air = W.a == 0
for liquid in ('water', 'lava'):
    ids_ = [i for i, n in enumerate(W.palette) if n.split('[')[0] == f'minecraft:{liquid}']
    isl = np.isin(W.a, ids_)
    touch = np.zeros_like(isl)
    touch[1:, :, :] |= air[:-1, :, :]
    touch[:-1, :, :] |= air[1:, :, :]
    touch[:, :, 1:] |= air[:, :, :-1]
    touch[:, :, :-1] |= air[:, :, 1:]
    touch[:, 1:, :] |= air[:, :-1, :]
    for ix, iy, iz in np.argwhere(isl & touch):
        W.fluid_ticks.append((int(ix) + X0, int(iy) + W.ymin, int(iz) + Z0, f'minecraft:{liquid}'))
print('  scheduled', len(W.fluid_ticks), 'fluid ticks')

# ------------------------------------------------------------------ export
SPAWN = (0, P + 1, 12)
LABEL_TEXT = {
    'N': (f'Морозный пик', 'aqua'), 'S': ('Оазис', 'yellow'), 'E': ('Сакура', 'light_purple'), 'W': ('Вулкан', 'red')}
if __name__ == '__main__':
    import argparse
    import json

    parser = argparse.ArgumentParser(description='Generate Sky Gardens region files and preview data')
    parser.add_argument('region')
    parser.add_argument('--artifacts', default=os.path.dirname(__file__))
    args = parser.parse_args()
    n = W.save_regions(args.region)
    print('regions written:', n, 'palette size:', len(W.palette))
    os.makedirs(args.artifacts, exist_ok=True)
    np.save(os.path.join(args.artifacts, 'preview_blocks.npy'), W.a)
    with open(os.path.join(args.artifacts, 'preview_palette.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(W.palette))
    meta = dict(spawn=SPAWN, labels=[(x, y, z, LABEL_TEXT[l]) for (x, y, z, l) in LABELS], P=P,
                islands=[(i['cx'], i['cz'], i['R'], i['theme']) for i in ISLANDS if i['theme'] != 'rock'])
    with open(os.path.join(args.artifacts, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False)
