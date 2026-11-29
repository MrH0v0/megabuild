"""v2 batch B — the main axis: south gate, continuous arcaded street frontage, cross-street
bridge gallery, the Great Arch (deep coffered portal between tower masses), flanking towers,
palace behind it, and the colonnaded rotunda on the citadel shelf.
Run:  python build/v2_axis.py
"""
import math

from v2core import *          # noqa: F401,F403
from v2core import (Builder, CX, CZ, Y_CROWN, PLAT_Z1, PLAT_Z0, prof, in_platform)
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, GL, LA, LTH, MO, DK, CF, WA)

STREET_HALF = 9
FRONT_OUT = 21


# ------------------------------------------------------------------ helpers
def fill_ground(b, x1, x2, z1, z2, y, block=QS):
    b.f(x1, y, z1, x2, y, z2, block)


def arch_cut(b, cx, y0, spring, r, z, x0=None, x1=None):
    """Carve one z-slice of a round-headed opening."""
    span = int(math.floor(r))
    for x in range(-span, span + 1):
        dy = int(math.floor(math.sqrt(max(0.0, r * r - x * x))))
        b.f(cx + x, y0, z, cx + x, spring + dy, z, 'air')


def street_building(b, sx, d0, d1, h, seed, dome=False, tower=False):
    """One unit of the continuous street wall: arcade at ground, balcony, cornice, roof."""
    x_in = CX + sx * STREET_HALF
    x_out = CX + sx * FRONT_OUT
    x1, x2 = sorted((x_in, x_out))
    z1, z2 = CZ + d1, CZ + d0                # d smaller = north
    g_low = prof(d0)
    g_high = prof(d1)
    top = g_high + h
    b.f(x1, g_low - 3, z1, x2, top, z2, Q)
    b.f(x1, g_low - 3, z1, x2, g_low - 1, z2, SB)
    # ---- arcade: bays of 4 along the street, recessed 2 blocks
    n = max(1, (z2 - z1 + 1) // 4)
    for k in range(n):
        za = z1 + 1 + k * 4
        zb = za + 2
        y0 = g_low
        top_y = g_low + 5
        b.f(x_in, y0, za, x_in + sx * 2, top_y, zb, 'air')
        # round head
        for o, dz in enumerate((-1, 0, 1)):
            pass
        b.f(x_in, top_y + 1, za + 1, x_in + sx * 1, top_y + 1, za + 1, 'air')
        # piers: restore the strip between bays
        b.f(x_in, y0, zb + 1, x_in + sx, top_y, zb + 2, QP)
    # ---- ground-level shop lights under the arcade
    for k in range(n):
        zz = z1 + 2 + k * 4
        if zz <= z2:
            b.s(x_in + sx, g_low + 4, zz, LTH)
    # ---- upper windows, recessed one block
    for zz in range(z1 + 1, z2, 2):
        for yy in (g_low + 7, g_low + 10):
            if yy + 1 <= top - 2:
                b.s(x_in, yy, zz, 'air')
                b.s(x_in + sx, yy, zz, BG)
                b.s(x_in + sx, yy + 1, zz, BG)
                b.s(x_in, yy + 1, zz, 'air')
    # ---- balcony at g_low+8
    bal_y = g_low + 8
    if bal_y + 2 <= top:
        b.f(x_in - sx, bal_y, z1, x_in, bal_y, z2, 'quartz_slab')
        for zz in range(z1, z2 + 1, 2):
            b.s(x_in - sx, bal_y + 1, zz, QC)
        b.s(x_in - sx, bal_y + 2, z2, GO)
    # ---- cornice + roof
    b.f(x1 - 1, top + 1, z1 - 1, x2 + 1, top + 1, z2 + 1, QC)
    b.f(x1, top + 2, z1, x2, top + 2, z2, QS)
    for zz in range(z1, z2 + 1, 2):
        b.s(x_in - sx, top + 3, zz, QW)
    b.s(x_in - sx, top + 3, z2, GO)
    # ---- corner pilasters on the street face
    for zz in (z1, z2):
        b.f(x_in, g_low, zz, x_in, top, zz, QP)
    if dome:
        cx = (x1 + x2) // 2
        cz = (z1 + z2) // 2
        b.cyl(cx, cz, 4, top + 2, top + 3, Q)
        b.dome(cx, cz, top + 4, 4.2, BC, ribs=6, rib_block=GO)
        b.s(cx, top + 9, cz, GO)
    if tower:
        cx = x_in + sx * 2
        cz = (z1 + z2) // 2
        b.cyl(cx, cz, 2, top + 2, top + 12, Q)
        b.cyl(cx, cz, 3, top + 13, top + 13, QC)
        b.cone(cx, cz, top + 14, top + 18, 2.6, 0.4, BC)
        b.s(cx, top + 19, cz, GO)


def main():
    b = Builder()

    # ================================================================ 1. street ground + kerbs
    for d in range(38, 112):
        y = prof(d)
        z = CZ + d
        fill_ground(b, CX - STREET_HALF, CX + STREET_HALF, z, z, y)
        # gutters
        b.s(CX - STREET_HALF, y, z, PA)
        b.s(CX + STREET_HALF, y, z, PA)
        # blue inlay strips every 6
        if d % 6 in (0, 1):
            b.s(CX - STREET_HALF + 1, y, z, BC)
            b.s(CX + STREET_HALF - 1, y, z, BC)
    # balustrades on the low side of each landing (safety wall along the stepped street)
    for d0, d1 in ((102, 110), (82, 88), (62, 68)):
        for d in range(d0, d1):
            y = prof(d)
            for sx in (-1, 1):
                b.s(CX + sx * STREET_HALF, y + 1, CZ + d, QW)
                if d % 4 == 0:
                    b.s(CX + sx * STREET_HALF, y + 2, CZ + d, GO)
    b.flush(CX - 40, CZ + 30, CX + 40, CZ + 120, 'street')

    # ================================================================ 2. continuous street frontage
    b = Builder()
    for sx in (-1, 1):
        d = 104
        i = 0
        while d > 42:
            ln = 5 + (i % 3)
            d1 = max(42, d - ln)
            street_building(b, sx, d, d1, 10 + (i % 4) * 2, i,
                            dome=(i % 4 == 1), tower=(i % 5 == 2))
            d = d1 - 1
            i += 1
    b.flush(CX - 30, CZ + 35, CX + 30, CZ + 112, 'street walls')

    # ================================================================ 3. south gate
    b = Builder()
    gz = CZ + 108
    b.f(CX - 16, 1908, gz - 4, CX + 16, 1936, gz + 4, Q)
    b.f(CX - 16, 1908, gz - 4, CX + 16, 1911, gz + 4, SB)
    for x in range(-9, 10):
        dy = int(math.floor(math.sqrt(max(0.0, 81.0 - x * x))))
        b.f(CX + x, 1908, gz - 5, CX + x, 1920 + dy, gz + 5, 'air')
    for zf in (gz + 4, gz - 4):
        for x in range(-12, 13):
            d1 = int(math.floor(math.sqrt(max(0.0, 81.0 - x * x))))
            d2 = int(math.floor(math.sqrt(max(0.0, 144.0 - x * x))))
            b.f(CX + x, 1920 + d1, zf, CX + x, 1920 + d2, zf, QC)
    b.f(CX - 1, 1933, gz + 4, CX + 1, 1935, gz + 4, GO)
    b.f(CX - 16, 1937, gz - 3, CX + 16, 1943, gz + 3, Q)
    b.f(CX - 17, 1944, gz - 4, CX + 17, 1944, gz + 4, QC)
    for x in range(-16, 17, 2):
        b.s(CX + x, 1945, gz + 4, QW)
    b.f(CX - 5, 1939, gz + 4, CX + 5, 1941, gz + 4, BG)
    b.f(CX - 5, 1939, gz - 4, CX + 5, 1941, gz - 4, BG)
    for sx in (-1, 1):
        tx = CX + sx * 20
        b.cyl(tx, gz, 5, 1908, 1938, Q)
        b.cyl(tx, gz, 6, 1939, 1939, QC)
        for k in range(0, 360, 90):
            a = math.radians(k)
            b.f(tx + int(round(5 * math.cos(a))), 1926, gz + int(round(5 * math.sin(a))),
                tx + int(round(5 * math.cos(a))), 1929, gz + int(round(5 * math.sin(a))), BG)
        b.cone(tx, gz, 1940, 1952, 5.6, 0.6, BC)
        b.s(tx, 1953, gz, GO)
    b.flush(CX - 30, gz - 12, CX + 30, gz + 12, 'gate')

    b.flush(CX - 30, CZ + 30, CX + 30, CZ + 118, 'axis-south')
    print('axis part 1 done')


if __name__ == '__main__':
    main()