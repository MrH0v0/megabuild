"""v2 batch B2 — the crown: Great Arch with coffered soffit between tower masses,
arcaded platform edge, flanking towers of unequal height, palace behind, shelf rotunda,
and the cross-street bridge gallery.
Run:  python build/v2_axis2.py
"""
import math

from v2core import *          # noqa: F401,F403
from v2core import Builder, CX, CZ, PLAT_Z1, prof
from v2core import Y_CROWN as Y_PLAT      # platform deck = 1956
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, GL, LA, LTH, MO, DK, CF, WA)

Z_N, Z_S = -112, -92                 # arch tunnel: north / south faces
SPRING = 1970
R_IN = 15
W_MASS = 30
Y_ATTIC = 1992
Y_TOPCORN = 2016


def cut_opening(b, cx, y0, spring, r, z):
    span = int(math.floor(r))
    for x in range(-span, span + 1):
        dy = int(math.floor(math.sqrt(max(0.0, r * r - x * x))))
        b.f(cx + x, y0, z, cx + x, spring + dy, z, 'air')


def ring_band(b, r_in, r_out, spring, z1, z2, mat, cx=CX):
    for x in range(-int(r_out), int(r_out) + 1):
        if abs(x) < r_in:
            y0 = spring + int(math.floor(math.sqrt(max(0.0, r_in * r_in - x * x))))
        else:
            y0 = spring
        y1 = spring + int(math.floor(math.sqrt(max(0.0, r_out * r_out - x * x))))
        if y1 >= y0:
            b.f(cx + x, y0, z1, cx + x, y1, z2, mat)


def great_arch(b):
    # ---------- host mass between the tower blocks
    b.f(CX - W_MASS, Y_PLAT, Z_N, CX + W_MASS, Y_ATTIC - 1, Z_S, Q)
    b.f(CX - W_MASS, Y_PLAT, Z_N, CX + W_MASS, Y_PLAT + 3, Z_S, SB)
    # telescoping tunnel: the opening narrows towards the north
    for z in range(Z_N, Z_S + 1):
        t = (z - Z_N) / float(Z_S - Z_N)
        cut_opening(b, CX, Y_PLAT - 1, SPRING, 14.2 + 1.0 * t, z)
    # archivolt rings telescoping outwards on the south face, one on the north
    ring_band(b, R_IN, R_IN + 2, SPRING, Z_S + 1, Z_S + 2, QC)
    ring_band(b, R_IN + 2, R_IN + 4, SPRING, Z_S + 1, Z_S + 3, QW)
    ring_band(b, R_IN + 4, R_IN + 8, SPRING, Z_S + 1, Z_S + 3, Q)
    ring_band(b, R_IN, R_IN + 3, SPRING, Z_N - 1, Z_N - 2, QC)
    # accent lines so the nested archivolts read at distance
    ring_band(b, 17.2, 18.0, SPRING, Z_S + 3, Z_S + 3, BC)
    ring_band(b, 20.2, 21.0, SPRING, Z_S + 3, Z_S + 3, BC)
    b.f(CX - 1, SPRING + 8, Z_S + 1, CX + 1, SPRING + 15, Z_S + 3, GO)
    for sx in (-1, 1):
        b.f(CX + sx * 13, SPRING - 3, Z_S + 1, CX + sx * 16, SPRING - 1, Z_S + 1, GO)
        b.f(CX + sx * 16, Y_PLAT + 10, Z_S + 1, CX + sx * 22, Y_PLAT + 20, Z_S + 1, BG)
    # ---------- lower register: pilaster rhythm + string courses on the piers only
    for sx in (-1, 1):
        xa, xb = sorted((CX + sx * (R_IN + 3), CX + sx * W_MASS))
        b.f(xa, Y_PLAT + 4, Z_S + 1, xb, Y_PLAT + 4, Z_S + 1, QC)
        b.f(xa, SPRING - 2, Z_S + 1, xb, SPRING - 2, Z_S + 1, QC)
        for k in range(4):
            x = CX + sx * (R_IN + 4 + k * 3)
            b.f(x, Y_PLAT + 5, Z_S + 1, x, SPRING - 3, Z_S + 1, QP)
            b.s(x, SPRING - 3, Z_S + 1, GO)
        b.f(CX + sx * (R_IN + 5), Y_PLAT + 7, Z_S + 1, CX + sx * (R_IN + 6), SPRING - 5, Z_S + 1, BG)
    # ---------- coffered soffit: transverse ribs inside the tunnel (on the intrados)
    for z in range(Z_N + 2, Z_S, 3):
        t = (z - Z_N) / float(Z_S - Z_N)
        r = 14.2 + 1.0 * t
        span = int(math.floor(r))
        for x in range(-span, span + 1):
            dy = int(math.floor(math.sqrt(max(0.0, r * r - x * x))))
            b.s(CX + x, SPRING + dy, z, QC)
    # ---------- attic: vertical rib arcade above the arch
    b.f(CX - 26, Y_ATTIC, Z_N + 2, CX + 26, Y_ATTIC, Z_N + 2, Q)
    for x in range(CX - 26, CX + 27, 2):
        b.f(x, Y_ATTIC + 1, Z_S - 1, x, Y_TOPCORN - 2, Z_S - 1, QP)
        b.f(x, Y_ATTIC + 1, Z_N + 1, x, Y_TOPCORN - 2, Z_N + 1, QP)
    for x in range(CX - 20, CX + 21, 2):
        b.f(x, Y_ATTIC + 2, Z_N + 2, x, Y_TOPCORN - 2, Z_N + 2, Q)
    for x in range(CX - 24, CX + 25, 6):
        b.f(x, Y_ATTIC + 3, Z_N + 3, x + 1, Y_ATTIC + 8, Z_N + 3, BG)
    b.f(CX - 27, Y_TOPCORN - 1, Z_N, CX + 27, Y_TOPCORN, Z_S, QC)
    b.f(CX - 26, Y_TOPCORN + 1, Z_N + 1, CX + 26, Y_TOPCORN + 1, Z_S - 1, QS)
    b.f(CX - 26, Y_TOPCORN + 1, Z_S, CX + 26, Y_TOPCORN + 1, Z_S, GO)
    # ---------- tower masses flanking the arch (unequal heights)
    for sx, top, spire in ((-1, 2006, 2028), (1, 2014, 2031)):
        x1, x2 = sorted((CX + sx * 30, CX + sx * 38))
        b.f(x1, Y_PLAT, Z_N - 2, x2, top - 6, Z_S - 2, Q)
        b.f(x1, Y_PLAT, Z_N - 2, x2, Y_PLAT + 3, Z_S - 2, SB)
        b.f(x1, top - 5, Z_N - 2, x2, top - 5, Z_S - 2, QC)
        for zz in range(Z_N - 2, Z_S - 1, 2):
            b.f(x1, top - 4, zz, x1, top - 1, zz, QP)
            b.f(x2, top - 4, zz, x2, top - 1, zz, QP)
        b.f(x1 + 1, top - 4, Z_N - 2, x2 - 1, top - 1, Z_S - 2, Q)
        b.f(x1, top, Z_N - 2, x2, top, Z_S - 2, QS)
        for yy in (Y_PLAT + 12, Y_PLAT + 22, Y_PLAT + 34):
            for zf in (Z_S - 2, Z_N - 2):
                b.f(x1 + 2, yy, zf, x2 - 2, yy + 3, zf, BG)
        cx, cz = (x1 + x2) // 2, (Z_N + Z_S) // 2
        b.f(cx, top + 1, cz, cx, top + 2, cz, QC)
        b.cone(cx, cz, top + 3, spire - 1, 3.6, 0.6, QW)
        b.s(cx, spire, cz, GO)


