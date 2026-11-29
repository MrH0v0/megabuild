"""v3 priority 1+2 — the summit rebuilt: layered / set-back arch mass with a deep telescoping
soffit, and the plateau filled with side halls, pavilions, stairs and gardens.
Run:  python build/v3_p1.py
"""
import math

from v3core import *          # noqa: F401,F403
from v3core import Builder, CX, CZ, Y_C, Y_T
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, LA, MO, DK, CF, WA, GR)

Z0, Z1 = CZ + 14, CZ + 104          # podium depth (north .. south)
SPRING = Y_C + 18
R_S, R_N = 45, 40                   # opening radius at the south / north face


def carve(b, z, r, y_from, y_to):
    span = int(math.floor(r))
    for x in range(-span, span + 1):
        dy = int(math.floor(math.sqrt(max(0.0, r * r - x * x))))
        b.f(CX + x, y_from, z, CX + x, min(y_to, SPRING + dy), z, 'air')


def main():
    b = Builder()
    # ------------------------------------------------------------------ clear the old summit block
    b.f(CX - 100, Y_C + 1, Z0 - 6, CX + 100, Y_T, Z1 + 8, 'air')
    b.f(CX - 100, Y_C, Z0 - 6, CX + 100, Y_C, Z1 + 8, QS)
    b.flush(CX - 110, Z0 - 12, CX + 110, Z1 + 12, 'summit clear')

    b = Builder()
    # ------------------------------------------------------------------ layered mass
    # podium
    b.f(CX - 88, Y_C, Z0, CX + 88, Y_C + 4, Z1, QC)
    b.f(CX - 86, Y_C + 5, Z0 + 2, CX + 86, Y_C + 5, Z1 - 2, QS)
    # main portal mass
    b.f(CX - 78, Y_C + 6, Z0 + 2, CX + 78, Y_C + 40, Z1 - 2, Q)
    b.f(CX - 78, Y_C + 6, Z0 + 2, CX + 78, Y_C + 9, Z1 - 2, SB)
    b.f(CX - 78, Y_C + 24, Z0 + 2, CX + 78, Y_C + 25, Z1 - 2, QC)
    # set-back storey 1 (colonnade)
    b.f(CX - 66, Y_C + 41, Z0 + 8, CX + 66, Y_C + 56, Z1 - 8, Q)
    for x in range(-64, 65, 4):
        b.f(CX + x, Y_C + 42, Z1 - 9, CX + x, Y_C + 55, Z1 - 9, QP)
        b.f(CX + x, Y_C + 42, Z0 + 9, CX + x, Y_C + 55, Z0 + 9, QP)
    for x in range(-60, 61, 8):
        b.f(CX + x, Y_C + 45, Z0 + 9, CX + x + 2, Y_C + 52, Z0 + 9, BG)
    # set-back storey 2 (ribbed attic)
    b.f(CX - 54, Y_C + 57, Z0 + 14, CX + 54, Y_C + 70, Z1 - 14, Q)
    for x in range(-52, 53, 3):
        b.f(CX + x, Y_C + 58, Z1 - 15, CX + x, Y_C + 69, Z1 - 15, QP)
    b.f(CX - 56, Y_C + 71, Z0 + 12, CX + 56, Y_C + 72, Z1 - 12, QC)
    b.f(CX - 54, Y_C + 73, Z0 + 14, CX + 54, Y_C + 73, Z1 - 14, QS)
    b.f(CX - 54, Y_C + 73, Z1 - 14, CX + 54, Y_C + 73, Z1 - 14, GO)
    # ------------------------------------------------------------------ tunnel + coffered soffit
    for z in range(Z0 + 2, Z1 - 1):
        t = (z - (Z0 + 2)) / float(Z1 - 3 - Z0)
        r = R_N + (R_S - R_N) * t
        carve(b, z, r, Y_C, Y_T)
        if (z - Z0) % 4 == 0:
            span = int(math.floor(r))
            for x in range(-span, span + 1):
                dy = int(math.floor(math.sqrt(max(0.0, r * r - x * x))))
                b.s(CX + x, SPRING + dy, z, QC)
    # archivolt rings on the south face
    for i, (rin, rout, zoff) in enumerate(((R_S, R_S + 3, 1), (R_S + 3, R_S + 7, 2), (R_S + 7, R_S + 12, 3))):
        for x in range(-rout, rout + 1):
            if abs(x) < rin:
                y0 = SPRING + int(math.floor(math.sqrt(max(0.0, rin * rin - x * x))))
            else:
                y0 = SPRING
            y1 = SPRING + int(math.floor(math.sqrt(max(0.0, rout * rout - x * x))))
            if y1 > y0:
                b.f(CX + x, y0, Z1 - 1 + zoff, CX + x, y1, Z1 - 1 + zoff, (QC, QW, Q)[i])
    b.f(CX - 2, SPRING + 40, Z1 + 3, CX + 2, SPRING + 52, Z1 + 3, GO)
    # ------------------------------------------------------------------ flanking tower blocks
    for sx in (-1, 1):
        x1, x2 = sorted((CX + sx * 80, CX + sx * 100))
        b.f(x1, Y_C, Z0 + 20, x2, Y_C + 46, Z1 - 20, Q)
        b.f(x1, Y_C, Z0 + 20, x2, Y_C + 4, Z1 - 20, SB)
        b.f(x1, Y_C + 47, Z0 + 20, x2, Y_C + 48, Z1 - 20, QC)
        for zz in range(Z0 + 22, Z1 - 21, 5):
            for yy in (Y_C + 12, Y_C + 24, Y_C + 34):
                b.f(x1 + 1, yy, zz, x1 + 1, yy + 4, zz + 2, BG)
                b.f(x2 - 1, yy, zz, x2 - 1, yy + 4, zz + 2, BG)
        cx = (x1 + x2) // 2
        cz = (Z0 + Z1) // 2
        b.cyl(cx, cz, 6, Y_C + 49, Y_C + 54, Q)
        b.cone(cx, cz, Y_C + 55, Y_T - 1, 5.0, 0.4, QW)
        b.s(cx, Y_T, cz, GO)
    # ------------------------------------------------------------------ plateau: side halls and pavilions
    for sx in (-1, 1):
        # long colonnaded hall along each flank
        x1, x2 = sorted((CX + sx * 66, CX + sx * 104))
        b.f(x1, Y_C, CZ - 106, x2, Y_C + 22, CZ - 40, Q)
        b.f(x1, Y_C, CZ - 106, x2, Y_C + 3, CZ - 40, SB)
        b.f(x1, Y_C + 23, CZ - 106, x2, Y_C + 23, CZ - 40, QC)
        b.f(x1, Y_C + 24, CZ - 106, x2, Y_C + 24, CZ - 40, QS)
        for zz in range(CZ - 104, CZ - 40, 5):
            b.f(x1, Y_C + 4, zz, x1, Y_C + 20, zz, QP)
            b.f(x1 + 2, Y_C + 7, zz + 1, x1 + 2, Y_C + 16, zz + 3, BG)
        # domed pavilion nearer the arch
        px, pz = CX + sx * 84, CZ - 24
        b.cyl(px, pz, 12, Y_C, Y_C + 16, Q)
        for k in range(0, 360, 45):
            a = math.radians(k)
            b.f(px + int(round(12 * math.cos(a))), Y_C + 5, pz + int(round(12 * math.sin(a))),
                px + int(round(12 * math.cos(a))), Y_C + 12, pz + int(round(12 * math.sin(a))), BG)
        b.ring(px, pz, 13, 11, Y_C + 17, Y_C + 17, QC)
        top = b.dome(px, pz, Y_C + 18, 11, BC, ribs=8, rib_block=GO)
        b.s(px, top + 1, pz, GO)
        # stairs down the plateau edge
        for i in range(10):
            zz = CZ - 112 - i
            b.f(CX + sx * 40 - 8, Y_C - i - 1, zz, CX + sx * 40 + 8, Y_C - i, zz, QS)
    b.flush(CX - 120, CZ - 130, CX + 120, Z1 + 10, 'summit p1')
    print('p1/p2 done')


if __name__ == '__main__':
    main()