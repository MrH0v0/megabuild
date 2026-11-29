"""v2 batch D — rampart with drum towers, south gate, west aqueduct over the void,
south viaduct to the watch-tower rock.
Run:  python build/v2_wall.py
"""
import math

from v2core import *          # noqa: F401,F403
from v2core import Builder, CX, CZ, Y_TOWN
from cc import (Q, QS, QC, QP, QW, SB, BC, BG, GO, LP, WA, CA, ST, TU, AN, GR, MO, DK)

R_WALL = 112
Y_WALL = Y_TOWN


def tower(b, ang, dia=4, h=16, spire=True):
    tx = CX + int(round(R_WALL * math.cos(math.radians(ang))))
    tz = CZ + int(round(R_WALL * math.sin(math.radians(ang))))
    b.cyl(tx, tz, dia, Y_WALL - 2, Y_WALL + h, Q)
    b.cyl(tx, tz, dia + 1, Y_WALL - 2, Y_WALL + 2, SB)
    b.cyl(tx, tz, dia + 1, Y_WALL + h + 1, Y_WALL + h + 1, QC)
    for k in range(0, 360, 90):
        a = math.radians(k)
        b.f(tx + int(round(dia * math.cos(a))), Y_WALL + 9, tz + int(round(dia * math.sin(a))),
            tx + int(round(dia * math.cos(a))), Y_WALL + 12, tz + int(round(dia * math.sin(a))), BG)
    if spire:
        b.cone(tx, tz, Y_WALL + h + 2, Y_WALL + h + 10, dia + 1.2, 0.5, BC)
        b.s(tx, Y_WALL + h + 11, tz, GO)
    return tx, tz


