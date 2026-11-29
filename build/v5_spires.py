"""v5 stage D — spire clusters: the vertical language of the reference (tall slim spires
rising out of the terraces and framing the great arch), so the silhouette stops reading
as a smooth stepped pyramid.

Run:  python build/v5_spires.py
"""
import math

from cc import Builder, Q, QS, QC, QP, QW, SB, BC, BG, GO, LTH
from v5_mass import CX, CZ, BANDS, plan_half

TOP = 2031


def tower(b, x, z, y0, body_h, spire_h, rad=4, block=Q, cap=QW):
    # three-part shaft: square base, round drum, tapered spire
    base_h = int(body_h * 0.55)
    drum_h = int(body_h * 0.30)
    b.f(x - rad, y0, z - rad, x + rad, y0 + base_h, z + rad, block)
    b.cyl(x, z, rad - 0.8, y0 + base_h + 1, y0 + base_h + drum_h, block)
    b.f(x - rad + 1, y0 + base_h + drum_h + 1, z - rad + 1, x + rad - 1,
        y0 + body_h, z + rad - 1, block)
    b.f(x - rad, y0, z - rad, x + rad, y0 + 3, z + rad, SB)
    for yy in range(y0 + 8, y0 + body_h - 2, 8):
        b.f(x - rad, yy, z - rad, x + rad, yy, z + rad, QC)
        for k in range(0, 360, 90):
            a = math.radians(k)
            px = x + int(round(rad * math.cos(a)))
            pz = z + int(round(rad * math.sin(a)))
            b.f(px, yy + 2, pz, px, yy + 5, pz, BG)
    b.f(x - rad - 1, y0 + body_h + 1, z - rad - 1, x + rad + 1, y0 + body_h + 1, z + rad + 1, QC)
    b.cone(x, z, y0 + body_h + 2, min(TOP - 2, y0 + body_h + spire_h), rad - 0.6, 0.4, cap)
    b.s(x, min(TOP, y0 + body_h + spire_h + 1), z, GO)
    for sx in (-1, 1):
        for sz in (-1, 1):
            px, pz = x + sx * rad, z + sz * rad
            b.f(px, y0 + body_h + 2, pz, px, y0 + body_h + 8, pz, QP)
            b.s(px, y0 + body_h + 9, pz, GO)


def great_spires(b):
    """Spires that must stand above the arch crown (the review's hard check)."""
    plan = [(45.0, 150, BANDS[2][1], 124, 72), (135.0, 150, BANDS[2][1], 124, 72),
            (240.0, 130, BANDS[3][1], 92, 70), (300.0, 130, BANDS[3][1], 92, 70)]
    for deg, r, floor, body, spire in plan:
        th = math.radians(deg)
        x = int(round(CX + r * math.cos(th)))
        z = int(round(CZ + r * math.sin(th)))
        if abs(x) < 106 and -1880 < z < -1650:
            continue
        if abs(x - CX) > plan_half(z) - 12:
            continue
        tower(b, x, z, floor, body, spire, rad=5)


def main():
    b = Builder()
    n = 0
    # upper terraces: 12 clusters each, offset from the avenues
    for k, floor, r_mid in ((2, BANDS[2][1], 168), (3, BANDS[3][1], 116)):
        for i in range(12):
            th = math.radians(15 + i * 30)
            x = int(round(CX + r_mid * math.cos(th)))
            z = int(round(CZ + r_mid * math.sin(th)))
            if abs(x) < 120 and -1870 < z < -1660:      # keep the portal clear
                continue
            if abs(x - CX) > plan_half(z) - 12:
                continue
            body = 26 + (i % 3) * 8
            spire = 22 + (i % 4) * 6
            tower(b, x, z, floor, body, spire, rad=4)
            n += 1
    # four tall spires on the middle terraces, the ones that break the outline
    for th_deg, floor, r in ((45, BANDS[1][1], 236), (135, BANDS[1][1], 236),
                             (225, BANDS[1][1], 236), (315, BANDS[1][1], 236)):
        th = math.radians(th_deg)
        x = int(round(CX + r * math.cos(th)))
        z = int(round(CZ + r * math.sin(th)))
        tower(b, x, z, floor, 52, 34, rad=5)
        n += 1
    great_spires(b)
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 spires')
    print('v5 spires:', n)


if __name__ == '__main__':
    main()
