"""Batch 8 — polish: conical roofs on the rampart towers, a clean gate arch, facade bands
on the Great Arch, cypress planting on the summit and along the avenues.
Run:  python build/batch8_polish.py
"""
import math

from cc import (Builder, CX, CZ, Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, WA, DK, MO, GR, CF, LA)

Y_WALL = 1930
R_WALL = 100


def cone_roof(b, tx, tz, y_base, dia, top_y):
    b.f(tx - dia - 3, y_base, tz - dia - 3, tx + dia + 3, top_y + 6, tz + dia + 3, 'air')
    b.cyl(tx, tz, dia + 2, y_base, y_base, QC)
    b.cone(tx, tz, y_base + 1, top_y - 1, dia + 1.2, 0.6, BC)
    b.s(tx, top_y, tz, GO)
    b.s(tx, top_y + 1, tz, GO)


def main():
    b = Builder()
    # ---------------------------------------------------------------- 1. towers: cone roofs
    for ang in range(0, 360, 30):
        if ang == 90:
            continue
        tx = CX + int(round(R_WALL * math.cos(math.radians(ang))))
        tz = CZ + int(round(R_WALL * math.sin(math.radians(ang))))
        cone_roof(b, tx, tz, Y_WALL + 15, 4, Y_WALL + 24)
    for sx in (-1, 1):
        a = math.radians(90 + sx * 9)
        tx = CX + int(round(R_WALL * math.cos(a)))
        tz = CZ + int(round(R_WALL * math.sin(a)))
        cone_roof(b, tx, tz, Y_WALL + 19, 5, Y_WALL + 30)

    # ---------------------------------------------------------------- 2. gate arch rebuilt
    gz = CZ + R_WALL
    b.f(CX - 15, Y_WALL, gz - 4, CX + 15, Y_WALL + 26, gz + 4, 'air')
    b.f(CX - 15, Y_WALL, gz - 4, CX + 15, Y_WALL + 15, gz + 4, Q)
    b.f(CX - 15, Y_WALL, gz - 4, CX + 15, Y_WALL + 3, gz + 4, SB)
    # round-headed opening 11 wide, springing 1937
    for x in range(-5, 6):
        dy = int(math.floor(math.sqrt(max(0.0, 30.25 - x * x))))
        b.f(CX + x, Y_WALL, gz - 4, CX + x, Y_WALL + 7 + dy, gz + 4, 'air')
    # archivolt frame on both faces
    for zf in (gz + 4, gz - 4):
        for x in range(-8, 9):
            dy1 = int(math.floor(math.sqrt(max(0.0, 30.25 - x * x))))
            dy2 = int(math.floor(math.sqrt(max(0.0, 72.25 - x * x))))
            b.f(CX + x, Y_WALL + 7 + dy1, zf, CX + x, Y_WALL + 7 + dy2, zf, QC)
    b.f(CX - 1, Y_WALL + 13, gz + 4, CX + 1, Y_WALL + 15, gz + 4, GO)
    # gatehouse above + battlements
    b.f(CX - 13, Y_WALL + 16, gz - 3, CX + 13, Y_WALL + 21, gz + 3, Q)
    b.f(CX - 13, Y_WALL + 16, gz - 3, CX + 13, Y_WALL + 16, gz + 3, SB)
    b.f(CX - 14, Y_WALL + 22, gz - 4, CX + 14, Y_WALL + 22, gz + 4, QC)
    for x in range(-14, 15, 2):
        b.s(CX + x, Y_WALL + 23, gz + 4, QW)
        b.s(CX + x, Y_WALL + 23, gz - 4, QW)
    b.f(CX - 4, Y_WALL + 18, gz + 4, CX + 4, Y_WALL + 20, gz + 4, BG)
    b.f(CX - 4, Y_WALL + 18, gz - 4, CX + 4, Y_WALL + 20, gz - 4, BG)
    b.f(CX - 15, Y_WALL + 22, gz - 6, CX - 15, Y_WALL + 24, gz + 6, QW)
    b.f(CX + 15, Y_WALL + 22, gz - 6, CX + 15, Y_WALL + 24, gz + 6, QW)

    # ---------------------------------------------------------------- 3. Great Arch facade bands
    ZN, ZS = -112, -99
    for y in (1993, 2002, 2010):
        b.f(CX - 21, y, ZS, CX + 21, y, ZS, QC)
        b.f(CX - 21, y, ZN, CX + 21, y, ZN, QC)
    b.f(CX - 21, 1992, ZS + 1, CX - 15, 1992, ZS + 1, GO)
    b.f(CX + 15, 1992, ZS + 1, CX + 21, 1992, ZS + 1, GO)
    # blind niches in the spandrels
    for sx in (-1, 1):
        for k in range(2):
            x = CX + sx * (16 + k * 3)
            b.f(x, 1980, ZS + 1, x, 1988, ZS + 1, QP)
    # gold studs along the crown
    for k in range(-6, 7):
        b.s(CX + k * 3, 2016, ZS + 1, GO)

    # ---------------------------------------------------------------- 4. cypresses
    for k in range(0, 360, 20):
        a = math.radians(k)
        x = CX + int(round(27 * math.cos(a)))
        z = CZ + int(round(27 * math.sin(a)))
        if abs(x) <= 24 and z < -96:        # keep the palace precinct and the arch clear
            continue
        b.f(x - 1, 1971, z - 1, x + 1, 1971, z + 1, MO)
        b.f(x, 1972, z, x, 1977, z, 'dark_oak_log[axis=y]')
        for yy in range(1973, 1978):
            b.disc(x, z, 1, yy, yy, DK)
    for d in range(38, 96, 12):
        for sx in (-1, 1):
            x = CX + sx * 22
            z = CZ + d
            F = 1960 if d < 50 else 1950 if d < 66 else 1940 if d < 84 else 1930
            b.f(x - 1, F + 1, z - 1, x + 1, F + 1, z + 1, MO)
            b.f(x, F + 2, z, x, F + 6, z, 'dark_oak_log[axis=y]')
            for yy in range(F + 3, F + 7):
                b.disc(x, z, 1, yy, yy, DK)

    b.flush(CX - 110, CZ - 160, CX + 110, CZ + 40, 'polish')


if __name__ == '__main__':
    main()