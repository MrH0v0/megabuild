"""Batch 7 — the outer rampart: curtain wall with merlons, twelve drum towers, the south
gatehouse, the viaduct bridge to a watch-tower outcrop, and contained water cascades.
Run:  python build/batch7_wall.py
"""
import math

from cc import (Builder, CX, CZ, Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, WA, CA, AN, TU, ST,
                DK, MO, GR, LTH, LA)

Y_WALL = 1930
R_WALL = 100
TOP = 1945
GATE_HALF = 7


def tower(b, ang, radius, y0, h, roof=True, dia=4):
    tx = CX + int(round(radius * math.cos(math.radians(ang))))
    tz = CZ + int(round(radius * math.sin(math.radians(ang))))
    b.cyl(tx, tz, dia, y0, y0 + h, Q)
    b.cyl(tx, tz, dia + 1, y0, y0 + 3, SB)
    b.cyl(tx, tz, dia + 2, y0 + h + 1, y0 + h + 1, QC)
    for k in range(0, 360, 90):
        a = math.radians(k)
        x = tx + int(round(dia * math.cos(a)))
        z = tz + int(round(dia * math.sin(a)))
        b.f(x, y0 + h - 4, z, x, y0 + h - 2, z, BG)
    if roof:
        b.dome(tx, tz, y0 + h + 2, dia + 1.2, BC, ribs=6, rib_block=GO)
        b.s(tx, y0 + h + 8, tz, GO)
    else:
        b.cyl(tx, tz, dia + 1, y0 + h + 2, y0 + h + 2, QS)
    return tx, tz


