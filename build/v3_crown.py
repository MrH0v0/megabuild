"""v3 batch C — the summit: palace mass behind the arch, integrated tower flanks,
arcaded precinct ring on the plateau, gardens.
Run:  python build/v3_crown.py
"""
import math

from v3core import *          # noqa: F401,F403
from v3core import Builder, CX, CZ, Y_C, Y_T, R0
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, LA, MO, DK, CF, WA)

Z_ARCH_N, Z_ARCH_S = CZ + 30, CZ + 96


def tower(b, tx, tz, y0, top, spire):
    b.cyl(tx, tz, 9, y0, top, Q)
    b.cyl(tx, tz, 10, y0, y0 + 4, SB)
    b.cyl(tx, tz, 10, top + 1, top + 1, QC)
    for yy in (y0 + 18, y0 + 30, y0 + 42):
        for k in range(0, 360, 90):
            a = math.radians(k)
            b.f(tx + int(round(9 * math.cos(a))), yy, tz + int(round(9 * math.sin(a))),
                tx + int(round(9 * math.cos(a))), yy + 3, tz + int(round(9 * math.sin(a))), BG)
    b.cone(tx, tz, top + 2, spire - 1, 7.0, 0.6, QW)
    b.s(tx, spire, tz, GO)


def main():
    b = Builder()
    # ---- palace mass behind the arch
    b.f(CX - 52, Y_C, CZ - 98, CX + 52, Y_C + 4, CZ - 18, SB)
    b.f(CX - 52, Y_C + 1, CZ - 98, CX + 52, Y_C + 34, CZ - 18, Q)
    b.f(CX - 52, Y_C + 34, CZ - 98, CX + 52, Y_C + 35, CZ - 18, QC)
    b.f(CX - 54, Y_C + 36, CZ - 100, CX + 54, Y_C + 36, CZ - 16, QS)
    # front colonnade facing the arch
    for x in range(-48, 49, 5):
        b.f(CX + x, Y_C + 5, CZ - 18, CX + x, Y_C + 30, CZ - 18, QP)
        b.s(CX + x, Y_C + 31, CZ - 18, QC)
    b.f(CX - 50, Y_C + 31, CZ - 19, CX + 50, Y_C + 33, CZ - 17, QC)
    # windows
    for x in range(-46, 47, 6):
        b.f(CX + x, Y_C + 8, CZ - 98, CX + x + 2, Y_C + 20, CZ - 98, BG)
    for z in range(CZ - 92, CZ - 26, 6):
        b.f(CX - 52, Y_C + 8, z, CX - 52, Y_C + 20, z + 2, BG)
        b.f(CX + 52, Y_C + 8, z, CX + 52, Y_C + 20, z + 2, BG)
    # ---- central dome on a drum
    b.wall_ring(CX, CZ - 60, 24, 21, Y_C + 36, Y_C + 48, Q)
    for k in range(0, 360, 30):
        a = math.radians(k)
        b.f(CX + int(round(22 * math.cos(a))), Y_C + 40, CZ - 60 + int(round(22 * math.sin(a))),
            CX + int(round(22 * math.cos(a))), Y_C + 46, CZ - 60 + int(round(22 * math.sin(a))), BG)
    b.ring(CX, CZ - 60, 25, 22, Y_C + 49, Y_C + 49, QC)
    top = b.dome(CX, CZ - 60, Y_C + 50, 23, BC, ribs=8, rib_block=GO)
    b.f(CX - 2, top, CZ - 60, CX + 2, top + 2, CZ - 60, GO)
    b.f(CX, top - 1, CZ - 60, CX, 2028, CZ - 60, GO)
    # ---- corner spires of the palace
    for sx in (-1, 1):
        for zz in (CZ - 94, CZ - 24):
            tower(b, CX + sx * 44, zz, Y_C, Y_C + 42, 2028)
    # ---- towers flanking the arch, tied into the summit block
    for sx in (-1, 1):
        tower(b, CX + sx * 92, CZ + 60, Y_C, Y_C + 54, 2031)
        b.f(CX + sx * 78, Y_C, CZ + 32, CX + sx * 84, Y_C + 40, CZ + 94, Q)
    # ---- precinct ring on the plateau edge
    for k in range(0, 360, 4):
        a = math.radians(k)
        x = CX + int(round(112 * math.cos(a)))
        z = CZ + int(round(112 * math.sin(a)))
        if abs(x - CX) < 100 and z > CZ + 20:      # keep the arch approach clear
            continue
        b.f(x, Y_C + 1, z, x, Y_C + 13, z, QP)
        b.s(x, Y_C + 14, z, QC)
    for k in range(0, 360, 4):
        a = math.radians(k)
        x = CX + int(round(113 * math.cos(a)))
        z = CZ + int(round(113 * math.sin(a)))
        if abs(x - CX) < 100 and z > CZ + 20:
            continue
        b.f(x, Y_C + 15, z, x, Y_C + 15, z, QC)
    # ---- gardens in the plateau corners
    for (gx, gz) in ((-90, -100), (90, -100), (-95, CZ - 10), (95, CZ - 10)):
        for dx in range(-8, 9, 2):
            for dz in range(-8, 9, 2):
                b.s(gx + dx, Y_C, gz + dz, MO)
    b.flush(CX - 130, CZ - 130, CX + 130, CZ + 130, 'crown v3')
    print('v3 crown done')


if __name__ == '__main__':
    main()