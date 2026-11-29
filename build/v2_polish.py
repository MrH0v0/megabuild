"""v2 batch E — polish: crown-platform colonnades and gardens, avenue furnishings,
rock spurs on the island rim, water basin at the arch.
Run:  python build/v2_polish.py
"""
import math

from v2core import *          # noqa: F401,F403
from v2core import Builder, CX, CZ, Y_CROWN, prof, PLAT_Z0, PLAT_Z1, in_platform
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, LA, LTH, MO, DK, CF, GR, CA, ST, AN, WA)


def main():
    b = Builder()
    # ---- colonnades along the crown platform edges (east / west)
    for sx in (-1, 1):
        for z in range(-172, -93, 3):
            x = CX + sx * 37
            b.f(x, 1956, z, x, 1966, z, QP)
            b.s(x, 1967, z, QC)
        b.f(CX + sx * 38, 1968, -173, CX + sx * 36, 1969, -92, QC)
        b.f(CX + sx * 39, 1968, -173, CX + sx * 39, 1968, -92, 'quartz_slab')
        # garden strip inside the colonnade
        for z in range(-172, -94, 2):
            x = CX + sx * 34
            b.f(x - 1, 1956, z, x + 1, 1956, z, MO)
    # ---- rear garden court behind the palace
    for x in range(-30, 31, 2):
        b.f(x, 1956, -170, x + 1, 1956, -166, MO)
    for x in range(-28, 29, 6):
        b.f(x, 1957, -168, x, 1961, -168, 'dark_oak_log[axis=y]')
        for yy in range(1958, 1962):
            b.disc(x, -168, 1, yy, yy, DK)
    # ---- cypress rows on the platform flanks
    for sx in (-1, 1):
        for z in range(-160, -100, 7):
            x = CX + sx * 30
            b.f(x, 1956, z, x, 1956, z, MO)
            b.f(x, 1957, z, x, 1961, z, 'dark_oak_log[axis=y]')
            for yy in range(1958, 1962):
                b.disc(x, z, 1, yy, yy, DK)
    b.flush(CX - 45, -180, CX + 45, -88, 'platform')

    # ---- avenue furnishings: lamps and banners on the street walls
    b = Builder()
    for d in range(44, 106, 6):
        y = prof(d)
        z = CZ + d
        for sx in (-1, 1):
            b.f(CX + sx * 8, y + 5, z, CX + sx * 8, y + 7, z, QP)
            b.s(CX + sx * 8, y + 8, z, LTH)
    # stone benches / planters on the landings
    for d0, d1 in ((82, 88), (62, 68), (42, 48)):
        for d in range(d0, d1):
            y = prof(d)
            for sx in (-1, 1):
                b.s(CX + sx * 7, y + 1, CZ + d, QW)
    b.flush(CX - 25, CZ + 40, CX + 25, CZ + 110, 'street furniture')

    # ---- water basin in front of the arch (contained)
    b = Builder()
    b.ring(CX, CZ, 9, 8, 1956, 1957, QC)
    b.disc(CX, CZ, 7, 1956, 1956, WA)
    b.disc(CX, CZ, 8, 1956, 1956, QS, hollow_r=7)
    b.f(CX, 1957, CZ, CX, 1961, CZ, WA)
    b.s(CX, 1962, CZ, BC)
    b.f(CX - 1, 1962, CZ - 1, CX + 1, 1962, CZ + 1, QC)
    b.flush(CX - 14, CZ - 14, CX + 14, CZ + 14, 'basin')

    # ---- rock spurs breaking the terrace rims (interlocking city / rock edges)
    b = Builder()
    for (ang, rad, w, h) in ((25, 108, 7, 8), (70, 100, 6, 6), (135, 106, 8, 9),
                             (205, 104, 7, 7), (265, 108, 9, 10), (315, 102, 6, 8)):
        a = math.radians(ang)
        x = CX + int(round(rad * math.cos(a)))
        z = CZ + int(round(rad * math.sin(a)))
        b.disc(x, z, w, 1900, 1908 + h, CA)
        b.disc(x, z, w - 2, 1909 + h, 1909 + h, MO)
        b.f(x - 1, 1910 + h, z - 1, x + 1, 1910 + h, z + 1, GR)
    b.flush(CX - 120, CZ - 120, CX + 120, CZ + 120, 'rim rocks')
    print('polish done')


if __name__ == '__main__':
    main()