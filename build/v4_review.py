"""v4 review pass — the three macro defects of round 3.

1) `roofs`   every town plot keeps its walls but gets a varied roof, extra storeys
             graded by distance to the crown, steeples, parapet gardens and pinnacles.
2) `walls`   the blank terrace risers become arcaded screens (niches, arch heads, cornice).
3) `summit`  the attic box gets a colonnade, a hipped roof and pinnacles.
4) `street`  the avenue canyon becomes a stepped street with a colonnade and lamps.

Run:  python build/v4_review.py roofs walls summit street
"""
import math
import sys

from v3core import *          # noqa: F401,F403
from v3core import (Builder, CX, CZ, Y_B, Y_C, Y_T, R0, TIER_H, N_TIER,
                    tier_of, y_of_tier)
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, LG, GO, LA, LTH, MO, DK,
                QSL, QST, GR, CF, AN, PA)
from v3_town import h2, STEP, SIZE, PLAT_R, AVE_HALF

Z0, Z1 = CZ + 14, CZ + 104          # summit masses (south face at Z1)


# ------------------------------------------------------------------ 1. town roofs
def plots():
    """The exact plot grid v3_town built, so every slot can be re-detailed in place."""
    span = int(R0 * 1.12)
    for x0 in range(CX - span, CX + span + 1, STEP):
        for z0 in range(CZ - span, CZ + span + 1, STEP):
            x1, z1 = x0 + SIZE - 1, z0 + SIZE - 1
            mx, mz = x0 + SIZE / 2.0, z0 + SIZE / 2.0
            r = math.hypot(mx - CX, mz - CZ)
            if r < PLAT_R or r > R0 * 1.03:
                continue
            if abs(mx - CX) < AVE_HALF and mz > CZ:
                continue
            k = tier_of(x0, z0)
            if k < 0 or k >= 10:
                continue
            if len({tier_of(x, z) for x in (x0, x1) for z in (z0, z1)}) != 1:
                continue
            if h2(x0, z0, 9) < 0.12:
                continue                                   # open courts, leave them
            F = y_of_tier(k)
            h = int(4 + k * 1.2 + h2(x0, z0, 3) * 8)
            yield x0, z0, x1, z1, F, h, k, r


def extra_storeys(x0, z0, r):
    """Skyline gradient: tall near the crown and along the axis, low at the skirt."""
    t = min(1.0, r / (R0 * 0.95))
    n = int(round(3.2 * (1.0 - t) ** 1.3))
    if h2(x0, z0, 21) > 0.8:
        n += 1
    return max(0, min(3, n))


def tall_plot(x0, z0):
    return h2(x0, z0, 41) > 0.86


def roof(b, x0, z0, x1, z1, top, family, accent):
    cx, cz = (x0 + x1) // 2, (z0 + z1) // 2
    if family < 0.34:                                       # hipped roof
        for i in range(4):
            b.f(x0 + i, top + 1 + i, z0 + i, x1 - i, top + 1 + i, z1 - i, QS if i else QW)
        b.f(x0 + 3, top + 6, z0 + 3, x1 - 3, top + 6, z1 - 3, QC)
        b.s(cx, top + 7, cz, GO)
    elif family < 0.52:                                     # steeple
        b.f(cx - 1, top + 1, cz - 1, cx + 1, top + 7, cz + 1, Q)
        b.f(cx - 1, top + 8, cz - 1, cx + 1, top + 8, cz + 1, QC)
        b.cone(cx, cz, top + 9, top + 15, 3.0, 0.4, QW)
        b.s(cx, top + 16, cz, GO)
    elif family < 0.68:                                     # blue dome
        b.f(x0 + 1, top + 1, z0 + 1, x1 - 1, top + 3, z1 - 1, Q)
        b.f(x0 + 1, top + 4, z0 + 1, x1 - 1, top + 4, z1 - 1, QC)
        apex = b.dome(cx, cz, top + 5, 3.4, BC, ribs=4, rib_block=GO)
        b.s(cx, apex + 1, cz, GO)
    elif family < 0.86:                                     # parapet garden
        b.f(x0, top + 1, z0, x1, top + 1, z1, QS)
        for x in range(x0, x1 + 1):
            b.s(x, top + 2, z0, QC)
            b.s(x, top + 2, z1, QC)
        for z in range(z0 + 1, z1):
            b.s(x0, top + 2, z, QC)
            b.s(x1, top + 2, z, QC)
        b.f(x0 + 1, top + 2, z0 + 1, x1 - 1, top + 2, z1 - 1, MO)
        if h2(x0, z0, 57) < 0.5:
            b.f(cx, top + 3, cz, cx, top + 5, cz, 'dark_oak_log[axis=y]')
            b.disc(cx, cz, 1, top + 5, top + 6, DK)
        else:
            b.s(cx, top + 3, cz, CF)
        for px, pz in ((x0, z0), (x1, z0), (x0, z1), (x1, z1)):
            b.f(px, top + 2, pz, px, top + 4, pz, QP)
            b.s(px, top + 5, pz, GO)
    else:                                                   # belvedere tower
        b.f(x0, top + 1, z0, x1, top + 1, z1, QS)
        tx, tz = x0 + 1, z1 - 2
        b.f(tx - 1, top + 2, tz - 1, tx + 1, top + 11, tz + 1, Q)
        for yy in range(top + 4, top + 10, 3):
            b.f(tx, yy, tz - 1, tx, yy + 1, tz - 1, BG)
        b.f(tx - 1, top + 12, tz - 1, tx + 1, top + 12, tz + 1, QC)
        b.cone(tx, tz, top + 13, top + 19, 2.6, 0.3, QW)
        b.s(tx, top + 20, tz, GO)
    if accent:
        b.f(x0, top + 7, z0, x1, top + 7, z0, LG)


