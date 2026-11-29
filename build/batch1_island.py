"""Batch 1 — the sky island: rocky plateau, cliff strata, rim.
Run:  python build/batch1_island.py
"""
import math

from cc import (Builder, CX, CZ, Y_OUT, CA, GR, MO, ST, AN, TU, DS, DT, DR, wob, stone_of)

TOP_R = 104.0
BOTTOM = 1832


def n2(x, z, s=1.0):
    """Smooth 2-D value noise (deterministic, no dependencies)."""
    return (math.sin(x * 0.11 + s) * math.sin(z * 0.13 + s * 1.7)
            + 0.6 * math.sin(x * 0.29 - s * 2.3) * math.sin(z * 0.23 + s)
            + 0.35 * math.sin(x * 0.61 + s * 3.1) * math.sin(z * 0.55 - s))


def island_radius(y):
    """Silhouette of the rock island (0 at the plateau top, 1 at the tip)."""
    t = (Y_OUT - y) / float(Y_OUT - BOTTOM)
    t = max(0.0, min(1.0, t))
    return TOP_R * (1.0 - t) ** 0.42


def main():
    # ---- wipe whatever rock was there before, so the new silhouette is exact
    b = Builder()
    b.f(CX - 130, BOTTOM - 4, CZ - 130, CX + 130, Y_OUT + 2, CZ + 130, 'air')
    b.flush(CX - 130, CZ - 130, CX + 130, CZ + 130, 'wipe')

    # ---- the island body, built in 4-block strata bands (reads as layered cliff rock)
    b = Builder()
    BAND = 4
    y = Y_OUT - 1
    while y >= BOTTOM:
        y_lo = max(BOTTOM, y - BAND + 1)
        r = island_radius(y_lo) + 1.0 * n2(0, 0, 2.0)
        if r < 1.5:
            b.f(CX - 1, y_lo, CZ, CX + 1, y, CZ, stone_of(y_lo, CZ, CX))
            y -= BAND
            continue
        for dz in range(-int(r) - 3, int(r) + 4):
            z = CZ + dz
            half = math.sqrt(max(0.0, (r + 1.5) ** 2 - dz * dz))
            half2 = math.sqrt(max(0.0, (r - 1.5) ** 2 - dz * dz))
            if dz * dz > (r + 1.5) ** 2:
                continue
            xl = CX - int(half + 1.6 * n2(dz, y_lo, 1.1))
            xr = CX + int(half2 + 1.6 * n2(dz, y_lo, 4.3))
            if xr < xl:
                xl, xr = xr, xl
            b.f(xl, y_lo, z, xr, y, z, stone_of(y_lo, z, CX))
        y -= BAND

    # ---- plateau cap (the city floor); paving comes in batch 2
    for dz in range(int(-TOP_R) - 3, int(TOP_R) + 4):
        z = CZ + dz
        if abs(dz) > TOP_R:
            continue
        half = math.sqrt(max(0.0, TOP_R ** 2 - dz * dz))
        xl = CX - int(half + 1.4 * n2(dz, 0, 2.2))
        xr = CX + int(half + 1.4 * n2(dz, 0, 5.1))
        b.f(xl, Y_OUT, z, xr, Y_OUT, z, CA)

    # ---- rocky rim shelf beyond the city wall (r 96..110), grass + rock patches
    for dz in range(-114, 115):
        z = CZ + dz
        for r_out, r_in in ((112, 98),):
            outer = math.sqrt(max(0.0, r_out * r_out - dz * dz))
            inner = math.sqrt(max(0.0, r_in * r_in - dz * dz))
            if int(outer) <= int(inner):
                continue
            xl, xr = CX - int(outer), CX + int(outer)
            li, ri = CX - int(inner), CX + int(inner)
            mat_l = GR if n2(xl, z, 0.5) > -0.15 else CA
            mat_r = GR if n2(xr, z, 3.5) > -0.15 else CA
            b.f(xl, Y_OUT - 2, z, li - 1, Y_OUT - 1, z, CA)
            b.f(ri + 1, Y_OUT - 2, z, xr, Y_OUT - 1, z, CA)
            b.f(xl, Y_OUT, z, li - 1, Y_OUT, z, mat_l)
            b.f(ri + 1, Y_OUT, z, xr, Y_OUT, z, mat_r)
            # ragged outer lip
            if n2(xl, z, 7.0) > 0.35:
                b.f(xl - 1, Y_OUT - 1, z, xl - 1, Y_OUT, z, CA)
            if n2(xr, z, 8.0) > 0.35:
                b.f(xr + 1, Y_OUT - 1, z, xr + 1, Y_OUT, z, CA)
    b.flush(CX - 130, CZ - 130, CX + 130, CZ + 130, 'island')

    # ---- boulders + mossy outcrops out on the rim
    b2 = Builder()
    for (x, z, rad, h) in [(-108, CZ + 26, 5, 6), (-99, CZ - 62, 4, 5), (107, CZ - 26, 6, 7),
                           (91, CZ + 93, 5, 5), (-84, CZ - 99, 4, 6), (101, CZ + 76, 4, 4),
                           (-110, CZ - 18, 3, 4), (110, CZ + 12, 4, 5)]:
        b2.disc(x, z, rad, Y_OUT - 1, Y_OUT + h - 2, CA)
        b2.disc(x, z, rad - 1, Y_OUT + h - 1, Y_OUT + h - 1, GR)
        b2.disc(x, z, max(1, rad - 3), Y_OUT + h, Y_OUT + h, MO)
    b2.flush(CX - 130, CZ - 130, CX + 130, CZ + 130, 'rim rocks')


if __name__ == '__main__':
    main()