def palace(b):
    px = CX
    b.f(px - 24, Y_PLAT, -168, px + 24, Y_PLAT, -140, QS)
    b.f(px - 23, Y_PLAT + 1, -167, px + 23, Y_PLAT + 1, -141, QC)
    b.f(px - 17, Y_PLAT + 2, -162, px + 17, 1994, -142, Q)
    b.f(px - 17, Y_PLAT + 2, -162, px + 17, Y_PLAT + 5, -142, SB)
    b.f(px - 17, 1992, -162, px + 17, 1993, -142, QC)
    for x in range(-14, 15, 3):
        b.f(px + x, Y_PLAT + 3, -141, px + x, 1990, -141, QP)
        b.s(px + x, 1991, -141, QC)
        b.s(px + x, Y_PLAT + 2, -141, QC)
    b.f(px - 18, 1991, -142, px + 18, 1994, -140, QC)
    b.f(px - 18, 1995, -142, px + 18, 1995, -140, QS)
    for xo in (-9, 0, 9):
        for x in range(-2, 3):
            dy = int(math.floor(math.sqrt(max(0.0, 6.0 - x * x))))
            b.f(px + xo + x, Y_PLAT + 2, -143, px + xo + x, Y_PLAT + 6 + dy, -141, 'air')
    # drum + dome
    b.wall_ring(px, -152, 11, 9, 1996, 2005, Q)
    for k in range(0, 360, 30):
        a = math.radians(k)
        b.f(px + int(round(10 * math.cos(a))), 1998, -152 + int(round(10 * math.sin(a))),
            px + int(round(10 * math.cos(a))), 2003, -152 + int(round(10 * math.sin(a))), BG)
    b.ring(px, -152, 12, 10, 2005, 2005, QC)
    top = b.dome(px, -152, 2006, 11, BC, ribs=8, rib_block=GO)
    b.f(px - 1, top, -152, px + 1, top + 1, -152, GO)
    b.s(px, top + 2, -152, GO)
    b.f(px, top + 1, -152, px, 2026, -152, GO)
    for sx in (-1, 1):
        tx = px + sx * 21
        b.cyl(tx, -148, 3, Y_PLAT + 2, 2002, Q)
        b.cyl(tx, -148, 4, 2003, 2003, QC)
        b.cone(tx, -148, 2004, 2024, 3.4, 0.5, QW)
        b.s(tx, 2025, -148, GO)
        b.s(tx, 2026, -148, GO)