def phase_roofs():
    bands = [(0.0, 0.58), (0.58, 0.82), (0.82, 9.9)]
    total = 0
    for lo, hi in bands:
        b = Builder()
        n = 0
        for x0, z0, x1, z1, F, h, k, r in plots():
            if not lo * R0 <= r < hi * R0:
                continue
            top0 = F + h
            n_extra = extra_storeys(x0, z0, r)
            top = top0 + n_extra * 4
            b.f(x0, top0 + 1, z0, x1, top + 22, z1, 'air')   # old slab, parapet, decor
            if n_extra:
                b.f(x0, top0 + 1, z0, x1, top, z1, Q)
                b.f(x0, top0 + 2, z1, x1, top0 + 3, z1, BG)  # one window band on the south face
                b.f(x0, top - 2, z1, x1, top - 1, z1, BG)
                b.f(x0, top - 1, z0, x1, top - 1, z1, QC)    # string course
            accent = abs(x0 + 3 - CX) < 70 and z1 > CZ
            roof(b, x0, z0, x1, z1, top, h2(x0, z0, 31), accent)
            n += 1
        b.flush(CX - 380, CZ - 380, CX + 380, CZ + 380, f'v4 roofs {lo:.2f}')
        print('v4 roofs:', n, 'plots in', lo, hi)
        total += n
    print('v4 roofs total:', total)


# ------------------------------------------------------------------ 2. terrace arcades
def tier_at(theta, r):
    return tier_of(CX + r * math.cos(theta), CZ + r * math.sin(theta))


def boundary_radius(theta, k):
    """Radius where tier k (outside) becomes k+1 (inside)."""
    lo, hi = 4.0, R0 * 1.45
    for _ in range(30):
        mid = (lo + hi) / 2.0
        if tier_at(theta, mid) >= k + 1:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def phase_walls(tiers=(2, 3, 4, 5, 6, 7), module=10.0):
    b = Builder()
    for k in tiers:
        y_low, y_up = y_of_tier(k), y_of_tier(k + 1)
        n_mod = max(24, int(round(2 * math.pi * R0 * 0.85 / module)))
        for m in range(n_mod):
            th = 2 * math.pi * m / n_mod
            rb = boundary_radius(th, k) + 0.6
            x = int(round(CX + rb * math.cos(th)))
            z = int(round(CZ + rb * math.sin(th)))
            # niche carved into the riser face
            b.f(x - 1, y_low + 1, z - 1, x + 1, y_up - 5, z + 1, 'air')
            b.f(x - 1, y_up - 4, z - 1, x + 1, y_up - 4, z + 1, QC)
            b.f(x - 1, y_up - 3, z - 1, x + 1, y_up - 3, z + 1, QSL)
            # cornice band, one block proud of the face
            r2 = rb + 1.6
            x2 = int(round(CX + r2 * math.cos(th)))
            z2 = int(round(CZ + r2 * math.sin(th)))
            b.f(x2 - 1, y_up - 2, z2 - 1, x2 + 1, y_up, z2 + 1, QC)
    b.flush(CX - 400, CZ - 400, CX + 400, CZ + 400, 'v4 arcade walls')


