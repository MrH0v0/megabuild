"""v5 stage B — the great arch: a podium mass pierced by one colossal round arch,
layered archivolts on the south face, colonnaded attic above, twin towers flanking it.

Run:  python build/v5_arch.py
"""
import math

from cc import Builder, Q, QS, QC, QP, QW, SB, SC, BG, LG, GO, LP, BC, MO, DK, QSL, QST
from v5_mass import CX, CZ, BANDS, Y_FOOT

Z0, Z1 = CZ - 40, CZ + 120        # arch block depth: a long portal, north .. south
X0, X1 = CX - 100, CX + 100
Y_BASE = BANDS[3][1]               # 1908, the terrace the piers stand on
Y_DECK = BANDS[4][1]               # 1956, the platform the passage runs at
SPRING = 1894
R_OPEN = 58
Y_TOP = 2031


def arch_face(b):
    """Three archivolts stepped out of the south face, plus the keystone."""
    face = Z1
    for i, (rin, rout, out) in enumerate(((R_OPEN, R_OPEN + 4, 1), (R_OPEN + 4, R_OPEN + 9, 2),
                                         (R_OPEN + 9, R_OPEN + 15, 3))):
        for x in range(-rout, rout + 1):
            if abs(x) < rin:
                y0 = SPRING + int(math.floor(math.sqrt(max(0.0, rin * rin - x * x))))
            else:
                y0 = SPRING
            y1 = SPRING + int(math.floor(math.sqrt(max(0.0, rout * rout - x * x))))
            if y1 > y0:
                b.f(CX + x, y0, face + out, CX + x, y1, face + out, (QC, QW, Q)[i])
    b.f(CX - 3, SPRING + R_OPEN - 2, face + 3, CX + 3, SPRING + R_OPEN + 6, face + 3, GO)
    # pilasters framing the opening
    for sx in (-1, 1):
        for k in range(2):
            x = CX + sx * (R_OPEN + 17 + k * 9)
            b.f(x, Y_BASE + 4, face, x, SPRING + 40, face, QP)
            b.s(x, SPRING + 41, face, GO)


def tunnel(b):
    """Cut the passage through the whole block, with a chiselled soffit."""
    for x in range(-R_OPEN, R_OPEN + 1):
        dy = int(math.floor(math.sqrt(max(0.0, R_OPEN * R_OPEN - x * x))))
        b.f(CX + x, Y_DECK, Z0, CX + x, SPRING + dy - 1, Z1, 'air')
        b.f(CX + x, SPRING + dy, Z0, CX + x, SPRING + dy, Z1, QC)
    # coffered ribs inside the vault
    for z in range(Z0 + 6, Z1 - 2, 8):
        for x in range(-R_OPEN, R_OPEN + 1):
            dy = int(math.floor(math.sqrt(max(0.0, R_OPEN * R_OPEN - x * x))))
            b.s(CX + x, SPRING + dy, z, QP)


def attic(b):
    """Two colonnade bands, double cornice and a parapet over the crown of the arch."""
    y0 = SPRING + R_OPEN + 2                      # 1952
    mid = y0 + 28
    for band_lo, band_hi in ((y0 + 1, mid), (mid + 9, Y_TOP - 11)):
        for x in range(X0 + 6, X1 - 5, 5):
            b.f(x, band_lo, Z1 - 2, x, band_hi, Z1 - 2, QP)
            b.s(x, band_hi + 1, Z1 - 2, QC)
        for x in range(X0 + 8, X1 - 7, 10):
            b.f(x, band_lo + 4, Z1 - 3, x + 3, band_lo + 12, Z1 - 3, BG)
        b.f(X0 + 4, band_hi + 2, Z1 - 3, X1 - 4, band_hi + 4, Z1 + 1, QC)
    b.f(X0 + 6, Y_TOP - 3, Z1 - 2, X1 - 6, Y_TOP - 2, Z1 + 1, QC)
    for x in range(X0 + 8, X1 - 7, 6):
        b.s(x, Y_TOP - 1, Z1 - 1, QW)
    for px in (X0 + 2, X1 - 2):
        b.f(px, Y_TOP - 2, Z1 - 1, px, Y_TOP + 0, Z1 - 1, QP)


def towers(b):
    """Twin towers standing on the lower terrace, flanking the arch."""
    for sx in (-1, 1):
        x0, x1 = sorted((CX + sx * 106, CX + sx * 130))
        z0, z1 = CZ - 46, CZ + 34
        b.f(x0, Y_BASE, z0, x1, 2004, z1, Q)
        b.f(x0, Y_BASE, z0, x1, Y_BASE + 3, z1, SB)
        for yy in (Y_BASE + 14, Y_BASE + 30, Y_BASE + 46, Y_BASE + 62):
            b.f(x0, yy, z0, x1, yy + 1, z1, QC)
            for zz in range(z0 + 3, z1 - 1, 5):
                b.f(x0, yy + 3, zz, x0, yy + 6, zz + 1, BG)
                b.f(x1, yy + 3, zz, x1, yy + 6, zz + 1, BG)
        b.f(x0 - 1, 2005, z0 - 1, x1 + 1, 2006, z1 + 1, QC)
        # pinnacles and spire
        for px, pz in ((x0, z0), (x1, z0), (x0, z1), (x1, z1)):
            b.f(px, 2007, pz, px, 2014, pz, QP)
            b.cone(px, pz, 2015, 2022, 2.4, 0.4, QW)
            b.s(px, 2023, pz, GO)
        b.f((x0 + x1) // 2 - 2, 2007, (z0 + z1) // 2 - 2, (x0 + x1) // 2 + 2, 2016, (z0 + z1) // 2 + 2, Q)
        b.cone((x0 + x1) // 2, (z0 + z1) // 2, 2017, Y_TOP - 1, 3.2, 0.4, QW)
        b.s((x0 + x1) // 2, Y_TOP, (z0 + z1) // 2, GO)


def deck():
    """Bring the citadel platform down to the passage deck so the arch exits onto it."""
    b = Builder()
    b.disc(CX, CZ, 95, Y_DECK + 1, 1993, 'air')
    b.disc(CX, CZ, 95, Y_DECK, Y_DECK, QS)
    b.flush(CX - 100, CZ - 100, CX + 100, CZ + 100, 'v5 deck')


def main():
    b = Builder()
    b.f(X0, Y_BASE, Z0, X1, Y_TOP, Z1, Q)                 # podium + portal mass
    b.f(X0, Y_BASE, Z0, X1, Y_BASE + 4, Z1, SB)
    b.f(X0, Y_BASE + 5, Z0, X1, Y_BASE + 5, Z1, QC)
    b.flush(X0 - 10, Z0 - 10, X1 + 10, Z1 + 10, 'v5 arch mass')

    b = Builder()
    tunnel(b)
    b.flush(X0 - 6, Z0 - 6, X1 + 6, Z1 + 6, 'v5 arch tunnel')

    b = Builder()
    arch_face(b)
    attic(b)
    towers(b)
    b.flush(X0 - 40, Z0 - 40, X1 + 40, Z1 + 40, 'v5 arch detail')
    deck()
    print('v5 arch done')


if __name__ == '__main__':
    main()
