"""Batch 3 — the Great Arch: a colossal pierced frontispiece with a telescoping
archivolt frame, an open attic arcade, and two needle-spire towers behind it.
Base y=1970, crown y=2031.   Run:  python build/batch3_arch.py
"""
import math

from cc import (Builder, CX, CZ, Q, QS, QC, QP, QW, SB, BC, BG, GO, LP)

Y0 = 1970
SPRING = 1994
R_IN = 13                       # opening half width (opening 27 wide)
Y_APEX = SPRING + R_IN          # 2007
Y_WALL_TOP = 2014
Y_ATTIC = 2015
Y_CROWN = 2029
ZN, ZS = -112, -99              # north / south faces of the frontispiece
W = 21                          # half width


def carve_portal(b, z1, z2, r_in, spring, y_from, y_to, cx=CX):
    """Cut a round-headed opening: rectangle below the springing + semicircle above."""
    for x in range(-r_in, r_in + 1):
        dy = math.floor(math.sqrt(max(0.0, r_in * r_in - x * x)))
        top = spring + (dy - 1 if dy > 0 else -1)
        if top >= y_from:
            b.f(cx + x, y_from, z1, cx + x, min(top, y_to), z2, 'air')


def ring_band(b, r_in, r_out, spring, z1, z2, mat, cx=CX):
    """Annular band around a semicircular arch, built column by column (no diagonal gaps)."""
    for x in range(-int(r_out), int(r_out) + 1):
        if abs(x) < r_in:
            y0 = spring + int(math.floor(math.sqrt(max(0.0, r_in * r_in - x * x))))
        else:
            y0 = spring
        y1 = spring + int(math.floor(math.sqrt(max(0.0, r_out * r_out - x * x))))
        if y1 >= y0:
            b.f(cx + x, y0, z1, cx + x, y1, z2, mat)