def main():
    b = Builder()

    # ---------------------------------------------------------------- 1. curtain wall
    b.ring(CX, CZ, R_WALL + 2, R_WALL - 2, Y_WALL, TOP, Q)
    b.ring(CX, CZ, R_WALL + 3, R_WALL - 2, Y_WALL, Y_WALL + 4, SB)
    b.ring(CX, CZ, R_WALL + 1, R_WALL - 1, TOP + 1, TOP + 1, QC)
    b.ring(CX, CZ, R_WALL, R_WALL - 1, 1938, 1939, BC)      # blue frieze
    # parapet + merlons
    b.ring(CX, CZ, R_WALL + 1, R_WALL - 1, TOP + 2, TOP + 2, QS)
    for k in range(0, 720):
        a = 2 * math.pi * k / 720
        if k % 3:
            continue
        x = CX + int(round((R_WALL + 1) * math.cos(a)))
        z = CZ + int(round((R_WALL + 1) * math.sin(a)))
        b.f(x, TOP + 3, z, x, TOP + 4, z, QW)
    # arrow slits / windows on the inner face
    for k in range(0, 360, 9):
        a = math.radians(k)
        x = CX + int(round((R_WALL - 2) * math.cos(a)))
        z = CZ + int(round((R_WALL - 2) * math.sin(a)))
        if abs(x - CX) <= GATE_HALF + 3 and z > CZ:
            continue
        b.f(x, Y_WALL + 8, z, x, Y_WALL + 10, z, BG)

    # ---------------------------------------------------------------- 2. drum towers
    for ang in range(0, 360, 30):
        if ang == 90:
            continue
        tower(b, ang, R_WALL, Y_WALL, 14, roof=True, dia=4)

    # ---------------------------------------------------------------- 3. south gatehouse
    gx1, gx2 = CX - GATE_HALF - 1, CX + GATE_HALF + 1
    # cut the gate opening through the wall
    for x in range(CX - GATE_HALF, CX + GATE_HALF + 1):
        dy = int(math.sqrt(max(0.0, GATE_HALF * GATE_HALF - (x - CX) ** 2)))
        b.f(x, Y_WALL, CZ + R_WALL - 3, x, Y_WALL + 8 + dy, CZ + R_WALL + 3, 'air')
    # gatehouse block above the opening
    b.f(gx1, Y_WALL + 12, CZ + R_WALL - 3, gx2, TOP + 4, CZ + R_WALL + 3, Q)
    b.f(gx1, Y_WALL + 12, CZ + R_WALL - 3, gx2, Y_WALL + 13, CZ + R_WALL + 3, SB)
    b.f(gx1 - 1, TOP + 5, CZ + R_WALL - 4, gx2 + 1, TOP + 5, CZ + R_WALL + 4, QC)
    b.f(gx1, Y_WALL + 15, CZ + R_WALL - 4, gx2, Y_WALL + 18, CZ + R_WALL - 4, BG)
    b.f(gx1, Y_WALL + 15, CZ + R_WALL + 4, gx2, Y_WALL + 18, CZ + R_WALL + 4, BG)
    b.f(CX - 2, TOP + 6, CZ + R_WALL, CX + 2, TOP + 7, CZ + R_WALL, GO)
    for sx in (-1, 1):
        tower(b, 90 + sx * 9, R_WALL, Y_WALL, 18, roof=True, dia=5)

    # ---------------------------------------------------------------- 4. viaduct to the outcrop
    z_gate = CZ + R_WALL                 # -20
    z_end = CZ + 144                     # +24
    deck = Y_WALL
    b.f(CX - 8, deck, z_gate, CX + 8, deck, z_end, QS)
    b.f(CX - 8, deck - 1, z_gate, CX + 8, deck - 1, z_end, QC)
    for sx in (-1, 1):                   # balustrades
        for z in range(z_gate, z_end + 1, 1):
            b.s(CX + sx * 8, deck + 1, z, QW)
            b.s(CX + sx * 8, deck + 2, z, QW)
            if z % 4 == 0:
                b.s(CX + sx * 8, deck + 3, z, QC)
                b.s(CX + sx * 8, deck + 4, z, GO)
    # piers + arches below the deck
    for zp in (z_gate + 4, z_gate + 14, z_end - 4):
        b.f(CX - 6, deck - 18, zp - 1, CX + 6, deck - 1, zp + 1, Q)
        b.f(CX - 7, deck - 20, zp - 2, CX + 7, deck - 17, zp + 2, SB)
        for sx in (-1, 1):
            b.f(CX + sx * 7, deck - 2, zp - 2, CX + sx * 7, deck + 1, zp + 2, SB)
    for (za, zb) in ((z_gate + 4, z_gate + 14), (z_gate + 14, z_end - 4)):
        for z in range(za + 2, zb - 1):
            t = (z - za) / float(zb - za)
            hgt = int(round(14 * math.sin(math.pi * t)))
            b.f(CX - 6, deck - 1 - hgt, z, CX + 6, deck - 1, z, Q)
            b.f(CX - 6, deck - 1 - hgt, z, CX + 6, deck - 1 - hgt, z, QC)

    # ---------------------------------------------------------------- 5. outcrop + watch tower
    ox, oz = CX, CZ + 152
    for y in range(1888, deck):
        t = (deck - y) / 42.0
        rad = 17 * (1 - t) ** 0.5
        if rad < 1:
            b.f(ox - 1, y, oz, ox + 1, y, oz, CA)
            continue
        b.disc(ox, oz, rad, y, y, CA if y > deck - 4 else TU)
    b.disc(ox, oz, 17, deck - 1, deck - 1, ST)
    b.disc(ox, oz, 16, deck, deck, GR)
    b.disc(ox, oz, 6, deck, deck, QS)
    # watch tower
    b.cyl(ox, oz + 8, 3, deck + 1, deck + 14, Q)
    b.cyl(ox, oz + 8, 4, deck + 15, deck + 15, QC)
    for k in range(0, 360, 90):
        a = math.radians(k)
        b.f(ox + int(round(3 * math.cos(a))), deck + 8, oz + 8 + int(round(3 * math.sin(a))),
            ox + int(round(3 * math.cos(a))), deck + 10, oz + 8 + int(round(3 * math.sin(a))), BG)
    b.dome(ox, oz + 8, deck + 16, 3.4, BC, ribs=4, rib_block=GO)
    b.s(ox, deck + 21, oz + 8, GO)

    b.flush(CX - 112, CZ - 112, CX + 112, CZ + 70, 'rampart')

    # ---------------------------------------------------------------- 6. summit fountain
    b = Builder()
    b.disc(CX, CZ, 6, 1970, 1970, WA)
    b.ring(CX, CZ, 7, 6, 1971, 1971, QC)
    b.f(CX, 1971, CZ, CX, 1975, CZ, WA)          # jet
    b.f(CX - 1, 1976, CZ, CX + 1, 1976, CZ, BC)
    b.s(CX, 1977, CZ, GO)
    for k in range(8):                            # water spokes to the plaza edge
        a = math.pi * 2 * k / 8
        for rr in range(7, 30):
            x = CX + int(round(rr * math.cos(a)))
            z = CZ + int(round(rr * math.sin(a)))
            b.s(x, 1970, z, WA if rr % 2 else LP)
    b.flush(CX - 35, CZ - 35, CX + 35, CZ + 35, 'fountain')


if __name__ == '__main__':
    main()