# ------------------------------------------------------------------ 3. summit roof
def articulate(b, x0, x1, z0, z1, y0, y1, faces='nsew', pitch=6, glass=True):
    """Pilasters, a window band and a proud cornice on a plain box."""
    for face in faces:
        if face in 'ns':
            z = z0 if face == 'n' else z1
            for x in range(x0 + 2, x1 - 1, pitch):
                b.f(x, y0, z, x, y1 - 3, z, QP)
            if glass:
                for x in range(x0 + 3, x1 - 2, pitch):
                    b.f(x, y0 + 4, z, min(x + 2, x1 - 2), y0 + 9, z, BG)
            dz = -1 if face == 'n' else 1
            b.f(x0, y1 - 2, z + dz, x1, y1 - 1, z + dz, QC)
        else:
            x = x0 if face == 'w' else x1
            for z in range(z0 + 2, z1 - 1, pitch):
                b.f(x, y0, z, x, y1 - 3, z, QP)
            if glass:
                for z in range(z0 + 3, z1 - 2, pitch):
                    b.f(x, y0 + 4, z, x, y0 + 9, min(z + 2, z1 - 2), BG)
            dx = -1 if face == 'w' else 1
            b.f(x + dx, y1 - 2, z0, x + dx, y1 - 1, z1, QC)


def phase_summit():
    b = Builder()
    x0, x1 = CX - 70, CX + 70
    z0, z1 = Z0 + 6, Z1 - 6
    top = Y_C + 74
    b.f(x0 - 2, top + 1, z0 - 2, x1 + 2, Y_T, z1 + 2, 'air')
    # the south face is the arch itself: only the flanks and the back get a facade
    articulate(b, x0, x1, z0, z1, Y_C + 42, Y_C + 72, faces='ewn', pitch=6)
    # the palace box behind the arch
    articulate(b, CX - 52, CX + 52, CZ - 98, CZ - 18, Y_C + 5, Y_C + 34, faces='nsew', pitch=6)
    # hipped roof, ceiling is 2031 so four courses and a ridge
    for i in range(4):
        b.f(x0 + 2 + i * 15, top + 1 + i, z0 + 2 + i * 6, x1 - 2 - i * 15, top + 1 + i, z1 - 2 - i * 6,
            QW if i % 2 == 0 else QS)
    b.f(CX - 16, top + 5, CZ - 38, CX + 16, top + 5, CZ - 46, QC)
    b.s(CX, top + 6, CZ - 42, GO)
    # pinnacles on the corners and the ridge ends
    for px, pz in ((x0, z0), (x1, z0), (x0, z1), (x1, z1), (CX, z0), (CX, z1)):
        b.f(px - 1, top + 1, pz - 1, px + 1, top + 3, pz + 1, QP)
        b.cone(px, pz, top + 4, top + 5, 1.8, 0.4, QW)
        b.s(px, top + 5, pz, GO)
    b.flush(CX - 90, Z0 - 10, CX + 90, Z1 + 10, 'v4 summit')


# ------------------------------------------------------------------ 4. avenue street
def street_y(d):
    t = max(0.0, min(1.0, (d - 96) / float(R0 * 1.1 - 96)))
    return int(round(Y_C - 180 * (t ** 1.65) ** 0.85))


def street_step(z, prev):
    t = street_y(z - CZ)                                  # floor the canyon was carved to
    return t if prev is None else max(t, prev - 1)        # one-block risers, never below it