def main():
    b = Builder()
    # clean slate for the monument volume, plaza floor restored
    b.f(CX - 30, Y0 + 1, -122, CX + 30, 2031, -92, 'air')
    for z in range(-122, -91):
        dz = z - CZ
        half = int(math.sqrt(max(0.0, 34.0 * 34.0 - dz * dz)))
        b.f(CX - half, Y0, z, CX + half, Y0, z, QS)
    b.flush(CX - 40, -130, CX + 40, -85, 'arch ground')

    b = Builder()
    # ---------------------------------------------------------------- 1. frontispiece
    b.f(CX - W, Y0 + 1, ZN, CX + W, Y_WALL_TOP, ZS, Q)
    b.f(CX - W, Y0 + 1, ZN, CX + W, Y0 + 4, ZS, SB)
    b.f(CX - W, 1990, ZN, CX + W, 1991, ZS, QC)
    carve_portal(b, ZN, ZS, R_IN, SPRING, Y0, Y_APEX)

    # ---------------------------------------------------------------- 2. telescoping archivolt (south)
    ring_band(b, 18, 21, SPRING, ZS + 1, ZS + 2, Q)
    ring_band(b, 15, 18, SPRING, ZS + 1, ZS + 3, QW)
    ring_band(b, R_IN, 15, SPRING, ZS + 1, ZS + 4, QC)
    # north face frame
    ring_band(b, 15, 21, SPRING, ZN - 1, ZN - 2, Q)
    ring_band(b, R_IN, 15, SPRING, ZN - 1, ZN - 2, QC)
    # gold keystone + springing blocks
    b.f(CX - 1, Y_APEX - 1, ZS + 1, CX + 1, Y_APEX + 5, ZS + 4, GO)
    b.f(CX - 1, Y_APEX - 1, ZN - 2, CX + 1, Y_APEX + 4, ZN - 1, GO)
    for sx in (-1, 1):
        b.f(CX + sx * 14, SPRING - 3, ZS + 1, CX + sx * 17, SPRING - 1, ZS + 1, GO)
        b.f(CX + sx * 14, SPRING - 3, ZN - 2, CX + sx * 17, SPRING - 1, ZN - 2, GO)
        # blue glass spandrels
        b.f(CX + sx * 17, Y0 + 12, ZS + 1, CX + sx * 20, Y0 + 21, ZS + 1, BG)
        b.f(CX + sx * 17, Y0 + 12, ZN - 2, CX + sx * 20, Y0 + 21, ZN - 2, BG)
        # pier pilasters on the south face
        for xx in (15, 18):
            b.f(CX + sx * xx, Y0 + 6, ZS + 1, CX + sx * xx, SPRING - 4, ZS + 1, QP)
            b.f(CX + sx * xx, SPRING - 4, ZS + 1, CX + sx * xx, SPRING - 3, ZS + 1, QC)

    # ---------------------------------------------------------------- 3. attic arcade
    b.f(CX - 20, Y_ATTIC, ZN + 1, CX + 20, Y_CROWN - 2, ZN + 1, Q)       # back plate
    b.f(CX - 20, Y_ATTIC, ZN + 2, CX + 20, Y_ATTIC + 1, ZN + 2, Q)
    for x in range(CX - 20, CX + 21, 3):
        b.f(x, Y_ATTIC + 2, ZS - 1, x, Y_CROWN - 2, ZS - 1, QP)
        b.f(x - 1, Y_ATTIC + 1, ZS - 1, x + 1, Y_ATTIC + 1, ZS - 1, QC)
        b.f(x - 1, Y_CROWN - 1, ZS - 1, x + 1, Y_CROWN - 1, ZS - 1, QC)
    for x in range(CX - 18, CX + 19, 6):
        b.f(x, Y_ATTIC + 5, ZN + 2, x + 1, Y_ATTIC + 10, ZN + 2, BG)
    b.f(CX - W - 1, Y_CROWN, ZN - 1, CX + W + 1, Y_CROWN + 1, ZS + 1, QC)   # crown cornice
    b.f(CX - W, Y_CROWN + 2, ZN, CX + W, Y_CROWN + 2, ZS, QS)
    b.f(CX - W, Y_CROWN + 2, ZS, CX + W, Y_CROWN + 2, ZS, GO)     # gilded top rail
    # side pilasters of the frontispiece
    for sx in (-1, 1):
        for zz in (ZS + 1,):
            b.f(CX + sx * W, Y0 + 6, zz, CX + sx * W, Y_WALL_TOP, zz, QP)

    # ---------------------------------------------------------------- 4. twin towers behind
    for sx in (-1, 1):
        x1, x2 = sorted((CX + sx * 22, CX + sx * 28))
        b.f(x1, Y0 + 1, -118, x2, Y0 + 5, -110, QC)
        b.f(x1 + 1, Y0 + 6, -117, x2 - 1, 2014, -111, Q)
        b.f(x1 - 1, 2015, -118, x2 + 1, 2016, -110, QC)
        b.f(x1 + 1, 2017, -117, x2 - 1, 2020, -111, Q)
        b.f(x1 - 1, 2021, -118, x2 + 1, 2022, -110, QC)
        for (xa, za) in ((x1 + 1, -117), (x1 + 1, -111), (x2 - 1, -117), (x2 - 1, -111)):
            b.f(xa, Y0 + 6, za, xa, 2020, za, QP)
        for yy in (Y0 + 9, Y0 + 15, 2005):
            b.f(x1 + 2, yy, -111, x2 - 2, yy + 3, -111, BG)
            b.f(x1 + 2, yy, -117, x2 - 2, yy + 3, -117, BG)
        cx, cz = (x1 + x2) // 2, -114
        b.cone(cx, cz, 2023, 2029, 3.6, 0.8, QW)
        b.cone(cx, cz, 2029, 2030, 1.4, 0.3, GO)
        b.s(cx, 2031, cz, GO)

    b.flush(CX - 40, -130, CX + 40, -85, 'great arch')


if __name__ == '__main__':
    main()