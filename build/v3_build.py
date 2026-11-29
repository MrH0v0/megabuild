"""v3 build A — the mountain mass (quantised terraces cut into one continuous mound),
rock skirt, the four avenue canyons, and the summit block with the great arch.
Run:  python build/v3_build.py
"""
import math

import numpy as np

from v3core import *          # noqa: F401,F403
from v3core import (Builder, CX, CZ, Y_B, Y_C, Y_T, TIER_H, N_TIER, tier_maps, rows_of, y_of_tier)
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, WA, CA, ST, AN, TU, DS, GR, MO, DK, LA)

PLAT_R = 0.36
Z_ARCH_N, Z_ARCH_S = CZ + 30, CZ + 96     # arch block depth
R_ARCH = 45
SPRING = Y_C + 18


def rock_at(y, x, z):
    band = int((y + 3 * math.sin(x * 0.05) + 2 * math.sin(z * 0.045)) / 5) % 5
    if y > Y_C - 40:
        return [CA, AN, ST, TU, CA][band]
    return [ST, AN, TU, DS, ST][band]


def build_mass(b, xs, zs, tmap):
    for k in range(0, N_TIER + 1):
        mask = (tmap == k)
        if not mask.any():
            continue
        y0 = max(Y_B - 4, y_of_tier(k) - 2 * TIER_H)
        y1 = y_of_tier(k)
        rocky = k <= 2
        for z, xa, xb in rows_of(mask, xs, zs):
            if rocky:
                b.f(xa, y0, z, xb, y1 - 1, z, rock_at(y1, (xa + xb) // 2, z))
                b.f(xa, y1, z, xb, y1, z, GR if (abs(xa) + abs(z)) % 7 else MO)
            else:
                b.f(xa, y0, z, xb, y1 - 1, z, Q)
                b.f(xa, y1, z, xb, y1, z, QS)
            # marble facing on the exposed wall band
            if k >= 2:
                b.f(xa, y1 - 6, z, xa + 1, y1, z, Q)
                b.f(xb - 1, y1 - 6, z, xb, y1, z, Q)


def carve_axis(b):
    # south avenue canyon: floor follows a stair profile from the foot to the crown
    for d in range(96, int(R0 * 1.1)):
        t = (d - 96) / float(R0 * 1.1 - 96)
        y = int(round(Y_C - 180 * (min(1.0, t) ** 1.65) ** 0.85 * (1 - 0.0)))
        y = max(Y_B, min(Y_C, y))
        b.f(CX - 26, y + 1, CZ + d, CX + 26, Y_T, CZ + d, 'air')
        b.f(CX - 26, y, CZ + d, CX + 26, y, CZ + d, QS)
        b.f(CX - 26, y - 5, CZ + d, CX + 26, y - 1, CZ + d, Q)


def crown(b):
    # ---- crown platform paving and edge arcade
    for z in range(CZ - 118, CZ + 118):
        dz = z - CZ
        for x in range(CX - 118, CX + 119):
            pass
    # ---- summit block with the great arch
    b.f(CX - 78, Y_C, Z_ARCH_N, CX + 78, Y_C + 75, Z_ARCH_S, Q)
    b.f(CX - 78, Y_C, Z_ARCH_N, CX + 78, Y_C + 4, Z_ARCH_S, SB)
    for z in range(Z_ARCH_N, Z_ARCH_S + 1):
        t = (z - Z_ARCH_N) / float(Z_ARCH_S - Z_ARCH_N)
        r = R_ARCH - 3 + 3 * t
        span = int(math.floor(r))
        for x in range(-span, span + 1):
            dy = int(math.floor(math.sqrt(max(0.0, r * r - x * x))))
            b.f(CX + x, Y_C - 1, z, CX + x, SPRING + dy, z, 'air')
            b.s(CX + x, SPRING + dy, z, QC)
    # archivolt layers on the south face
    for zf, extra in ((Z_ARCH_S + 1, 0), (Z_ARCH_S + 2, 1), (Z_ARCH_S + 3, 2)):
        for x in range(-int(R_ARCH + 14), int(R_ARCH + 15)):
            d = abs(x)
            if d < R_ARCH - 4:
                y0 = SPRING + int(math.floor(math.sqrt(max(0.0, (R_ARCH - 4) ** 2 - x * x))))
            else:
                y0 = SPRING
            y1 = SPRING + int(math.floor(math.sqrt(max(0.0, (R_ARCH + 10) ** 2 - x * x))))
            if y1 > y0:
                b.f(CX + x, y0, zf, CX + x, y1, zf, QC if extra == 0 else QW)
    b.f(CX - 2, SPRING + 40, Z_ARCH_S + 3, CX + 2, SPRING + 52, Z_ARCH_S + 3, GO)
    # attic above the arch: ribbed gallery
    b.f(CX - 62, Y_C + 76, Z_ARCH_N + 6, CX + 62, Y_T - 6, Z_ARCH_S - 6, Q)
    for x in range(CX - 62, CX + 63, 3):
        b.f(x, Y_C + 77, Z_ARCH_S - 7, x, Y_T - 7, Z_ARCH_S - 7, QP)
    b.f(CX - 64, Y_T - 5, Z_ARCH_N + 5, CX + 64, Y_T - 4, Z_ARCH_S - 5, QC)
    b.f(CX - 62, Y_T - 3, Z_ARCH_N + 6, CX + 62, Y_T - 3, Z_ARCH_S - 6, QS)
    # ---- flanking tower clusters
    for sx in (-1, 1):
        for i, (ox, top, sp) in enumerate(((88, Y_C + 58, Y_T), (104, Y_C + 44, 2022))):
            tx = CX + sx * ox
            tz = CZ + 52 - i * 24
            b.cyl(tx, tz, 8, Y_C, top, Q)
            b.cyl(tx, tz, 9, top + 1, top + 1, QC)
            for k in range(0, 360, 90):
                a = math.radians(k)
                b.f(tx + int(round(8 * math.cos(a))), Y_C + 30, tz + int(round(8 * math.sin(a))),
                    tx + int(round(8 * math.cos(a))), Y_C + 40, tz + int(round(8 * math.sin(a))), BG)
            b.cone(tx, tz, top + 2, sp - 1, 6.0, 0.5, QW)
            b.s(tx, sp, tz, GO)


def main():
    xs, zs, tmap = tier_maps()
    b = Builder()
    build_mass(b, xs, zs, tmap)
    b.flush(CX - 380, CZ - 380, CX + 380, CZ + 380, 'mass')
    b = Builder()
    carve_axis(b)
    b.flush(CX - 40, CZ + 90, CX + 40, CZ + 380, 'axis canyon')
    b = Builder()
    crown(b)
    b.flush(CX - 130, CZ - 130, CX + 130, CZ + 130, 'crown')
    print('v3 mass done')


if __name__ == '__main__':
    main()