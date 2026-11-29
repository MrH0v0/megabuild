"""Batch 5 — the processional avenue: continuous grand stair, street-face relief,
arcaded terrace houses lining both sides, a gallery bridge over the street, banners + lamps.
Run:  python build/batch5_avenue.py
"""
import math

from cc import (Builder, CX, CZ, prof, terrace_floor, Q, QS, QC, QP, QW, SB, BC, BG, GO,
                LP, LTH, LA, PA, SST, QST)

AVE_HALF = 9
SIDE_HALF = 5


def carve_corridor(b, axis, half, d_from, d_to):
    for d in range(d_from, d_to + 1):
        y = prof(d)
        if axis == 'south':
            x1, x2, z1, z2 = CX - half, CX + half, CZ + d, CZ + d
        elif axis == 'north':
            x1, x2, z1, z2 = CX - half, CX + half, CZ - d, CZ - d
        elif axis == 'east':
            x1, x2, z1, z2 = CX + d, CX + d, CZ - half, CZ + half
        else:
            x1, x2, z1, z2 = CX - d, CX - d, CZ - half, CZ + half
        b.f(x1, y + 1, z1, x2, 1976, z2, 'air')
        if y > 1930:
            b.f(x1, 1930, z1, x2, y - 1, z2, Q)
        b.f(x1, y, z1, x2, y, z2, QS)


def house(b, sx, d0, d1, F, R, wide=11, h=12, dome=False):
    """An arcaded terrace house facing the avenue. d0..d1 along the avenue; footprint kept inside
    the terrace disc of radius R so nothing overhangs the terrace below."""
    xm = int(math.sqrt(max(0.0, R * R - d1 * d1))) - 1
    width = min(wide, xm - 10)
    if width < 3:
        return
    x_in = CX + sx * 10
    x_out = CX + sx * (10 + width)
    x1, x2 = sorted((x_in, x_out))
    z1, z2 = CZ + d0, CZ + d1
    b.f(x1, F, z1, x2, F + h, z2, Q)
    b.f(x1, F, z1, x2, F + 2, z2, SB)
    # arcade on the street face: round-headed openings recessed into the wall
    n_arch = max(1, (d1 - d0 - 1) // 2)
    for k in range(n_arch):
        zc = z1 + 1 + k * 2
        for o in range(-1, 2):
            dy = int(math.floor(math.sqrt(max(0.0, 4.0 - o * o))))
            top = F + 4 + dy
            b.f(x_in, F + 1, zc + o, x_in + sx, top, zc + o, 'air')
    # windows above the arcade
    for zz in range(z1 + 1, z2, 3):
        b.f(x_in, F + 7, zz, x_in, F + 9, zz, BG)
        b.f(x_in, F + 10, zz, x_in, F + 10, zz, QC)
    # cornice + roof balustrade
    b.f(x1, F + h + 1, z1, x2, F + h + 1, z2, QC)
    for zz in range(z1, z2 + 1, 2):
        b.s(x_in, F + h + 2, zz, QW)
        b.s(x_in, F + h + 3, zz, QC if zz % 4 == 0 else QW)
    b.f(x1, F + h + 2, z2, x2, F + h + 2, z2, QW)
    # a blue domelet on some roofs
    if dome:
        cx = (x1 + x2) // 2
        cz = (z1 + z2) // 2
        b.cyl(cx, cz, 4, F + h + 2, F + h + 3, Q)
        b.dome(cx, cz, F + h + 4, 4.0, BC, ribs=6, rib_block=GO)
        b.s(cx, F + h + 9, cz, GO)
    # banner hung in the street
    zz = (z1 + z2) // 2
    b.f(x_in - sx, F + 8, zz - 1, x_in - sx, F + 13, zz, BC)
    b.s(x_in - sx, F + 9, zz, GO)
    b.s(x_in - sx, F + 12, zz, GO)


def main():
    b = Builder()
    # re-cut the four avenues with the final profile (flights + landings)
    carve_corridor(b, 'south', AVE_HALF, 34, 96)
    for axis in ('north', 'east', 'west'):
        carve_corridor(b, axis, SIDE_HALF, 34, 96)
    b.flush(CX - 100, CZ - 100, CX + 100, CZ + 100, 'avenue')

    b = Builder()
    # clear the frontage strips band by band (keep each terrace floor)
    for (d0, d1, R) in ((36, 50, 50), (50, 66, 66), (66, 84, 84), (84, 96, 96)):
        F = terrace_floor(d0 + 1)
        for sx in (-1, 1):
            xa, xb = sorted((CX + sx * 10, CX + sx * 22))
            b.f(xa, F + 1, CZ + d0, xb, 2031, CZ + d1, 'air')
    b.flush(CX - 30, CZ + 30, CX + 30, CZ + 100, 'frontage clear')

    b = Builder()
    # ---- street face relief on the main avenue
    for sx in (-1, 1):
        for d in range(36, 97):
            y = prof(d)
            b.s(CX + sx * 10, y + 1, CZ + d, BC)
            b.s(CX + sx * 10, y + 2, CZ + d, BC)
            if d % 6 == 0:
                b.f(CX + sx * 10, y + 1, CZ + d, CX + sx * 10, y + 12, CZ + d, QP)
            if d % 12 == 0:
                b.s(CX + sx * 9, y + 9, CZ + d, LTH)

    # ---- houses lining the avenue, one row per terrace band and side
    for sx in (-1, 1):
        for (d0, d1, R) in ((36, 50, 50), (50, 66, 66), (66, 84, 84), (84, 96, 96)):
            F = terrace_floor(d0 + 1)
            d = d0 + 1
            i = 0
            while d + 4 <= d1 - 1:
                house(b, sx, d, d + 4, F, R, wide=11 + (i % 2) * 2,
                      h=10 + (i % 3), dome=False)
                d += 5
                i += 1

    # ---- gallery bridge over the street at d = 58
    d = 58
    y = prof(d)
    for sx in (-1, 1):
        b.f(CX + sx * 8, y, CZ + d - 3, CX + sx * 10, y + 10, CZ + d + 3, Q)
    for x in range(-8, 9):
        dy = int(math.floor(math.sqrt(max(0.0, 64.0 - x * x))))
        b.f(CX + x, y + 3 + dy, CZ + d - 3, CX + x, y + 10, CZ + d + 3, Q)
        b.f(CX + x, y + 3 + dy, CZ + d - 3, CX + x, y + 3 + dy, CZ + d + 3, QC)
    b.f(CX - 11, y + 11, CZ + d - 4, CX + 11, y + 11, CZ + d + 4, QS)
    for x in range(-11, 12, 2):
        b.s(CX + x, y + 12, CZ + d - 4, QW)
        b.s(CX + x, y + 12, CZ + d + 4, QW)
        if x % 6 == 0:
            b.s(CX + x, y + 13, CZ + d - 4, GO)
            b.s(CX + x, y + 13, CZ + d + 4, GO)
    b.f(CX - 1, y + 12, CZ + d - 4, CX + 1, y + 12, CZ + d + 4, GO)

    b.flush(CX - 60, CZ - 10, CX + 60, CZ + 100, 'avenue houses')


if __name__ == '__main__':
    main()