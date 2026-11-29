"""v3 batch B — the dense town carpet over the whole mountain, graded by terrace.
Run:  python build/v3_town.py
"""
import math

from v3core import *          # noqa: F401,F403
from v3core import Builder, CX, CZ, Y_B, Y_C, R0, tier_of, y_of_tier
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, LA, LTH, MO, DK, CF, WA, GR)

STEP = 8
SIZE = 7
PLAT_R = 0.355 * R0
AVE_HALF = 27


def h2(x, z, s=0):
    v = (x * 374761393 + z * 668265263 + s * 2246822519) & 0xFFFFFFFF
    v = (v ^ (v >> 13)) * 1274126177 & 0xFFFFFFFF
    return (v ^ (v >> 16)) / 4294967295.0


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
    for x in range(x0 + 1, x1, 3):
        b.f(x, F + 2, z0, x, F + 3, z0, BG)
        b.f(x, F + 2, z1, x, F + 3, z1, BG)
        if h >= 8:
            b.f(x, F + 6, z0, x, F + 7, z0, BG)
            b.f(x, F + 6, z1, x, F + 7, z1, BG)
    for z in range(z0 + 1, z1, 3):
        b.f(x0, F + 2, z, x0, F + 3, z, BG)
        b.f(x1, F + 2, z, x1, F + 3, z, BG)
        if h >= 8:
            b.f(x0, F + 6, z, x0, F + 7, z, BG)
            b.f(x1, F + 6, z, x1, F + 7, z, BG)
    r = h2(x0, z0, seed)
    cx, cz = (x0 + x1) // 2, (z0 + z1) // 2
    if r < 0.17:
        b.disc(cx, cz, 3, F + h + 2, F + h + 2, QC)
        b.dome(cx, cz, F + h + 3, 3.4, BC, ribs=4, rib_block=GO)
        b.s(cx, F + h + 10, cz, GO)
    elif r < 0.27:
        b.disc(cx, cz, 3, F + h + 2, F + h + 2, MO)
        b.f(cx, F + h + 3, cz, cx, F + h + 7, cz, 'dark_oak_log[axis=y]')
        for yy in range(F + h + 4, F + h + 8):
            b.disc(cx, cz, 1, yy, yy, DK)
    elif r < 0.33:
        b.cyl(cx, cz, 1, F + h + 2, F + h + 5, Q)
        b.s(cx, F + h + 6, cz, GO)
    elif r < 0.42:
        b.f(x0 + 1, F + h + 2, z0 + 1, x1 - 1, F + h + 2, z1 - 1, QS)
        b.cyl((x0 + x1) // 2, (z0 + z1) // 2, 1, F + h + 3, F + h + 4, Q)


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
        b.disc(cx, cz, 2, F + 1, F + 1, BC)
        b.s(cx, F + 2, cz, LA)
        for k in range(6):
            a = math.pi * k / 3
            b.s(cx + int(round(3 * math.cos(a))), F + 1, cz + int(round(3 * math.sin(a))), CF)
    else:
        b.f(cx, F + 1, cz, cx, F + 5, cz, 'dark_oak_log[axis=y]')
        for yy in range(F + 2, F + 6):
            b.disc(cx, cz, 1, yy, yy, DK)


def main():
    b = Builder()
    built = 0
    span = int(R0 * 1.12)
    for x0 in range(CX - span, CX + span + 1, STEP):
        for z0 in range(CZ - span, CZ + span + 1, STEP):
            x1, z1 = x0 + SIZE - 1, z0 + SIZE - 1
            mx, mz = x0 + SIZE / 2.0, z0 + SIZE / 2.0
            r = math.hypot(mx - CX, mz - CZ)
            if r < PLAT_R or r > R0 * 1.03:
                continue
            if abs(mx - CX) < AVE_HALF and mz > CZ:
                continue                      # main avenue canyon
            k = tier_of(x0, z0)
            if k < 0 or k >= 10:
                continue
            ks = {tier_of(x, z) for x in (x0, x1) for z in (z0, z1)}
            if len(ks) != 1:
                continue
            F = y_of_tier(k)
            base = 4 + k * 1.2
            h = int(base + h2(x0, z0, 3) * 8)
            b.f(x0 - 1, F + 1, z0 - 1, x1 + 1, min(2031, F + h + 14), z1 + 1, 'air')
            if h2(x0, z0, 9) < 0.12:
                court(b, x0, z0, x1, z1, F, 9)
            else:
                plot(b, x0, z0, x1, z1, F, h, 9)
            built += 1
    b.flush(CX - 380, CZ - 380, CX + 380, CZ + 380, 'town')
    print('v3 plots:', built)


if __name__ == '__main__':
    main()