def phase_street():
    b = Builder()
    half = 20
    z0, z1 = -380, -136
    prev = None
    for z in range(z0, z1 + 1):
        y = street_step(z, prev)
        t = street_y(z - CZ)
        b.f(CX - half, min(y, t) - 1, z, CX + half, y, z, QS)
        if prev is not None and prev != y:
            b.f(CX - half, y + 1, z, CX + half, y + 1, z, QC)   # stair nose
        prev = y
    # colonnade + lintel along both flanks
    for side in (-1, 1):
        x = CX + side * 22
        y_prev = None
        for z in range(z0, z1, 6):
            y = street_step(z, y_prev)
            y_prev = y
            b.f(x, y + 1, z, x, y + 11, z, QP)
            b.s(x, y + 12, z, QC)
            if (z // 6) % 2 == 0:
                b.s(x, y + 10, z, LTH)
        y_prev = None
        for z in range(z0, z1, 3):
            y = street_step(z, y_prev)
            y_prev = y
            b.f(x - side, y + 13, z, x, y + 14, z + 2, QW)
    # wall articulation instead of posts in the middle of the avenue
    for side in (-1, 1):
        x = CX + side * 26
        y_prev = None
        for z in range(z0, z1, 12):
            y = street_step(z, y_prev)
            y_prev = y
            b.f(x - side, y + 1, z, x, y + 14, z + 1, QP)
    b.flush(CX - 30, -390, CX + 30, -130, 'v4 street')


def phase_edges():
    """Break the bare ring between the plot grid and each terrace riser."""
    b = Builder()
    for k in range(0, 9):
        y_up = y_of_tier(k + 1)
        n = max(48, int(round(2 * math.pi * R0 * 0.8 / 3.0)))
        for m in range(n):
            th = 2 * math.pi * m / n
            rb = boundary_radius(th, k) - 1.5
            x = int(round(CX + rb * math.cos(th)))
            z = int(round(CZ + rb * math.sin(th)))
            b.f(x, y_up + 1, z, x, y_up + 2, z, QC)              # parapet
            if m % 8 == 0:
                b.s(x, y_up + 3, z, LTH)
            if m % 6 == 3:
                b.f(x, y_up + 1, z, x, y_up + 4, z, 'dark_oak_log[axis=y]')
                b.disc(x, z, 1, y_up + 5, y_up + 6, DK)
            if m % 12 == 5:
                rb2 = rb - 5.0
                x2 = int(round(CX + rb2 * math.cos(th)))
                z2 = int(round(CZ + rb2 * math.sin(th)))
                b.f(x2 - 1, y_up + 1, z2 - 1, x2 + 1, y_up + 5, z2 + 1, Q)
                b.cone(x2, z2, y_up + 6, y_up + 9, 2.2, 0.3, QW)
                b.s(x2, y_up + 10, z2, GO)
    b.flush(CX - 400, CZ - 400, CX + 400, CZ + 400, 'v4 terrace edges')


def phase_crown():
    b = Builder()
    r_niche = 0.355 * R0
    r_cornice = 0.36 * R0 + 0.8
    n = max(24, int(round(2 * math.pi * r_niche / 10)))
    for m in range(n):
        th = 2 * math.pi * m / n
        x = int(round(CX + r_niche * math.cos(th)))
        z = int(round(CZ + r_niche * math.sin(th)))
        if abs(x) < 28 and z > CZ + 95:                  # keep the avenue canyon open
            continue
        b.f(x - 1, Y_C - 17, z - 1, x + 1, Y_C - 2, z + 1, 'air')
        b.f(x - 1, Y_C - 1, z - 1, x + 1, Y_C - 1, z + 1, QC)
        x2 = int(round(CX + r_cornice * math.cos(th)))
        z2 = int(round(CZ + r_cornice * math.sin(th)))
        b.f(x2 - 1, Y_C - 2, z2 - 1, x2 + 1, Y_C, z2 + 1, QC)
    b.flush(CX - 130, CZ - 130, CX + 130, CZ + 130, 'v4 crown rim')


def phase_portal():
    """Articulate the blank wall around the great arch: pilasters, spring cornice, frieze."""
    b = Builder()
    spring = Y_C + 22
    face = Z1 + 1
    for side in (-1, 1):
        xa, xb = sorted((CX + side * 54, CX + side * 78))
        for x in range(xa + 1, xb, 4):                          # pilaster strips
            b.f(x, Y_C + 6, face, x, spring + 12, face, QP)
        b.f(xa, spring, face, xb, spring + 1, face, QC)         # spring cornice
        b.f(xa, Y_C + 5, face, xb, Y_C + 5, face, QC)           # podium band
        b.f(xa, spring + 41, face, xb, spring + 42, face, QC)   # frieze under the attic
        for x in range(xa + 2, xb - 1, 8):                      # blind arcade on the podium
            b.f(x, Y_C + 6, face, x + 2, Y_C + 15, face, QW)
    b.flush(CX - 80, Z1 - 6, CX + 80, Z1 + 6, 'v4 portal')


PHASES = {'roofs': phase_roofs, 'walls': phase_walls, 'summit': phase_summit,
          'street': phase_street, 'crown': phase_crown, 'portal': phase_portal,
          'edges': phase_edges}

if __name__ == '__main__':
    for name in sys.argv[1:] or ['roofs']:
        PHASES[name]()
