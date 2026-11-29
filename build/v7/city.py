"""V7 city composition: colossal white spire-city on a black rock massif, split by a gorge
and spanned by a great arcaded viaduct.  Everything below is deterministic (fixed seeds).

Geometry is emitted as fills; see lib.py for the primitives.
"""
import math
import random
import zlib

import numpy as np

from lib import (Boxes, Mask, chamf_rect, ellipse, slab, plate, wall, cornice, balustrade,
                 spire, tree, arcade_wall, ribs, bands, pinnacle, spire_cone,
                 WHITE, WHITE2, WHITE3, TRIM, TRIM2, SLOT, SLOT2, GLASS, GOLD, GOLD2,
                 ROCK, ROCK_DARK, GRASS, MOSS, LEAF, LEAF2, TRUNK, WATER, LANTERN, SEA)
from detail import (arcade, balusters, entablature, gable_roof, window_grid, obelisk,
                    statue, tree_cypress, planter, niche, loggia)

CX, CZ = 0, -6000
GROUND = 63
ROCK_TOP = 760
TOP = 2031

GORGE_W0, GORGE_W1 = 470, 740          # x range of the gap that the viaduct spans
WEST_X0, WEST_X1 = -960, GORGE_W0
EAST_X0, EAST_X1 = GORGE_W1, 1010

V_DECK = 1908                          # viaduct deck top
V_Z0, V_Z1 = -5740, -5636              # viaduct depth (z)
V_SPRING = 1470
V_ARCH_X0, V_ARCH_X1 = 500, 712


# ------------------------------------------------------------------ rock
def _rock_mat(i, x, z):
    u = x if (abs(x) > abs(z - CZ)) else z
    if (u % 11) in (0, 1):
        return 'deepslate'
    return ROCK[i % len(ROCK)]


ROCK_W = [1420, 1370, 1320, 1270, 1220, 1180, 1140, 1100]
ROCK_D = [1500, 1450, 1400, 1350, 1300, 1250, 1210, 1170]
ROCK_C = [300, 285, 270, 255, 240, 225, 210, 195]


def rock_stack(bx, cx, cz, y0, y1, w0, d0, c0, steps, drifts=None, mats=None, cap=True,
               skin=4, shrink=(0.22, 0.18), q=34, spurs=0, seed=0):
    """Faceted mesa: per step only the 4-thick outer skin plus the exposed terrace floor."""
    rng = random.Random(seed or (int(cx) * 31 + int(cz)))
    ys = [int(y0 + (y1 - y0) * i / steps) for i in range(steps + 1)]
    masks = []
    for i in range(steps):
        t = i / max(1, steps - 1)
        w = w0 * (1 - shrink[0] * t)
        d = d0 * (1 - shrink[1] * t)
        c = c0 * (1 - 0.3 * t)
        dx = (drifts[0] * t) if drifts else 0
        dz = (drifts[1] * t) if drifts else 0
        masks.append(chamf_rect(cx + dx, cz + dz, w, d, c, q=q))
    for i in range(steps):
        m = masks[i]
        nxt = masks[i + 1] if i + 1 < steps else None
        mat = mats[i % len(mats)] if mats else ROCK[i % len(ROCK)]
        skin_m = m.minus(m.erode(skin))
        for x0, z0, x1, z1 in skin_m.rects():
            bx.box(x0, ys[i], z0, x1, ys[i + 1] - 1, z1, mat)
        ribs(bx, m, ys[i], ys[i + 1] - 1, pitch=64 + i * 9, mat=ROCK_DARK, out=7, width=9)
        if spurs:
            rock_spurs(bx, m, ys[i], ys[i + 1] - 1, spurs, rng)
        floor = m.minus(nxt) if nxt is not None else m
        for x0, z0, x1, z1 in floor.rects():
            bx.box(x0, ys[i + 1] - 2, z0, x1, ys[i + 1], z1, mat if i % 2 else ROCK_DARK)
        if i % 3 == 1:
            inner = floor.minus(floor.erode(6))
            for x0, z0, x1, z1 in inner.rects():
                bx.box(x0, ys[i + 1] + 1, z0, x1, ys[i + 1] + 1, z1, GRASS)
    if cap:
        slab(bx, masks[-1], ys[-1] - 3, y1 - 1, 'stone')
        slab(bx, masks[-1], y1, y1, GRASS)