def main():
    b = Builder()
    # ---------- curtain wall
    b.ring(CX, CZ, R_WALL + 2, R_WALL - 2, Y_WALL, Y_WALL + 14, Q)
    b.ring(CX, CZ, R_WALL + 3, R_WALL - 2, Y_WALL, Y_WALL + 3, SB)
    b.ring(CX, CZ, R_WALL + 1, R_WALL - 1, Y_WALL + 8, Y_WALL + 9, BC)
    b.ring(CX, CZ, R_WALL + 1, R_WALL - 1, Y_WALL + 15, Y_WALL + 15, QC)
    b.ring(CX, CZ, R_WALL + 1, R_WALL - 1, Y_WALL + 16, Y_WALL + 16, QS)
    for k in range(0, 900):
        a = 2 * math.pi * k / 900
        if k % 3:
            continue
        x = CX + int(round(R_WALL * math.cos(a)))
        z = CZ + int(round(R_WALL * math.sin(a)))
        b.f(x, Y_WALL + 17, z, x, Y_WALL + 18, z, QW)
    # ---------- drum towers
    for ang in range(0, 360, 30):
        if ang == 90:
            continue
        tower(b, ang)
    b.flush(CX - 125, CZ - 125, CX + 125, CZ + 125, 'rampart')

    # ---------- south gate (aligned with the street canyon)
    b = Builder()
    gz = CZ + R_WALL
    b.f(CX - 18, Y_WALL, gz - 5, CX + 18, Y_WALL + 26, gz + 5, 'air')
    b.f(CX - 18, Y_WALL, gz - 5, CX + 18, Y_WALL + 18, gz + 5, Q)
    b.f(CX - 18, Y_WALL, gz - 5, CX + 18, Y_WALL + 3, gz + 5, SB)
    for x in range(-7, 8):
        dy = int(math.floor(math.sqrt(max(0.0, 56.25 - x * x))))
        b.f(CX + x, Y_WALL, gz - 6, CX + x, Y_WALL + 8 + dy, gz + 6, 'air')
    for zf in (gz + 5, gz - 5):
        for x in range(-10, 11):
            d1 = int(math.floor(math.sqrt(max(0.0, 56.25 - x * x))))
            d2 = int(math.floor(math.sqrt(max(0.0, 100.0 - x * x))))
            b.f(CX + x, Y_WALL + 8 + d1, zf, CX + x, Y_WALL + 8 + d2, zf, QC)
        b.f(CX - 1, Y_WALL + 13, zf, CX + 1, Y_WALL + 17, zf, GO)
    b.f(CX - 18, Y_WALL + 19, gz - 4, CX + 18, Y_WALL + 24, gz + 4, Q)
    b.f(CX - 19, Y_WALL + 25, gz - 5, CX + 19, Y_WALL + 25, gz + 5, QC)
    for x in range(-18, 19, 2):
        b.s(CX + x, Y_WALL + 26, gz + 5, QW)
    b.f(CX - 6, Y_WALL + 21, gz + 5, CX + 6, Y_WALL + 23, gz + 5, BG)
    for sx in (-1, 1):
        tx = CX + sx * 24
        b.cyl(tx, gz, 6, Y_WALL, Y_WALL + 24, Q)
        b.cyl(tx, gz, 7, Y_WALL + 25, Y_WALL + 25, QC)
        for k in range(0, 360, 90):
            a = math.radians(k)
            b.f(tx + int(round(6 * math.cos(a))), Y_WALL + 12, gz + int(round(6 * math.sin(a))),
                tx + int(round(6 * math.cos(a))), Y_WALL + 15, gz + int(round(6 * math.sin(a))), BG)
        b.cone(tx, gz, Y_WALL + 26, Y_WALL + 38, 6.6, 0.6, BC)
        b.s(tx, Y_WALL + 39, gz, GO)
    b.flush(CX - 35, gz - 10, CX + 35, gz + 10, 'gate')

    # ---------- west aqueduct across the void to a rock spur
    b = Builder()
    ax = CX - R_WALL
    # spur
    sx, sz = CX - 190, CZ + 10
    for y in range(1836, Y_WALL + 1, 4):
        t = (Y_WALL + 1 - y) / 74.0
        r = 26 * (1 - t) ** 0.45
        if r < 1.5:
            b.f(sx - 1, y, sz, sx + 1, y + 3, sz, CA)
            continue
        b.disc(sx, sz, r, y, y + 3, CA if y > 1898 else TU)
    b.disc(sx, sz, 24, Y_WALL - 1, Y_WALL - 1, ST)
    b.disc(sx, sz, 22, Y_WALL, Y_WALL, GR)
    # bridge deck
    y_deck = Y_WALL + 10
    b.f(ax - 4, y_deck, sz - 4, sx + 4, y_deck, sz + 4, QS)
    b.f(ax - 4, y_deck - 1, sz - 4, sx + 4, y_deck - 1, sz + 4, QC)
    for zz in (sz - 4, sz + 4):
        for x in range(sx, ax, 2):
            b.s(x, y_deck + 1, zz, QW)
            b.s(x, y_deck + 2, zz, QW)
            if x % 8 == 0:
                b.s(x, y_deck + 3, zz, GO)
    # arches
    span = 12
    for i in range((ax - sx) // span):
        x0 = sx + i * span
        for x in range(x0, x0 + span):
            if x >= ax:
                break
            t = (x - x0) / float(span)
            hgt = int(round(10 * math.sin(math.pi * t)))
            b.f(x, y_deck - 1 - hgt, sz - 4, x, y_deck - 1, sz + 4, Q)
            b.f(x, y_deck - 1 - hgt, sz - 4, x, y_deck - 1 - hgt, sz + 4, QC)
        b.f(x0, y_deck - 12, sz - 3, x0, y_deck - 1, sz + 3, SB)
    b.flush(CX - 210, sz - 14, CX - 100, sz + 14, 'aqueduct')

    # ---------- south viaduct to the watch rock
    b = Builder()
    z0 = CZ + R_WALL + 1
    z1 = CZ + 152
    b.f(CX - 8, Y_WALL, z0, CX + 8, Y_WALL, z1, QS)
    b.f(CX - 8, Y_WALL - 1, z0, CX + 8, Y_WALL - 1, z1, QC)
    for sx in (-1, 1):
        for z in range(z0, z1 + 1):
            b.s(CX + sx * 8, Y_WALL + 1, z, QW)
            b.s(CX + sx * 8, Y_WALL + 2, z, QW)
            if z % 4 == 0:
                b.s(CX + sx * 8, Y_WALL + 3, z, GO)
    for zp in (z0 + 5, (z0 + z1) // 2, z1 - 5):
        b.f(CX - 6, Y_WALL - 16, zp - 2, CX + 6, Y_WALL - 1, zp + 2, Q)
        b.f(CX - 7, Y_WALL - 18, zp - 3, CX + 7, Y_WALL - 15, zp + 3, SB)
    # rock at the far end
    ox, oz = CX, z1
    for y in range(1852, Y_WALL + 1, 4):
        t = min(1.0, (Y_WALL + 1 - y) / 56.0)
        r = 18 * max(0.0, 1 - t) ** 0.45
        if r < 1.5:
            continue
        b.disc(ox, oz, r, y, y + 3, CA if y > 1892 else TU)
    b.disc(ox, oz, 17, Y_WALL, Y_WALL, GR)
    b.disc(ox, oz, 6, Y_WALL, Y_WALL, QS)
    b.cyl(ox, oz + 4, 3, Y_WALL + 1, Y_WALL + 16, Q)
    b.cyl(ox, oz + 4, 4, Y_WALL + 17, Y_WALL + 17, QC)
    b.cone(ox, oz + 4, Y_WALL + 18, Y_WALL + 26, 3.6, 0.5, BC)
    b.s(ox, Y_WALL + 27, oz + 4, GO)
    b.flush(CX - 40, z0 - 6, CX + 40, z1 + 22, 'viaduct')
    print('wall done')


if __name__ == '__main__':
    main()