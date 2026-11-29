"""Batch 6 — dense terraced town: hundreds of small flat-roofed marble houses with
occasional blue cupolas, roof gardens, courtyards and cypress trees.
Run:  python build/batch6_town.py
"""
import math

from cc import (Builder, CX, CZ, terrace_floor, Q, QS, QC, QP, QW, SB, BC, BG, GO, LP,
                MO, GR, CF, LA, DK, AZ)

R_MIN, R_MAX = 35, 95
STEP = 7


def hash2(x, z, seed=0):
    h = (x * 374761393 + z * 668265263 + seed * 2246822519) & 0xFFFFFFFF
    h = (h ^ (h >> 13)) * 1274126177 & 0xFFFFFFFF
    return (h ^ (h >> 16)) / 4294967295.0


def in_avenue(x, z, m=1):
    dx, dz = x - CX, z - CZ
    if abs(dx) <= 9 + m and dz >= 0:
        return True
    if abs(dx) <= 5 + m and dz <= 0:
        return True
    if abs(dz) <= 5 + m and dx >= 0:
        return True
    if abs(dz) <= 5 + m and dx <= 0:
        return True
    return False


BANDS = [(34, 50), (50, 66), (66, 84), (84, 96)]


def band_of(F):
    for lo, hi in BANDS:
        if terrace_floor((lo + hi) / 2 + 0.5) == F:
            return lo, hi
    return 0, 96


def same_terrace(x0, z0, x1, z1):
    c = [terrace_floor(math.hypot(x - CX, z - CZ)) for x in (x0, x1) for z in (z0, z1)]
    return len(set(c)) == 1, c[0], math.hypot(x0 - CX, z0 - CZ)


def cypress(b, x, z, y0, h=5):
    b.f(x, y0, z, x, y0 + h, z, 'dark_oak_log[axis=y]')
    for k in range(h):
        r = 1 if k < h - 2 else 1
        b.disc(x, z, r, y0 + 2 + k, y0 + 2 + k, DK)


def plot(b, x0, z0, F, h, seed):
    """One town house on a 6x6 footprint: white walls, cornice, roof terrace, small openings."""
    x1, z1 = x0 + 5, z0 + 5
    b.f(x0, F + 1, z0, x1, F + h, z1, Q)
    b.f(x0, F + 1, z0, x1, F + 1, z1, SB)
    b.f(x0, F + h, z0, x1, F + h, z1, QC)              # cornice
    b.f(x0, F + h + 1, z0, x1, F + h + 1, z1, QS)      # roof terrace
    for x in range(x0, x1 + 1):                        # parapet
        b.s(x, F + h + 2, z0, QC)
        b.s(x, F + h + 2, z1, QC)
    for z in range(z0, z1 + 1):
        b.s(x0, F + h + 2, z, QC)
        b.s(x1, F + h + 2, z, QC)
    # openings on the two most visible faces
    for k in (1, 3):
        b.f(x0, F + 2, z0 + k, x0, F + 3, z0 + k, BG)
        b.f(x0 + k, F + 2, z1, x0 + k, F + 3, z1, BG)
    if h >= 7:
        b.f(x0 + 2, F + 5, z0, x0 + 4, F + 6, z0, BG)
        b.f(x0, F + 5, z0 + 2, x0, F + 6, z0 + 4, BG)
    r = hash2(x0, z0, seed)
    if r < 0.22:                                   # blue cupola
        cx, cz = x0 + 2, z0 + 2
        b.disc(cx, cz, 2, F + h + 2, F + h + 2, QC)
        b.dome(cx, cz, F + h + 3, 2.2, BC, ribs=4, rib_block=GO)
        b.s(cx, F + h + 7, cz, GO)
    elif r < 0.34:                                 # roof garden
        b.disc(x0 + 2, z0 + 2, 2, F + h + 2, F + h + 2, MO)
        cypress(b, x0 + 2, z0 + 2, F + h + 2, 4)
    elif r < 0.40:                                 # small roof lantern
        b.f(x0 + 2, F + h + 2, z0 + 2, x0 + 3, F + h + 3, z0 + 3, QC)
        b.s(x0 + 2, F + h + 4, z0 + 2, GO)


def court(b, x0, z0, F, seed):
    """A small courtyard garden instead of a house."""
    x1, z1 = x0 + 5, z0 + 5
    b.f(x0, F, z0, x1, F, z1, MO)
    for x in range(x0 - 1, x1 + 2):
        b.s(x, F + 1, z0 - 1, QW)
        b.s(x, F + 1, z1 + 1, QW)
    for z in range(z0 - 1, z1 + 2):
        b.s(x0 - 1, F + 1, z, QW)
        b.s(x1 + 1, F + 1, z, QW)
    if hash2(x0, z0, seed + 3) < 0.5:
        cypress(b, x0 + 1, z0 + 1, F + 1, 5)
        cypress(b, x1 - 1, z1 - 1, F + 1, 4)
    else:
        b.disc(x0 + 2, z0 + 2, 2, F + 1, F + 1, BC)
        b.s(x0 + 2, F + 2, z0 + 2, LA)
        for k in range(6):
            a = math.pi * k / 3
            b.s(x0 + 2 + int(round(3 * math.cos(a))), F + 1, z0 + 2 + int(round(3 * math.sin(a))), CF)


def main():
    b = Builder()

    # ---- clear the strips flanking the south avenue (old prototype houses + domes)
    b.f(CX + 10, 1931, CZ + 34, CX + 27, 2031, CZ + 96, 'air')
    b.f(CX - 27, 1931, CZ + 34, CX - 10, 2031, CZ + 96, 'air')
    b.flush(CX - 30, CZ + 30, CX + 30, CZ + 96, 'strip clear')

    b = Builder()
    seed = 11
    for x0 in range(CX - R_MAX, CX + R_MAX + 1, STEP):
        for z0 in range(CZ - R_MAX, CZ + R_MAX + 1, STEP):
            x1, z1 = x0 + 5, z0 + 5
            cx, cz = x0 + 2.5, z0 + 2.5
            r_c = math.hypot(cx - CX, cz - CZ)
            if r_c < R_MIN or r_c > R_MAX - 2:
                continue
            ok, F, _ = same_terrace(x0, z0, x1, z1)
            if not ok:
                continue
            # keep the terrace rim and the avenues clear
            corners = [math.hypot(x - CX, z - CZ) for x in (x0 - 1, x1 + 1) for z in (z0 - 1, z1 + 1)]
            lo, hi = band_of(F)
            if min(corners) < lo + 2.0 or max(corners) > min(hi, R_MAX) - 1.5:
                continue
            if in_avenue(x0, z0, 2) or in_avenue(x1, z1, 2):
                continue
            # keep the avenue frontage bands free for the arcaded street houses (batch 5)
            dxc, dzc = cx - CX, cz - CZ
            if dzc > 0 and abs(dxc) < 24:
                continue
            if dzc < 0 and abs(dxc) < 12:
                continue
            if abs(dzc) < 12:
                continue
            h = 4 + int(hash2(x0, z0, seed) * 6)
            # leave breathing room: everything above the terrace floor is rebuilt per plot
            b.f(x0 - 1, F + 1, z0 - 1, x1 + 1, 2031, z1 + 1, 'air')
            if hash2(x0, z0, seed + 1) < 0.14:
                court(b, x0, z0, F, seed)
            else:
                plot(b, x0, z0, F, h, seed)
    b.flush(CX - 100, CZ - 100, CX + 100, CZ + 100, 'town')


if __name__ == '__main__':
    main()