def rock_spurs(bx, mask, y0, y1, n, rng, mats=('deepslate', 'tuff', 'andesite'), min_sep=52):
    """Vertical rock spurs and buttresses on a cliff face - kills the 'stacked box' reading."""
    a = mask.a
    nx, nz = a.shape
    cells = mask.boundary()
    rng.shuffle(cells)
    used = []
    for (x, z, ax) in cells:
        if len(used) >= n:
            break
        if any(abs(x - u[0]) + abs(z - u[1]) < min_sep for u in used):
            continue
        i, j = x - mask.x0, z - mask.z0
        dx = dz = 0
        if j + 1 < nz and not a[i, j + 1]:
            dz = 1
        elif j - 1 >= 0 and not a[i, j - 1]:
            dz = -1
        if i + 1 < nx and not a[i + 1, j]:
            dx = 1
        elif i - 1 >= 0 and not a[i - 1, j]:
            dx = -1
        if not (dx or dz):
            continue
        w = rng.randint(10, 30)
        out = rng.randint(10, 40)
        top = y0 + int((y1 - y0) * rng.uniform(0.35, 1.0))
        mat = mats[rng.randrange(len(mats))]
        if dz:
            bx.box(x - w // 2, y0, z + dz, x + w // 2, top, z + dz * out, mat)
            bx.box(x - w // 2 - 2, top + 1, z + dz, x + w // 2 + 2, top + 4, z + dz * out, 'stone')
        else:
            bx.box(x + dx, y0, z - w // 2, x + dx * out, top, z + w // 2, mat)
            bx.box(x + dx, top + 1, z - w // 2 - 2, x + dx * out, top + 4, z + w // 2 + 2, 'stone')
        if rng.random() < 0.6:
            shelf = chamf_rect(x + dx * out // 2, z + dz * out // 2, max(20, w + 16),
                               max(20, out + 16), 8, q=8)
            slab(bx, shelf, top + 5, top + 5, GRASS)
        used.append((x, z))


def rock_massif(bx):
    # west mesa (carries the city): steep, few big steps so it reads as a cliff
    rock_stack(bx, -240, CZ - 20, GROUND - 30, ROCK_TOP, 1560, 1560, 260, 5,
               drifts=(40, -50), mats=['stone', 'tuff', 'deepslate', 'andesite'], skin=4,
               shrink=(0.13, 0.11), spurs=7, seed=11)
    # talus / rubble skirt at the foot
    slab(bx, chamf_rect(-240, CZ - 20, 1780, 1740, 320, q=40), GROUND - 5, GROUND + 1,
         'cobbled_deepslate')
    # east pylon: three offset crags, not one box
    rock_stack(bx, 890, CZ + 40, GROUND - 30, 700, 380, 1180, 90, 3,
               drifts=(-20, 30), mats=['deepslate', 'tuff'], skin=4, shrink=(0.08, 0.06),
               spurs=5, seed=21)
    rock_stack(bx, 940, CZ + 10, 700, 1080, 250, 760, 70, 3,
               drifts=(-30, -40), mats=['tuff', 'deepslate'], skin=4, shrink=(0.14, 0.12),
               spurs=4, seed=22)
    rock_stack(bx, 862, CZ - 130, 1080, 1340, 190, 460, 60, 3,
               drifts=(10, 30), mats=['deepslate', 'tuff'], cap=True, skin=4, shrink=(0.2, 0.2),
               spurs=3, seed=23)
    # gorge floor
    slab(bx, chamf_rect((GORGE_W0 + GORGE_W1) // 2, CZ, GORGE_W1 - GORGE_W0, 1600, 60),
         GROUND - 5, GROUND + 3, 'andesite')



# ------------------------------------------------------------------ city masses
def mats_plain(x, z, u, kind):
    r = (u // 9) % 3
    if r == 0:
        return WHITE
    if r == 1:
        return WHITE2
    return WHITE3


def make_pattern(pitch=13, slot=2, slot_mat=SLOT, whites=(WHITE,), slot_every=1,
                 slot_phase=0, band=None):
    def f(x, z, u, kind):
        k = (u + slot_phase) % pitch
        if k < slot:
            return slot_mat
        return whites[(u // (pitch * 3)) % len(whites)]
    return f


def arcade_pattern(pitch=13, slot=2):
    """Darker recessed bay with a lighter pier: reads as a blind arcade from a distance."""
    def f(x, z, u, kind):
        k = (u) % pitch
        if k < slot:
            return SLOT
        if k < slot + 2:
            return TRIM2
        return WHITE
    return f


class Mass:
    __slots__ = ('cx', 'cz', 'w', 'd', 'c', 'y0', 'y1', 'tiers', 'seed', 'pattern', 'wobble',
                 'crown', 'spires', 'name', 'q', 'spire_h', 'annex', 'niches', 'loggia')

    def __init__(self, cx, cz, w, d, y0, y1, c=None, tiers=None, seed=0, pattern=None,
                 crown='flat', spires=0, name='', q=26, spire_h=None, annex=None, niches=0, loggia=0):
        self.cx, self.cz, self.w, self.d, self.y0, self.y1 = cx, cz, w, d, y0, y1
        self.c = c if c is not None else max(5, min(w, d) * 0.14)
        self.tiers = tiers
        self.seed = seed
        self.pattern = pattern or arcade_pattern()
        self.crown = crown
        self.spires = spires
        self.name = name
        self.q = q
        self.spire_h = spire_h
        self.annex = annex or []
        self.niches = niches
        self.loggia = loggia


def mass_plan(m, inset=0, shrink=1.0):
    """Union of the main chamfered block plus offset annexes - irregular plans read far
    better than a single box."""
    w = (m.w - 2 * inset) * shrink
    d = (m.d - 2 * inset) * shrink
    mk = chamf_rect(m.cx, m.cz, max(14, w), max(14, d), max(3, m.c - inset * 0.3), q=m.q)
    for (dx, dz, wf, df) in m.annex:
        aw = max(14, w * wf)
        ad = max(14, d * df)
        off = (m.w - m.d) * 0.0
        mk = mk | chamf_rect(m.cx + dx * (m.w / 2 + off), m.cz + dz * (m.d / 2),
                             aw, ad, max(3, min(aw, ad) * 0.16), q=10)
    return mk


def build_mass(bx, m):
    rng = random.Random(m.seed)
    tiers = m.tiers or [(1.0, 0)]
    total = sum(t[0] for t in tiers)
    y = m.y0
    masks = []
    for i, (frac, inset) in enumerate(tiers):
        dh = max(24, int((m.y1 - m.y0) * frac / total))
        mk = mass_plan(m, inset)
        masks.append((mk, y, y + dh))
        phase = i * 5 + (m.seed % 7)
        pat = (lambda x, z, u, kind, _p=m.pattern, _ph=phase: _p(x, z, u + _ph, kind))
        wall(bx, mk, y, y + dh - 1, pat, rib=True, rib_pitch=40 + (i * 8),
             rib_mat=TRIM2, rib_out=3, rib_width=2)
        bands(bx, mk, y, y + dh - 4, rng.choice([26, 32, 38]), mat=TRIM2, thick=2,
              out=0, inner=2)
        plate(bx, mk.erode(1), y + dh - 3, TRIM2, 2)
        cornice(bx, mk, y + dh - 1, 3, 1)
        y += dh
    top_mask, ty0, ty1 = masks[-1]
    ty = ty1
    # shadow events: deep niches cut into the lowest tier's south face + a cantilevered loggia
    if m.niches:
        mk0, a0y, b0y = masks[0]
        for j in range(m.niches):
            ww = rng.randint(26, 48)
            xc = m.cx + rng.randint(-int(m.w * 0.3), int(m.w * 0.3))
            hh = min(rng.randint(56, 110), max(30, (b0y - a0y) - 40))
            niche(bx, 'x', mk0.z1, xc - ww // 2, xc + ww // 2, a0y + 24, a0y + 24 + hh,
                  depth=rng.randint(14, 22))
    if m.loggia:
        mkL, a0y, b0y = masks[0]
        yy = a0y + int((b0y - a0y) * m.loggia)
        loggia(bx, mkL, yy, 34, out=rng.randint(12, 20))
    if m.crown == 'dome':
        # drum + stepped cone: the squat domed crown that breaks the needle rhythm
        r = int(min(m.w, m.d) * 0.34)
        drum = chamf_rect(m.cx, m.cz, r * 2, r * 2, r * 0.55, q=8)
        balustrade(bx, top_mask, ty, h=5, pitch=9)
        wall(bx, drum, ty + 1, ty + 30, arcade_pattern(pitch=9, slot=3), rib=True, rib_pitch=22)
        cornice(bx, drum, ty + 31, 3, 2)
        hh = max(12, int(r * 1.5))
        steps = max(4, hh // 4)
        for k in range(steps):
            sub = drum.erode(int(k * (r * 0.95) / steps))
            if sub.count() < 4:
                break
            slab(bx, sub, ty + 34 + k * 4, ty + 37 + k * 4, WHITE3 if k % 2 else WHITE)
        spire_cone(bx, m.cx, m.cz, ty + 34 + steps * 4, 22, 4, WHITE3)
    elif m.crown == 'pyramid':
        pm = top_mask.erode(2)
        hh = int(min(m.w, m.d) * 0.8)
        steps = max(6, hh // 6)
        for k in range(steps):
            sub = pm.erode(int(k * (min(m.w, m.d) * 0.4) / steps))
            if sub.count() < 10:
                break
            slab(bx, sub, ty + k * (hh // steps), ty + (k + 1) * (hh // steps) - 1,
                 WHITE if k % 2 == 0 else WHITE2)
    else:
        balustrade(bx, top_mask, ty, h=5, pitch=9)
    # --- crown: a cluster of turrets with pyramid caps plus needles of varied height
    occ = []
    n_turret = max(1, int(min(m.w, m.d) / 26)) if m.spires else 0
    for (x, z) in sample_points(top_mask.erode(6), n_turret, rng,
                                min_sep=max(14, int(min(m.w, m.d) * 0.22))):
        tw = rng.randint(16, 34)
        th = rng.randint(40, 150)
        hh = min(th, TOP - ty - 20)
        mk = chamf_rect(x, z, tw, tw, max(3, tw * 0.18), q=10)
        wall(bx, mk, ty + 1, ty + 1 + hh, arcade_pattern(pitch=8, slot=2), rib=True,
             rib_pitch=18)
        cornice(bx, mk, ty + hh + 2, 2, 1)
        # pyramid roof
        steps = max(3, tw // 4)
        for k in range(steps):
            sub = mk.erode(int(k * (tw * 0.42) / steps) + 1)
            if sub.count() < 4:
                break
            slab(bx, sub, ty + 3 + hh + k * 3, ty + 5 + hh + k * 3,
                 WHITE if k % 2 == 0 else WHITE2)
        occ.append((x, z))
    for (x, z) in sample_points(top_mask.erode(4), m.spires, rng,
                                min_sep=max(9, int(min(m.w, m.d) * 0.14))):
        if any((x - a) ** 2 + (z - b) ** 2 < 90 for a, b in occ):
            continue
        h = m.spire_h or int((TOP - ty) * rng.uniform(0.45, 0.98))
        h = min(h, TOP - ty - 4)
        if h < 18:
            continue
        if h > 110 and rng.random() < 0.75:
            pinnacle(bx, x, z, ty, h, rng.choice([10, 12, 14, 16]), minis=rng.choice([0, 4]))
        else:
            spire_cone(bx, x, z, ty + 1, h, rng.choice([5, 6, 7, 8]),
                       mat=WHITE3 if rng.random() < 0.5 else WHITE)
    return top_mask, ty


def sample_points(mask, n, rng, min_sep=10, tries=400):
    if mask.count() == 0 or n <= 0:
        return []
    xs, zs = np.nonzero(mask.a)
    out = []
    for _ in range(tries):
        if len(out) >= n:
            break
        i = rng.randrange(len(xs))
        x, z = mask.x0 + int(xs[i]), mask.z0 + int(zs[i])
        if all((x - a) ** 2 + (z - b) ** 2 >= min_sep ** 2 for a, b in out):
            out.append((x, z))
    return out


# ------------------------------------------------------------------ layout
def taper_tiers(w, d, n=3, total_inset=0.26):
    """Split a mass into n setbacks, insetting up to total_inset * min(w, d) at the top."""
    fr = [0.50, 0.30, 0.20][:n] if n == 3 else ([0.60, 0.40][:n] if n == 2 else [1.0])
    s = sum(fr)
    fr = [f / s for f in fr]
    mx = min(w, d) * total_inset
    out = []
    acc = 0.0
    for i, f in enumerate(fr):
        out.append((f, int(mx * (i / max(1, len(fr) - 1))) if len(fr) > 1 else 0))
        acc += f
    return out


def city_body():
    """Dense agglomeration of towers on the mesa: five rows, heights rising to the back,
    irregular plans (annexes), each crown a cluster of turrets and needles."""
    rng = random.Random(11)
    M = []
    rows = [
        (-5666, (120, 180), (140, 300), 6, 20),
        (-5826, (135, 205), (250, 500), 7, 18),
        (-6000, (145, 225), (360, 680), 7, 16),
        (-6172, (135, 215), (460, 760), 7, 16),
        (-6344, (120, 195), (400, 720), 6, 18),
    ]
    x_lo, x_hi = -792, 432
    for ri, (zc, wr, hr, count, gap) in enumerate(rows):
        ws = [rng.uniform(*wr) for _ in range(count)]
        span = (x_hi - x_lo) - gap * (count - 1)
        scale = span / sum(ws)
        ws = [w * scale for w in ws]
        x = x_lo
        for i, w in enumerate(ws):
            cx = x + w / 2
            d = w * rng.uniform(0.9, 1.25)
            # sawtooth heights: neighbours must differ so roofs never fuse into one plateau
            h = rng.uniform(*hr) * (0.62 if (i % 2) else 1.18)
            h = max(120.0, h)
            annex = []
            if rng.random() < 0.62:
                annex.append((rng.choice([-1, 1]) * rng.uniform(0.25, 0.5),
                              rng.choice([-1, 1]) * rng.uniform(0.2, 0.45),
                              rng.uniform(0.4, 0.62), rng.uniform(0.35, 0.6)))
            name = f'r{ri}c{i}'
            base = 700 if ri == 0 else 754          # the front row spills onto the terrace below
            M.append(Mass(cx, zc + rng.uniform(-26, 26), w, d, base, base + h,
                          tiers=taper_tiers(w, d, rng.choice([2, 3]), rng.uniform(0.28, 0.4)),
                          seed=zlib.crc32(name.encode()) & 0xffff,
                          spires=max(2, int(w / 18)), name=name, annex=annex,
                          crown='dome' if rng.random() < 0.24 else 'flat',
                          pattern=arcade_pattern(pitch=rng.choice([12, 15, 18, 22]),
                                                 slot=rng.choice([2, 3])),
                          q=22 if w < 170 else 30))
            x += w + gap
    # four taller towers that anchor the skyline
    for (name, cx, cz, w, top) in (('T1', -300, -6180, 150, 1760), ('T2', -540, -6250, 130, 1700),
                                   ('T3', -80, -6100, 140, 1680), ('T4', -740, -6180, 115, 1620),
                                   ('T5', 210, -6200, 120, 1580), ('T6', 380, -5960, 130, 1560)):
        M.append(Mass(cx, cz, w, w * 1.05, 754, top, tiers=taper_tiers(w, w, 3, 0.26),
                      seed=zlib.crc32(name.encode()) & 0xffff, spires=5, name=name,
                      crown='crenel', q=24,
                      annex=[(0.4, -0.3, 0.45, 0.5)] if cx > 0 else []))
    return M


def fill_masses(bx, masses):
    for m in masses:
        build_mass(bx, m)
    # infill: small towers wedged between the big ones so no dead gaps remain
    rng = random.Random(7)
    def inside(x, z, pad=0):
        for m in masses:
            if abs(x - m.cx) <= m.w * 0.5 + pad and abs(z - m.cz) <= m.d * 0.5 + pad:
                return True
        return False
    placed = 0
    for i in range(600):
        if placed >= 46:
            break
        x = rng.randint(-800, 440)
        z = rng.randint(-6520, -5660)
        w = rng.randint(34, 72)
        d = rng.randint(34, 72)
        if inside(x, z, 6) or inside(x - w / 2, z - d / 2) or inside(x + w / 2, z + d / 2):
            continue
        base = 780
        h = rng.randint(110, 400)
        mk = Mass(x, z, w, d, base, min(base + h, 1760), tiers=taper_tiers(w, d, 2, 0.24),
                  seed=900 + i, spires=rng.randint(1, 3), name=f'i{i}', q=18)
        build_mass(bx, mk)
        placed += 1
    return placed


def south_cascade(bx):
    """Terraces of real buildings stepping down the south rock face.  Level heights, plan
    extents and wall treatments all differ so the stack never reads as a layer cake."""
    from detail import arcade, balusters, entablature, gable_roof, obelisk
    rng = random.Random(23)

    def face_z(y):
        return -5435 + (ROCK_TOP - y) / (ROCK_TOP - GROUND) * 165.0

    #      y     x0     x1    wall height   treatment
    levels = [(712, -780, 412, 96, 'arcade'),
              (592, -742, 388, 104, 'buttress'),
              (452, -686, 342, 96, 'rustic'),
              (330, -600, 288, 92, 'arcade'),
              (230, -520, 236, 96, 'blind')]
    for k, (y, x0, x1, bh, style) in enumerate(levels):
        depth = 132 - k * 6
        zc = face_z(y) + depth * 0.5 - 12 - k * 4
        base = chamf_rect((x0 + x1) // 2, zc, x1 - x0, depth, 30 + k * 4, q=22)
        if style == 'arcade':
            wall(bx, base, y - bh, y - 1, arcade_pattern(pitch=13, slot=2), rib=True,
                 rib_pitch=34, rib_out=3)
            arcade(bx, 'x', base.z1, x0 + 10, x1 - 10, y - 82, 46, bay=28,
                   mat=SLOT2, frame=TRIM)
            bands(bx, base, y - bh, y - 6, 34, mat=TRIM2, thick=2, out=0, inner=2)
        elif style == 'buttress':
            wall(bx, base, y - bh, y - 1, arcade_pattern(pitch=18, slot=3), rib=True,
                 rib_pitch=26, rib_out=5, rib_width=3)
            for i, bx0 in enumerate(range(x0 + 24, x1 - 20, 84)):
                bx.box(bx0 - 7, y - bh, base.z1 - 2, bx0 + 7, y + 6, base.z1 + 10, WHITE)
                entablature(bx, chamf_rect(bx0, base.z1 + 4, 16, 16, 4, q=6), y + 7, 2, 2)
            bands(bx, base, y - bh, y - 6, 42, mat=TRIM2, thick=2, out=0, inner=2)
        elif style == 'rustic':
            for xa, za, xb, zb in base.rects():
                for yy in range(y - bh, y, 12):
                    bx.box(xa, yy, za, xb, yy + 5, zb, WHITE2 if (yy // 12) % 2 else WHITE)
            wall(bx, base, y - bh, y - 1, lambda x, z, u, kind: (TRIM2 if (u % 15) < 2 else WHITE),
                 rib=True, rib_pitch=46, rib_out=2)
        else:
            wall(bx, base, y - bh, y - 1, arcade_pattern(pitch=15, slot=2), rib=True,
                 rib_pitch=30, rib_out=2)
            arcade(bx, 'x', base.z1, x0 + 8, x1 - 8, y - 88, 46, bay=24, mat=SLOT2)
        for rx0, rz0, rx1, rz1 in base.rects():
            bx.box(rx0, y - 3, rz0, rx1, y, rz1, WHITE2)
        cornice(bx, base, y + 1, 3, 1, mat=TRIM, mat2=TRIM2)
        balusters(bx, 'x', x0 + 6, x1 - 6, base.z1, y + 5, h=5, pitch=9)
        # buildings on the terrace
        n = rng.randint(5, 8)
        span = max(26, (x1 - x0 - 50) // n)
        for j in range(n):
            x = x0 + 20 + j * span
            z = zc + rng.randint(-depth // 4, depth // 5)
            w = rng.randint(32, 54)
            dd = rng.randint(26, 46)
            hh = rng.randint(110, 238)
            mk = chamf_rect(x, z, w, dd, 7, q=14)
            wall(bx, mk, y + 5, y + 5 + hh, arcade_pattern(pitch=11, slot=2), rib=True,
                 rib_pitch=18)
            bands(bx, mk, y + 5, y + hh, 26, mat=TRIM2, thick=1, out=0, inner=1)
            cornice(bx, mk, y + hh + 6, 2, 1)
            gable_roof(bx, x, z, w - 4, dd - 4, y + hh + 8, max(8, w // 3), over=3)
            if rng.random() < 0.4:
                spire_cone(bx, x, z, y + hh + 8 + w // 3 + 3, rng.randint(20, 60), 4)
    # two grand stairs cutting the terraces
    for sx in (-540, 80):
        for k in range(len(levels) - 1):
            y_top, _, _, _, _ = levels[k]
            y_bot, _, _, _, _ = levels[k + 1]
            z0 = face_z(y_top) + 40
            y, z = y_top, z0
            while y > y_bot + 2 and z < z0 + 150:
                bx.box(sx - 22, y - 3, z, sx + 22, y, z + 2, WHITE3 if (y % 6) else WHITE2)
                y -= 1
                z += 2
            for side in (-1, 1):
                x = sx + side * 26
                bx.box(x - 3, y_bot, z0, x + 3, y_top + 4, z + 2, WHITE)
                balusters(bx, 'z', z0, z + 2, x, y_top + 5, h=5, pitch=7)


# ------------------------------------------------------------------ great viaduct
def viaduct(bx):
    """Great arch between the city's gorge wall (x=470) and the rock pylon (x=740),
    carrying a gallery deck; a second lower arch deep in the gorge threads it."""
    z0, z1 = V_Z0, V_Z1
    deck = V_DECK
    # west gorge wall: a stepped cliff of buildings, not one flat plane
    for i, (z0, z1, top, inset) in enumerate(((-6200, -5988, deck + 2, 0),
                                              (-5988, -5800, 1782, 14),
                                              (-5800, -5636, 1662, 26))):
        xa, xb = 396 + inset, 486 + inset
        mk = chamf_rect((xa + xb) // 2, (z0 + z1) // 2, xb - xa, z1 - z0, 24, q=20)
        wall(bx, mk, 862, top, arcade_pattern(pitch=15 + i * 3, slot=3), rib=True,
             rib_pitch=54 + i * 10, rib_out=4, rib_width=3)
        for by in range(930, top - 60, 118):
            arcade(bx, 'z', xb, z0 + 8, z1 - 8, by, 62, bay=24, mat=SLOT2, frame=TRIM)
        bands(bx, mk, 862, top - 6, 46, mat=TRIM2, thick=2, out=0, inner=2)
        cornice(bx, mk, top + 1, 4, 2)
        balustrade(bx, mk, top + 5, h=5, pitch=9)
        for j, zz in enumerate(range(z0 + 14, z1 - 10, 44)):
            spire_cone(bx, xa + 6, zz, top + 6, 50 + (j * 17) % 90, 8)
            spire_cone(bx, xb - 6, zz + 20, top + 6, 40 + (j * 23) % 70, 7)
        # buttress fins down the gorge face
        for zz in range(z0 + 10, z1 - 8, 56):
            bx.box(xb - 2, 862, zz - 4, xb + 8, top - 20, zz + 4, WHITE)
            ent = chamf_rect(xb + 3, zz, 14, 14, 4, q=6)
            cornice(bx, ent, top - 21, 2, 1)
    # a monumental stair cut into the gorge wall
    y, z = 1750, -5790
    while y > 880:
        bx.box(360, y - 3, z, 400, y, z + 3, WHITE3 if (y % 8) else WHITE2)
        y -= 2
        z += 3
        if z > -5620:
            break
    # east crown masonry on the pylon
    ep = chamf_rect(890, -5960, 220, 620, 60, q=26)
    wall(bx, ep, 1330, 1560, arcade_pattern(pitch=13, slot=2), rib=True, rib_pitch=50)
    cornice(bx, ep, 1561, 4, 2)
    for i, (xx, zz) in enumerate(((-30, -5960), (0, -5860), (0, -6060), (30, -5960))):
        spire(bx, 890 + xx * 3, zz, 1565, 90 + i * 20, 12, step=4)
    # the arch proper, one fill per column
    ax0, ax1 = GORGE_W0, GORGE_W1
    cx = (ax0 + ax1) / 2.0
    rx = (ax1 - ax0) / 2.0
    spring, crown = V_SPRING, deck
    ry = crown - spring
    for x in range(ax0 - 30, ax1 + 31):
        t = (x - cx) / (rx + 30)
        yb = int(spring + ry * math.sqrt(max(0.0, 1 - min(1.0, t * t)))) if abs(t) < 1 else spring
        bx.box(x, yb, z0, x, deck, z1, WHITE if (x % 11) else WHITE2)
        for z in (z0, z1):
            bx.box(x, yb, z, x, yb + 5, z, TRIM2)
            bx.box(x, yb + 6, z, x, yb + 8, z, TRIM)
    # deck, cornice, parapet
    bx.box(400, deck, z0 - 3, 810, deck + 2, z1 + 3, TRIM)
    bx.box(396, deck + 3, z0 - 5, 814, deck + 5, z1 + 5, WHITE3)
    for z in (z0 - 5, z1 + 5):
        bx.box(396, deck + 6, z, 814, deck + 11, z, WHITE3)
    # gallery above the deck
    for x in range(410, 810, 26):
        for z in (z0 + 6, z1 - 6):
            bx.box(x, deck + 6, z, x + 8, deck + 34, z, WHITE)
    bx.box(410, deck + 34, z0 + 6, 818, deck + 38, z1 - 6, TRIM)
    bx.box(404, deck + 39, z0 + 2, 824, deck + 43, z1 - 2, WHITE3)
    bx.box(398, deck + 44, z0, 830, deck + 46, z1, TRIM2)
    for x in (412, 470, 700, 790):
        for z in (z0 + 10, z1 - 10):
            spire(bx, x, z, deck + 47, 80, 9, step=4)
    # second, lower arch deep in the gorge
    z2a, z2b = -6320, -6220
    d2 = 1400
    for x in range(ax0 - 20, ax1 + 21):
        t = (x - cx) / (rx + 20)
        yb = int(1080 + (d2 - 1080) * math.sqrt(max(0.0, 1 - min(1.0, t * t)))) if abs(t) < 1 else 1080
        bx.box(x, yb, z2a, x, d2, z2b, WHITE if (x % 9) else WHITE2)
        for z in (z2a, z2b):
            bx.box(x, yb, z, x, yb + 4, z, TRIM2)
    bx.box(440, d2, z2a - 3, 770, d2 + 3, z2b + 3, TRIM)
    for z in (z2a - 3, z2b + 3):
        bx.box(440, d2 + 4, z, 770, d2 + 8, z, WHITE3)
    for x in (455, 500, 700, 745):
        spire(bx, x, z2a - 1, d2 + 9, 70, 8, step=4)


# ------------------------------------------------------------------ lower town & ground
def lower_town(bx):
    rng = random.Random(31)
    n = 0
    for i in range(64):
        if rng.random() < 0.5:
            x = rng.randint(GORGE_W0 - 30, GORGE_W1 - 10)
            z = rng.randint(-6700, -5340)
        else:
            x = rng.randint(-1000, 1000)
            z = rng.randint(-5390, -5280)
        base = GROUND + 2
        w = rng.randint(30, 70)
        d = rng.randint(30, 70)
        h = rng.randint(45, 175)
        mk = chamf_rect(x, z, w, d, 7, q=14)
        wall(bx, mk, base, base + h - 1, arcade_pattern(pitch=9, slot=2), rib=True, rib_pitch=20)
        cornice(bx, mk, base + h, 2, 1)
        steps = max(3, w // 6)
        for s in range(steps):
            sub = mk.erode(int(s * (w * 0.4) / steps) + 1)
            if sub.count() < 4:
                break
            slab(bx, sub, base + h + 2 + s * 3, base + h + 4 + s * 3, WHITE if s % 2 else WHITE3)
        for _ in range(rng.randint(1, 2)):
            spire(bx, x + rng.randint(-w // 3, w // 3), z + rng.randint(-d // 3, d // 3),
                  base + h + 5 + steps * 3, rng.randint(24, 80), rng.choice([4, 5]), step=4)
        n += 1
    return n


def hero_approach(bx):
    """Grand south approach: arcaded retaining wall under the lowest terrace, a monumental
    stair, obelisks, balustrades and flanking halls - the close-up inspection area."""
    from detail import arcade, balusters, entablature, gable_roof, window_grid, obelisk, \
        statue, tree_cypress, planter
    rng = random.Random(41)
    # lowest cascade terrace: y = 252, its front edge around z = -5255, x -615..270
    wall_z = -5252
    top = 252
    x0, x1 = -600, 258
    face = chamf_rect((x0 + x1) // 2, wall_z + 8, x1 - x0, 26, 20, q=18)
    # retaining wall body
    for rx0, rz0, rx1, rz1 in face.rects():
        bx.box(rx0, 60, rz0, rx1, top, rz1, WHITE2)
    # alternating arcade bands on the wall face
    for band_y, bay, hh in ((70, 22, 44), (120, 22, 44), (172, 26, 46), (222, 30, 24)):
        arcade(bx, 'x', wall_z, x0 + 6, x1 - 6, band_y, hh, bay=bay, mat=SLOT,
               frame=TRIM)
    entablature(bx, chamf_rect((x0 + x1) // 2, wall_z + 8, x1 - x0, 26, 20, q=18), top + 1,
                thick=3, out=2)
    balusters(bx, 'x', x0, x1, wall_z, top + 5, h=6, pitch=8)
    # buttress towers
    for i, cx in enumerate(range(x0 + 30, x1, 96)):
        bx.box(cx - 9, 60, wall_z - 6, cx + 9, top + 12, wall_z + 26, WHITE)
        entablature(bx, chamf_rect(cx, wall_z + 10, 20, 30, 6, q=8), top + 13, 2, 2)
        spire(bx, cx, wall_z + 10, top + 18, 40 + (i * 9) % 30, 7, step=4)
    # grand stair down the middle (stepped cheeks, not one big slab)
    sx = -170
    width = 46
    y = top - 2
    z = wall_z + 6
    while y > 66 and z < wall_z + 120:
        bx.box(sx - width // 2, y - 3, z, sx + width // 2, y, z + 2, WHITE2)
        for side in (-1, 1):
            x = sx + side * (width // 2 + 4)
            bx.box(x - 4, 62, z, x + 4, y + 5, z + 2, WHITE)
            bx.box(x - 5, y + 6, z, x + 5, y + 7, z + 2, TRIM)
        y -= 1
        z += 2
    for side in (-1, 1):
        x = sx + side * (width // 2 + 4)
        balusters(bx, 'z', wall_z + 8, z + 2, x, top - 60, h=5, pitch=6)
        obelisk(bx, x, z + 12, 64, 60, w=8)
    # plaza at the foot
    slab(bx, chamf_rect(sx, wall_z + 150, 620, 190, 26, q=22), 64, 66, 'smooth_stone')
    for i in range(7):
        obelisk(bx, x0 + 40 + i * 140, wall_z + 96, 66, 46 + (i % 3) * 18, w=7)
    # flanking halls
    for (cx, cz, w, d, h, floors) in ((-430, wall_z + 120, 150, 96, 120, 3),
                                      (150, wall_z + 124, 160, 100, 136, 3)):
        mk = chamf_rect(cx, cz, w, d, 18, q=16)
        wall(bx, mk, 66, 66 + h, arcade_pattern(pitch=13, slot=2), rib=True, rib_pitch=30)
        window_grid(bx, 'x', cz - d // 2, cx - w // 2 + 8, cx + w // 2 - 8, 74,
                    floors, 34, w_open=3, h_open=9, spacing=12)
        entablature(bx, mk, 66 + h + 1, 3, 2)
        gable_roof(bx, cx, cz, w - 6, d - 6, 66 + h + 5, 26, over=4)
        spire(bx, cx, cz, 66 + h + 34, 60, 9, step=4)
    # gardens
    for i in range(10):
        px = rng.randint(x0 + 30, x1 - 30)
        pz = wall_z + 40 + rng.randint(0, 60)
        if abs(px - sx) < 48:
            continue
        planter(bx, px, pz, top + 5, r=4)
        tree_cypress(bx, px, pz, top + 6, h=22, r=3)
    for i in range(6):
        statue(bx, x0 + 60 + i * 110, wall_z + 60, top + 5, h=12)

def ground(bx):
    # valley floor around the massif
    rng = random.Random(5)
    slab(bx, Mask(-1600, -7180, np.ones((3201, 2001), bool)), GROUND - 2, GROUND, GRASS)
    for z in range(-7000, -5000, 40):
        bx.box(GORGE_W0 + 40, GROUND + 1, z, GORGE_W1 - 40, GROUND + 1, z + 20, WATER)
    for i in range(80):
        x = rng.randint(-1580, 1580)
        z = rng.randint(-7160, -5180)
        if GORGE_W0 - 30 <= x <= GORGE_W1 + 30 and -7000 <= z <= -5000:
            continue
        if abs(x) < 1080 and -6800 < z < -5150:
            continue
        tree(bx, x, GROUND + 1, z, rng.randint(8, 16), LEAF if rng.random() < 0.6 else LEAF2,
             r=3 + (i % 2), seed=i)


# ------------------------------------------------------------------ entry
def build(parts=('rock', 'city', 'viaduct', 'cascade', 'hero', 'town', 'ground')):
    bx = Boxes()
    if 'ground' in parts:
        ground(bx)
    if 'rock' in parts:
        rock_massif(bx)
    if 'cascade' in parts:
        south_cascade(bx)
    if 'hero' in parts:
        hero_approach(bx)
    if 'city' in parts:
        ms = city_body()
        fill_masses(bx, ms)
    if 'viaduct' in parts:
        viaduct(bx)
    if 'town' in parts:
        lower_town(bx)
    return bx


if __name__ == '__main__':
    import sys
    t0 = __import__('time').time()
    parts = tuple(sys.argv[1:]) or ('rock', 'city', 'viaduct', 'cascade', 'hero', 'town', 'ground')
    bx = build(parts)
    ys = [b[1] for b in bx.items] + [b[4] for b in bx.items]
    xs = [b[0] for b in bx.items] + [b[3] for b in bx.items]
    zs = [b[2] for b in bx.items] + [b[5] for b in bx.items]
    print(f'parts={parts} boxes={len(bx)} volume={bx.volume()/1e6:.1f}M '
          f'x {min(xs)}..{max(xs)} y {min(ys)}..{max(ys)} z {min(zs)}..{max(zs)} '
          f'({__import__("time").time()-t0:.1f}s)')