def platform_edge_arcade(b):
    z = -92
    b.f(CX - 40, 1944, z - 2, CX + 40, Y_PLAT - 1, z, Q)
    for k in range(-9, 10):
        xc = CX + k * 4
        for x in range(-1, 2):
            dy = int(math.floor(math.sqrt(max(0.0, 3.0 - x * x))))
            b.f(xc + x, 1946, z - 5, xc + x, 1949 + dy, z + 1, 'air')
    for k in range(-9, 10):
        xc = CX + k * 4
        b.f(xc - 2, 1944, z - 1, xc - 2, Y_PLAT - 1, z - 1, QP)
    b.f(CX - 40, Y_PLAT, z - 2, CX + 40, Y_PLAT, z, QC)
    for k in range(-19, 20, 2):
        b.s(CX + k, Y_PLAT + 1, z, QW)


def cross_bridge(b, d=56):
    y = prof(d)
    z = CZ + d
    for sx in (-1, 1):
        b.f(CX + sx * 9, y - 2, z - 3, CX + sx * 12, y + 4, z + 3, Q)
    for x in range(-9, 10):
        dy = int(math.floor(math.sqrt(max(0.0, 81.0 - x * x))))
        b.f(CX + x, y + 4 + dy, z - 3, CX + x, y + 12, z + 3, Q)
        b.f(CX + x, y + 4 + dy, z - 3, CX + x, y + 4 + dy, z + 3, QC)
    b.f(CX - 13, y + 13, z - 4, CX + 13, y + 13, z + 4, QS)
    for x in range(-12, 13, 2):
        b.f(CX + x, y + 14, z - 3, CX + x, y + 18, z - 3, QP)
        b.f(CX + x, y + 14, z + 3, CX + x, y + 18, z + 3, QP)
    b.f(CX - 13, y + 19, z - 4, CX + 13, y + 19, z + 4, QC)
    b.f(CX - 13, y + 20, z - 4, CX + 13, y + 20, z + 4, QS)
    for x in range(-13, 14, 2):
        b.s(CX + x, y + 21, z - 4, QW)
        b.s(CX + x, y + 21, z + 4, QW)
    b.s(CX, y + 22, z - 4, GO)
    b.s(CX, y + 22, z + 4, GO)


def rotunda(b):
    cx, cz = CX - 46, CZ - 10
    b.disc(cx, cz, 13, 1944, 1944, QS)
    b.ring(cx, cz, 13, 12, 1945, 1945, QC)
    for k in range(0, 360, 30):
        a = math.radians(k)
        x = cx + int(round(11 * math.cos(a)))
        z = cz + int(round(11 * math.sin(a)))
        b.f(x, 1945, z, x, 1955, z, QP)
        b.s(x, 1956, z, QC)
    b.f(cx - 12, 1957, cz - 12, cx + 12, 1958, cz + 12, 'quartz_slab')
    b.wall_ring(cx, cz, 11, 9, 1957, 1964, Q)
    b.ring(cx, cz, 12, 10, 1965, 1965, QC)
    top = b.dome(cx, cz, 1966, 10, BC, ribs=8, rib_block=GO)
    b.s(cx, top + 1, cz, GO)
    b.f(cx, top, cz, cx, 1980, cz, GO)


def main():
    b = Builder()
    # clear the crown block so the revised arch geometry is exact
    b.f(CX - 46, Y_PLAT + 1, -118, CX + 46, 2031, -88, 'air')
    b.f(CX - 46, Y_PLAT, -118, CX + 46, Y_PLAT, -88, QS)
    b.flush(CX - 50, -122, CX + 50, -84, 'crown clear')

    b = Builder()
    great_arch(b)
    b.flush(CX - 45, Z_N - 10, CX + 45, Z_S + 10, 'great arch')

    b = Builder()
    palace(b)
    b.flush(CX - 30, -172, CX + 30, -138, 'palace')

    b = Builder()
    platform_edge_arcade(b)
    b.flush(CX - 45, -96, CX + 45, -88, 'platform arcade')

    b = Builder()
    cross_bridge(b, 56)
    b.flush(CX - 18, CZ + 50, CX + 18, CZ + 62, 'bridge')

    b = Builder()
    rotunda(b)
    b.flush(CX - 62, CZ - 26, CX - 30, CZ + 6, 'rotunda')
    print('axis part 2 done')


if __name__ == '__main__':
    main()