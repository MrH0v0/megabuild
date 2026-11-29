"""Batch 4 — the palace precinct behind the Great Arch: temple-front hall, drum + blue dome,
flanking spires, rear rotunda, courtyard terraces.
Run:  python build/batch4_palace.py
"""
import math

from cc import (Builder, CX, CZ, Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, GL, LA, LTH, CF, DK)

Y0 = 1970
PX, PZ = 0, -128          # palace centre


def column(b, x, z, y1, y2, shaft=QP, cap=QC, base=QC):
    b.f(x, y1, z, x, y2, z, shaft)
    b.s(x, y1 - 1, z, base)
    b.s(x, y2 + 1, z, cap)


def dome_with_ribs(b, cx, cz, y0, r, squash=1.0, finial_top=None):
    top = b.dome(cx, cz, y0, r, BC, squash=squash, ribs=8, rib_block=GO, rib_phase=math.pi / 8)
    b.ring(cx, cz, r + 1, r - 1, y0 - 1, y0 - 1, QC)
    b.f(cx - 1, top, cz, cx + 1, top + 1, cz, GO)
    b.s(cx, top + 2, cz, GO)
    if finial_top:
        b.f(cx, top + 1, cz, cx, finial_top, cz, GO)


def main():
    b = Builder()
    # wipe the precinct volume (keeps the plaza floor), then rebuild
    b.f(PX - 24, Y0 + 1, -152, PX + 24, 2031, -115, 'air')
    for z in range(-152, -114):
        dz = z - CZ
        half = int(math.sqrt(max(0.0, 34.0 * 34.0 - dz * dz)))
        b.f(PX - half, Y0, z, PX + half, Y0, z, QS)
    b.flush(PX - 30, -158, PX + 30, -110, 'palace ground')

    b = Builder()

    # ---------------------------------------------------------------- 1. stylobate / courtyard
    b.f(PX - 22, Y0, -146, PX + 22, Y0, -113, QS)
    b.f(PX - 21, Y0 + 1, -145, PX + 21, Y0 + 1, -114, QC)
    b.f(PX - 20, Y0 + 2, -144, PX + 20, Y0 + 2, -115, QS)
    for dz in (-116, -144):                       # steps down to the plaza
        b.f(PX - 8, Y0, dz, PX + 8, Y0 + 1, dz, QC)

    # ---------------------------------------------------------------- 2. main hall
    b.f(PX - 14, Y0 + 3, -138, PX + 14, 2000, -122, Q)
    b.f(PX - 14, Y0 + 3, -138, PX + 14, Y0 + 6, -122, SB)
    b.f(PX - 14, 1994, -138, PX + 14, 1995, -122, QC)
    # blue glass windows down the side walls
    for sx in (-1, 1):
        for zz in range(-136, -124, 5):
            b.f(PX + sx * 14, Y0 + 10, zz, PX + sx * 14, Y0 + 20, zz + 2, BG)
            b.f(PX + sx * 14, 1988, zz, PX + sx * 14, 1992, zz + 2, BG)
    # pilasters on the long walls
    for sx in (-1, 1):
        for zz in range(-137, -121, 4):
            b.f(PX + sx * 14, Y0 + 7, zz, PX + sx * 14, 1993, zz, QP)

    # ---------------------------------------------------------------- 3. temple front (9 columns)
    for i, x in enumerate(range(-12, 13, 3)):
        column(b, PX + x, -119, Y0 + 4, 1992)
        column(b, PX + x, -122, Y0 + 4, 1992)
    b.f(PX - 15, 1993, -124, PX + 15, 1996, -117, QC)      # entablature
    b.f(PX - 16, 1997, -123, PX + 16, 1997, -118, QS)
    b.f(PX - 15, 1998, -122, PX + 15, 1998, -119, GO)      # gold line
    # great door
    b.f(PX - 6, Y0 + 4, -122, PX + 6, Y0 + 16, -122, 'air')
    b.f(PX - 7, Y0 + 4, -122, PX - 7, Y0 + 17, -122, QC)
    b.f(PX + 7, Y0 + 4, -122, PX + 7, Y0 + 17, -122, QC)
    b.f(PX - 6, Y0 + 17, -122, PX + 6, Y0 + 17, -122, QC)
    b.f(PX - 5, Y0 + 4, -123, PX + 5, Y0 + 15, -123, BG)
    b.f(PX - 4, Y0 + 4, -122, PX + 4, Y0 + 14, -122, BG)
    b.f(PX - 6, Y0 + 18, -122, PX + 6, Y0 + 19, -122, GO)

    # ---------------------------------------------------------------- 4. drum + dome
    b.cyl(PX, PZ, 10, 2001, 2001, QC)
    b.wall_ring(PX, PZ, 10, 8, 2002, 2010, Q)
    for k in range(0, 360, 30):                    # drum windows
        a = math.radians(k)
        x, z = PX + int(round(9 * math.cos(a))), PZ + int(round(9 * math.sin(a)))
        b.f(x, 2003, z, x, 2008, z, BG)
    b.ring(PX, PZ, 11, 9, 2011, 2011, QC)
    dome_with_ribs(b, PX, PZ, 2012, 10, squash=0.85, finial_top=2029)

    # small blue cupolas on the hall corners
    for sx in (-1, 1):
        cx, cz = PX + sx * 11, -124
        b.cyl(cx, cz, 3, 2001, 2003, Q)
        b.dome(cx, cz, 2004, 3.0, BC, thick=1, squash=1.0)
        b.s(cx, 2008, cz, GO)

    # ---------------------------------------------------------------- 5. rear rotunda
    b.cyl(PX, -142, 9, Y0 + 3, 2004, Q)
    b.wall_ring(PX, -142, 9, 7, 2005, 2009, QS)
    for k in range(0, 360, 45):
        a = math.radians(k)
        x, z = PX + int(round(8 * math.cos(a))), -142 + int(round(8 * math.sin(a)))
        column(b, x, z, Y0 + 4, 2003)
    b.ring(PX, -142, 10, 8, 2010, 2010, QC)
    dome_with_ribs(b, PX, -142, 2011, 8, squash=0.9, finial_top=2022)

    # ---------------------------------------------------------------- 6. flanking towers
    for sx in (-1, 1):
        tx, tz = PX + sx * 19, -128
        b.cyl(tx, tz, 4, Y0 + 2, 2020, Q)
        b.cyl(tx, tz, 5, 2021, 2022, QC)
        for k in range(0, 360, 60):
            a = math.radians(k)
            x, z = tx + int(round(4 * math.cos(a))), tz + int(round(4 * math.sin(a)))
            b.f(x, Y0 + 8, z, x, Y0 + 16, z, BG)
        b.cone(tx, tz, 2023, 2030, 4.2, 0.6, QW)
        b.s(tx, 2031, tz, GO)

    # ---------------------------------------------------------------- 7. courtyard balustrade + gardens
    for dz in (-113, -145):
        for x in range(-20, 21, 2):
            b.s(PX + x, Y0 + 1, dz, QW)
            b.s(PX + x, Y0 + 2, dz, QW)
            if x % 4 == 0:
                b.s(PX + x, Y0 + 3, dz, QC)
                b.s(PX + x, Y0 + 4, dz, GO)
    b.flush(-30, -150, 30, -108, 'palace')


if __name__ == '__main__':
    main()