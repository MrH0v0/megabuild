"""Batch 2 — terraced plateaus: paving, retaining walls with pilasters + windows,
balustrades with gold finials, summit plaza inlay, and the four radial stairways.
Run:  python build/batch2_terraces.py
"""
import math

from cc import (Builder, CX, CZ, Y_OUT, TIERS, Q, QS, QC, QP, QW, SB, PA, BC, BG, GO, LP)

AVE_HALF = 9           # main (south) processional avenue half width
SIDE_HALF = 5          # north / east / west stairways half width
Y_SUMMIT = 1970
Y_CUT = 1976           # everything above the walking surface inside a corridor is cut to this


def prof(d):
    """Walking surface height at distance d from the city centre, along any radial avenue."""
    if d <= 34:
        return 1970
    if d <= 50:
        return 1970 - int(round((d - 34) * 10.0 / 16))
    if d <= 66:
        return 1960 - int(round((d - 50) * 10.0 / 16))
    if d <= 84:
        return 1950 - int(round((d - 66) * 10.0 / 18))
    if d <= 96:
        return 1940 - int(round((d - 84) * 10.0 / 12))
    return 1930


def in_ave(x, z, margin=1):
    dx = x - CX
    dz = z - CZ
    if abs(dx) <= AVE_HALF + margin and dz >= 0:
        return True
    if abs(dx) <= SIDE_HALF + margin and dz <= 0:
        return True
    if abs(dz) <= SIDE_HALF + margin and dx >= 0:
        return True
    if abs(dz) <= SIDE_HALF + margin and dx <= 0:
        return True
    return False


def corridor(b, axis, half, d_from, d_to):
    """Cut + rebuild one radial stairway. axis: 'south'|'north'|'east'|'west'."""
    for d in range(d_from, d_to + 1):
        y = prof(d)
        if axis == 'south':
            z = CZ + d; x1, x2, z1, z2 = CX - half, CX + half, z, z
        elif axis == 'north':
            z = CZ - d; x1, x2, z1, z2 = CX - half, CX + half, z, z
        elif axis == 'east':
            x = CX + d; x1, x2, z1, z2 = x, x, CZ - half, CZ + half
        else:
            x = CX - d; x1, x2, z1, z2 = x, x, CZ - half, CZ + half
        b.f(x1, y + 1, z1, x2, Y_CUT, z2, 'air')
        if y > Y_OUT:
            b.f(x1, Y_OUT, z1, x2, y - 1, z2, Q)
        b.f(x1, y, z1, x2, y, z2, QS)


def main():
    b = Builder()

    # ---------------------------------------------------------------- 1. city floor
    b.disc(CX, CZ, 96, Y_OUT, Y_OUT, QS)
    for k in range(0, 360, 15):                       # radial paving spokes
        a = math.radians(k)
        for rr in range(80, 97):
            x = CX + int(round(rr * math.cos(a)))
            z = CZ + int(round(rr * math.sin(a)))
            b.s(x, Y_OUT, z, PA)
    for rr in (84, 90):                                # inlay rings
        b.ring(CX, CZ, rr, rr - 1, Y_OUT, Y_OUT, BC)

    # ---------------------------------------------------------------- 2. tier mass + facades
    for r, floor in TIERS:
        b.cyl(CX, CZ, r, Y_OUT, floor - 1, Q)
        b.disc(CX, CZ, r, floor, floor, QS)
        b.ring(CX, CZ, r, r - 1, Y_OUT, Y_OUT + 5, SB)          # stone base course
        b.ring(CX, CZ, r, r - 1, floor - 3, floor - 2, BC)      # blue frieze
        b.ring(CX, CZ, r + 1, r, floor - 1, floor - 1, QC)      # cornice
        # pilasters with gold capitals
        steps = max(16, int(2 * math.pi * r / 9))
        for k in range(steps):
            a = 2 * math.pi * k / steps
            x = CX + int(round(r * math.cos(a)))
            z = CZ + int(round(r * math.sin(a)))
            if in_ave(x, z):
                continue
            b.column(x, z, Y_OUT + 6, floor - 4, QP)
            b.s(x, floor - 4, z, GO)
        # blue glass windows
        for k in range(0, 360, 11):
            a = math.radians(k)
            x = CX + int(round(r * math.cos(a)))
            z = CZ + int(round(r * math.sin(a)))
            if in_ave(x, z):
                continue
            b.f(x, floor - 7, z, x, floor - 4, z, BG)
        # balustrade with gold finials
        rr = r - 1
        n = max(24, int(2 * math.pi * rr / 3))
        for k in range(n):
            a = 2 * math.pi * k / n
            x = CX + int(round(rr * math.cos(a)))
            z = CZ + int(round(rr * math.sin(a)))
            if in_ave(x, z):
                continue
            b.s(x, floor + 1, z, QW)
            b.s(x, floor + 2, z, QW)
            if k % 3 == 0:
                b.s(x, floor + 3, z, QC)
                b.s(x, floor + 4, z, GO)

    # ---------------------------------------------------------------- 3. summit plaza inlay
    y = Y_SUMMIT
    for i, rr in enumerate(range(6, 30, 4)):
        b.ring(CX, CZ, rr, rr - 1, y, y, [BC, LP, BC, QW, LP, BC][i % 6])
    b.ring(CX, CZ, 8, 7, y, y + 1, QC)                # fountain kerb (water later)
    b.disc(CX, CZ, 7, y, y, QS)
    for k in range(0, 360, 30):
        a = math.radians(k)
        for rr in range(9, 30):
            b.s(CX + int(round(rr * math.cos(a))), y, CZ + int(round(rr * math.sin(a))), PA)

    # ---------------------------------------------------------------- 4. avenues
    corridor(b, 'south', AVE_HALF, 10, 100)
    for axis in ('north', 'east', 'west'):
        corridor(b, axis, SIDE_HALF, 10, 100)
    # blue inlay strips along the main avenue
    for d in range(10, 100):
        z = CZ + d
        yy = prof(d)
        if d % 4 in (0, 1):
            b.s(CX - AVE_HALF, yy, z, BC)
            b.s(CX + AVE_HALF, yy, z, BC)

    b.flush(CX - 120, CZ - 130, CX + 120, CZ + 120, 'terraces')


if __name__ == '__main__':
    main()