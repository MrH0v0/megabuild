"""v2 batch A — wipe the round-1 city and build the new landform:
rock island, three irregular terraces, citadel shelf, crown platform, and the four
avenue canyons cut through them.
Run:  python build/v2_terrain.py
"""
import math

from v2core import *          # noqa: F401,F403
from v2core import (Builder, CX, CZ, Y_ISLAND, Y_TOWN, Y_CROWN, LEVELS, PLAT_CZ,
                    PLAT_Z0, PLAT_Z1, PLAT_HALF_X, prof, in_platform, inside, rows_spans, rock_of)


def wipe():
    b = Builder()
    b.f(-118, 1815, CZ - 118, 118, 2031, -2, 'air')
    b.f(-118, 1815, -2, 118, 2024, 34, 'air')
    b.flush(-125, CZ - 125, 125, 40, 'wipe v1')


def island():
    b = Builder()
    RTOP = 118
    y = Y_TOWN - 1
    while y >= Y_ISLAND:
        y_lo = max(Y_ISLAND, y - 4)
        t = (Y_TOWN - y_lo) / float(Y_TOWN - Y_ISLAND)
        r = RTOP * (1 - t) ** 0.42
        if r < 2:
            b.f(CX - 1, y_lo, CZ, CX + 1, y, CZ, rock_of(y_lo, CX, CZ))
            y -= 4
            continue
        for dz in range(-int(r) - 4, int(r) + 5):
            z = CZ + dz
            half = math.sqrt(max(0.0, (r + 2.0) ** 2 - dz * dz))
            wob_l = 2.4 * math.sin(dz * 0.21 + y_lo * 0.07)
            wob_r = 2.4 * math.cos(dz * 0.17 - y_lo * 0.05)
            xl = CX - int(half + wob_l)
            xr = CX + int(half + wob_r)
            if xr < xl:
                continue
            b.f(xl, y_lo, z, xr, y, z, rock_of(y_lo, CX, z))
        y -= 4
    b.flush(CX - 130, CZ - 130, CX + 130, CZ + 130, 'island')

    # terraces, outer -> inner (irregular outlines, phases differ so band widths vary)
    b = Builder()
    y_from = Y_TOWN
    for i, (R, floor) in enumerate(LEVELS):
        phase = 0.9 * i + 0.4
        if i == 0:
            plate(b, lambda x, z, R=R, phase=phase: inside(x, z, R, phase, 5.0),
                  y_from, Y_TOWN, QS, Q)
        else:
            plate(b, lambda x, z, R=R, phase=phase: inside(x, z, R, phase, 5.0),
                  y_from, floor, QS, Q)
        y_from = floor
    b.flush(CX - 125, CZ - 125, CX + 125, CZ + 125, 'terraces')

    # crown platform (rectangle with chamfered corners)
    b = Builder()
    plate(b, lambda x, z: in_platform(x, z, 3), LEVELS[-1][1], Y_CROWN - 6, QS, Q)
    plate(b, lambda x, z: in_platform(x, z, 0), Y_CROWN - 6, Y_CROWN, QS, QC)
    b.flush(CX - 50, PLAT_Z0 - 10, CX + 50, PLAT_Z1 + 10, 'crown')

    # avenue canyons
    b = Builder()
    for axis, half in (('south', 22), ('north', 12), ('east', 12), ('west', 12)):
        for d in range(0, 116):
            y = prof(d)
            if axis == 'south':
                x1, x2, z1, z2 = CX - half, CX + half, CZ + d, CZ + d
            elif axis == 'north':
                x1, x2, z1, z2 = CX - half, CX + half, CZ - d, CZ - d
            elif axis == 'east':
                x1, x2, z1, z2 = CX + d, CX + d, CZ - half, CZ + half
            else:
                x1, x2, z1, z2 = CX - d, CX - d, CZ - half, CZ + half
            b.f(x1, y + 1, z1, x2, 2031, z2, 'air')
            b.f(x1, y, z1, x2, y, z2, QS)
            if y > Y_ISLAND + 6:
                b.f(x1, y - 6, z1, x2, y - 1, z2, Q)
    b.flush(CX - 125, CZ - 125, CX + 125, CZ + 125, 'canyons')


if __name__ == '__main__':
    wipe()
    island()
    print('terrain done')