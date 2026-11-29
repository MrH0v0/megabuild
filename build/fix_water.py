"""Fix pass: contain the summit water (it flooded), and remove the detached rim boulders.
Run:  python build/fix_water.py
"""
import math
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cc import Builder, CX, CZ, QS, QC, WA, mc


def main():
    # ---- 1. surgically remove every water block over the plaza, then rebuild a contained basin
    cmds = []
    for y0 in range(1971, 1978, 3):
        y1 = min(y0 + 2, 1977)
        cmds.append(f'fill {CX - 36} {y0} {CZ - 34} {CX + 36} {y1} {CZ + 34} air replace water')
    cmds.append(f'fill {CX - 36} 1970 {CZ - 34} {CX + 36} 1970 {CZ + 34} smooth_quartz replace water')
    with mc.loaded_area((CX - 36, CZ - 34, CX + 36, CZ + 34)):
        for c, o in mc.cmds(cmds):
            print(c, '->', o)

    b = Builder()
    # raised kerb + flush mirror pool
    b.ring(CX, CZ, 8, 7, 1971, 1971, QC)
    b.ring(CX, CZ, 8, 8, 1972, 1972, 'quartz_slab')
    b.disc(CX, CZ, 6, 1970, 1970, WA)
    # a modest jet, capped so it cannot spill
    b.f(CX, 1971, CZ, CX, 1974, CZ, WA)
    b.s(CX, 1975, CZ, QC)
    b.f(CX - 1, 1975, CZ - 1, CX + 1, 1975, CZ + 1, QC)
    b.s(CX, 1976, CZ, 'gold_block')
    b.flush(CX - 12, CZ - 12, CX + 12, CZ + 12, 'basin')

    # ---- 2. delete the boulders that floated clear of the island silhouette
    b = Builder()
    for (x, z) in [(-108, CZ + 26), (-99, CZ - 62), (107, CZ - 26), (91, CZ + 93),
                   (-84, CZ - 99), (101, CZ + 76), (-110, CZ - 18), (110, CZ + 12)]:
        b.f(x - 8, 1925, z - 8, x + 8, 1943, z + 8, 'air')
    b.flush(CX - 120, CZ - 110, CX + 120, CZ + 110, 'loose rocks')

    # ---- 3. re-place small rock outcrops actually attached to the plateau rim
    b = Builder()
    for (ang, rad, h) in ((20, 100, 4), (75, 100, 3), (140, 99, 4), (200, 100, 3),
                          (250, 99, 4), (310, 100, 3)):
        a = math.radians(ang)
        x = CX + int(round(rad * math.cos(a)))
        z = CZ + int(round(rad * math.sin(a)))
        b.disc(x, z, 4, 1930, 1930 + h, 'calcite')
        b.disc(x, z, 3, 1931 + h, 1931 + h, 'grass_block')
    b.flush(CX - 105, CZ - 105, CX + 105, CZ + 105, 'rim rocks')


if __name__ == '__main__':
    main()