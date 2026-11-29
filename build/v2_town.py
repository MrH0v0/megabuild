"""v2 batch C — the town: dense grid blocks with continuous street walls, courtyards,
stepped roofs, small towers; density and height graded by terrace.
Run:  python build/v2_town.py
"""
import math

from v2core import *          # noqa: F401,F403
from v2core import Builder, CX, CZ, LEVELS, Y_TOWN, PLAT_CZ, in_platform, prof, terrace_floor
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, LA, LTH, MO, DK, CF, GR, CA, ST, AN, WA)

STEP = 7
SIZE = 7
R_MIN, R_MAX = 36, 108


def h2(x, z, s=0):
    v = (x * 374761393 + z * 668265263 + s * 2246822519) & 0xFFFFFFFF
    v = (v ^ (v >> 13)) * 1274126177 & 0xFFFFFFFF
    return (v ^ (v >> 16)) / 4294967295.0


def in_avenue(x, z, m=0):
    dx, dz = x - CX, z - CZ
    if abs(dx) <= 23 + m and dz >= 0:
        return True
    if abs(dx) <= 13 + m and dz <= 0:
        return True
    if abs(dz) <= 13 + m and dx >= 0:
        return True
    if abs(dz) <= 13 + m and dx <= 0:
        return True
    return False


def plot(b, x0, z0, x1, z1, F, h, seed):
    b.f(x0, F + 1, z0, x1, F + h, z1, Q)
    b.f(x0, F + 1, z0, x1, F + 1, z1, SB)
    b.f(x0, F + h, z0, x1, F + h, z1, QC)
    b.f(x0, F + h + 1, z0, x1, F + h + 1, z1, QS)
    for x in range(x0, x1 + 1):
        b.s(x, F + h + 2, z0, QC)
        b.s(x, F + h + 2, z1, QC)
    for z in range(z0, z1 + 1):
        b.s(x0, F + h + 2, z, QC)
        b.s(x1, F + h + 2, z, QC)
    # openings, recessed one block on two faces
    for x in range(x0 + 1, x1, 3):
        b.f(x, F + 2, z0, x, F + 3, z0, BG)
        b.f(x, F + 2, z1, x, F + 3, z1, BG)
        if h >= 7:
            b.f(x, F + 5, z0, x, F + 6, z0, BG)
            b.f(x, F + 5, z1, x, F + 6, z1, BG)
    for z in range(z0 + 1, z1, 3):
        b.f(x0, F + 2, z, x0, F + 3, z, BG)
        b.f(x1, F + 2, z, x1, F + 3, z, BG)
        if h >= 7:
            b.f(x0, F + 5, z, x0, F + 6, z, BG)
            b.f(x1, F + 5, z, x1, F + 6, z, BG)
    r = h2(x0, z0, seed)
    cx, cz = (x0 + x1) // 2, (z0 + z1) // 2
    if r < 0.15:
        b.disc(cx, cz, 2, F + h + 2, F + h + 2, QC)
        b.dome(cx, cz, F + h + 3, 2.6, BC, ribs=4, rib_block=GO)
        b.s(cx, F + h + 8, cz, GO)
    elif r < 0.25:
        b.disc(cx, cz, 2, F + h + 2, F + h + 2, MO)
        b.f(cx, F + h + 3, cz, cx, F + h + 6, cz, 'dark_oak_log[axis=y]')
        for yy in range(F + h + 4, F + h + 7):
            b.disc(cx, cz, 1, yy, yy, DK)
    elif r < 0.31:
        b.cyl(cx, cz, 1, F + h + 2, F + h + 4, Q)
        b.s(cx, F + h + 5, cz, GO)
    elif r < 0.36:
        b.ring(cx, cz, 3, 2, F + h + 2, F + h + 2, BC)


def court(b, x0, z0, x1, z1, F, seed):
    b.f(x0, F, z0, x1, F, z1, MO)
    for x in range(x0, x1 + 1):
        b.s(x, F + 1, z0, QW)
        b.s(x, F + 1, z1, QW)
    for z in range(z0, z1 + 1):
        b.s(x0, F + 1, z, QW)
        b.s(x1, F + 1, z, QW)
    cx, cz = (x0 + x1) // 2, (z0 + z1) // 2
    if h2(cx, cz, seed) < 0.5:
        b.disc(cx, cz, 1, F + 1, F + 1, BC)
        b.s(cx, F + 2, cz, LA)
        for k in range(6):
            a = math.pi * k / 3
            b.s(cx + int(round(2 * math.cos(a))), F + 1, cz + int(round(2 * math.sin(a))), CF)
    else:
        b.f(cx, F + 1, cz, cx, F + 4, cz, 'dark_oak_log[axis=y]')
        for yy in range(F + 2, F + 5):
            b.disc(cx, cz, 1, yy, yy, DK)


def main():
    b = Builder()
    built = 0
    for x0 in range(CX - R_MAX, CX + R_MAX + 1, STEP):
        for z0 in range(CZ - R_MAX, CZ + R_MAX + 1, STEP):
            x1, z1 = x0 + SIZE - 1, z0 + SIZE - 1
            mx, mz = (x0 + x1) / 2.0, (z0 + z1) / 2.0
            r_c = math.hypot(mx - CX, mz - CZ)
            if r_c < R_MIN or r_c > R_MAX:
                continue
            F = terrace_floor(mx, mz)
            corners = [terrace_floor(x, z) for x in (x0, x1) for z in (z0, z1)]
            if len(set(corners)) != 1:
                continue
            if in_platform(mx, mz, 3):
                continue
            if math.hypot(mx - (CX - 46), mz - (CZ - 10)) < 16:      # keep the shelf rotunda
                continue
            if in_avenue(x0, z0, 1) or in_avenue(x1, z1, 1) or in_avenue(mx, mz, 1):
                continue
            # keep 2 blocks clear of every terrace edge so retaining walls stay visible
            rr = [math.hypot(x - CX, z - CZ) for x in (x0 - 1, x1 + 1) for z in (z0 - 1, z1 + 1)]
            ok = True
            for R, f in LEVELS:
                if min(abs(v - R) for v in rr) < 0.9:
                    ok = False
            if not ok:
                continue
            # alleys: skip a share of cells in a striping pattern
            if (int((x0 - CX) // STEP) * 3 + int((z0 - CZ) // STEP) * 5) % 13 == 0:
                continue
            base = {1908: 4, 1920: 6, 1932: 8, 1944: 10}[F]
            h = base + int(h2(x0, z0, 3) * 6)
            b.f(x0 - 1, F + 1, z0 - 1, x1 + 1, 2031, z1 + 1, 'air')
            if h2(x0, z0, 9) < 0.10:
                court(b, x0, z0, x1, z1, F, 9)
            else:
                plot(b, x0, z0, x1, z1, F, h, 9)
            built += 1
    b.flush(CX - 118, CZ - 118, CX + 118, CZ + 118, 'town')
    print('plots built:', built)


if __name__ == '__main__':
    main()