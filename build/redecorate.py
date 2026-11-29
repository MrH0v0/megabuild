"""Re-apply the terrace decoration (cornices, blue friezes, pilasters, windows, balustrades)
after clear_town.py.   Run:  python build/redecorate.py
"""
import math
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cc import Builder, CX, CZ, Y_OUT, TIERS, Q, QS, QC, QP, QW, SB, BC, BG, GO

AVE_HALF = 9
SIDE_HALF = 5


def in_ave(x, z, margin=1):
    dx, dz = x - CX, z - CZ
    if abs(dx) <= AVE_HALF + margin and dz >= 0:
        return True
    if abs(dx) <= SIDE_HALF + margin and dz <= 0:
        return True
    if abs(dz) <= SIDE_HALF + margin and dx >= 0:
        return True
    if abs(dz) <= SIDE_HALF + margin and dx <= 0:
        return True
    return False


def main():
    b = Builder()
    for r, floor in TIERS:
        b.ring(CX, CZ, r, r - 1, Y_OUT, Y_OUT + 5, SB)
        b.ring(CX, CZ, r, r - 1, floor - 3, floor - 2, BC)
        b.ring(CX, CZ, r + 1, r, floor - 1, floor - 1, QC)
        steps = max(16, int(2 * math.pi * r / 9))
        for k in range(steps):
            a = 2 * math.pi * k / steps
            x = CX + int(round(r * math.cos(a)))
            z = CZ + int(round(r * math.sin(a)))
            if in_ave(x, z):
                continue
            b.column(x, z, Y_OUT + 6, floor - 4, QP)
            b.s(x, floor - 4, z, GO)
        for k in range(0, 360, 11):
            a = math.radians(k)
            x = CX + int(round(r * math.cos(a)))
            z = CZ + int(round(r * math.sin(a)))
            if in_ave(x, z):
                continue
            b.f(x, floor - 7, z, x, floor - 4, z, BG)
        rr = r - 1
        n = max(24, int(2 * math.pi * rr / 3))
        for k in range(n):
            a = 2 * math.pi * k / n
            x = CX + int(round(rr * math.cos(a)))
            z = CZ + int(round(rr * math.sin(a)))
            if in_ave(x, z):
                continue
            b.s(x, floor + 1, z, QW)
            b.s(x, floor + 2, z, QW)
            if k % 3 == 0:
                b.s(x, floor + 3, z, QC)
                b.s(x, floor + 4, z, GO)
    b.flush(CX - 105, CZ - 105, CX + 105, CZ + 105, 'redecorate')


if __name__ == '__main__':
    main()