"""v5 stage E 鈥?the royal citadel on the deck behind the arch: a compact palace with a
colonnaded front, a domed drum and two corner towers, closing the view through the arch.

Run:  python build/v5_citadel.py
"""
import math

from cc import Builder, Q, QS, QC, QP, QW, SB, BC, BG, GO, QSL
from v5_mass import CX, CZ, BANDS

Y = BANDS[4][1]           # 1956, the deck the passage runs at
TOP = 2031


def main():
    b = Builder()
    # raised acropolis platform behind the arch, so the palace has room to stand
    b.f(CX - 72, 1861, CZ - 132, CX + 72, Y, CZ - 44, QS)
    b.f(CX - 72, Y, CZ - 132, CX + 72, Y, CZ - 44, QSL)
    x0, x1 = CX - 52, CX + 52
    z0, z1 = CZ - 122, CZ - 62          # -1922 .. -1862
    # podium + body
    b.f(x0 - 2, Y, z0 - 2, x1 + 2, Y + 3, z1 + 2, SB)
    b.f(x0, Y + 4, z0, x1, 1998, z1, Q)
    b.f(x0, Y + 4, z0, x1, Y + 7, z1, QC)
    b.f(x0 - 1, 1999, z0 - 1, x1 + 1, 2000, z1 + 1, QC)
    # south colonnade facing the arch
    for x in range(x0 + 2, x1 - 1, 5):
        b.f(x, Y + 8, z1, x, 1995, z1, QP)
        b.s(x, 1996, z1, QC)
    for x in range(x0 + 4, x1 - 3, 10):
        b.f(x, 1972, z1, x + 4, 1982, z1, BG)
    # attic and drum
    b.f(x0 + 4, 2001, z0 + 4, x1 - 4, 2006, z1 - 4, Q)
    b.f(x0 + 2, 2007, z0 + 2, x1 - 2, 2008, z1 - 2, QC)
    dx, dz = CX, CZ - 92
    b.wall_ring(dx, dz, 17, 15, 2009, 2016, Q)
    for k in range(0, 360, 30):
        a = math.radians(k)
        px = dx + int(round(15 * math.cos(a)))
        pz = dz + int(round(15 * math.sin(a)))
        b.f(px, 2011, pz, px, 2014, pz, BG)
    b.ring(dx, dz, 18, 15, 2017, 2017, QC)
    apex = b.dome(dx, dz, 2018, 13, BC, ribs=8, rib_block=GO)
    b.s(dx, min(TOP, apex + 1), dz, GO)
    # corner towers, kept inside the deck circle
    for sx in (-1, 1):
        x = CX + sx * 62
        z = CZ - 112
        b.f(x - 6, Y, z - 6, x + 6, 2004, z + 6, Q)
        b.f(x - 6, Y, z - 6, x + 6, Y + 3, z + 6, SB)
        b.f(x - 7, 2005, z - 7, x + 7, 2006, z + 7, QC)
        for px, pz in ((x - 6, z - 6), (x + 6, z - 6), (x - 6, z + 6), (x + 6, z + 6)):
            b.f(px, 2007, pz, px, 2016, pz, QP)
            b.s(px, 2017, pz, GO)
        b.cone(x, z, 2007, TOP - 2, 5.5, 0.4, QW)
        b.s(x, TOP, z, GO)
    b.flush(CX - 90, CZ - 140, CX + 90, CZ - 40, 'v5 citadel')
    print('v5 citadel done')


if __name__ == '__main__':
    main()
