import math
from cc import Builder, Q, QS, QC, QP, QW, GO, QSL, SB, BC
from v5_mass import CX, CZ, BANDS
import v5_mass as M

def boundary(theta, k):
    lo, hi = 4.0, BANDS[0][0] * 1.45
    for _ in range(26):
        mid = (lo + hi) / 2
        if M.tier_at(theta, mid) >= k + 1:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2

b = Builder()
for k in range(1, 5):
    R, floor = BANDS[k]
    n = max(48, int(2 * math.pi * (R + 10) / 4))
    for i in range(n):
        th = 2 * math.pi * i / n
        r = R + 10
        x = int(round(CX + r * math.cos(th)))
        z = int(round(CZ + r * math.sin(th)))
        if k == 1:                                   # blind arches
            if i % 7 < 3:
                b.f(x, floor + 1, z, x, floor + 9, z, QSL)
        elif k == 2:                                 # corbel course
            b.f(x, floor, z, x, floor + 1, z, QC)
        elif k == 3:                                 # double colonnade
            if i % 6 < 1:
                b.f(x, floor + 1, z, x, floor + 12, z, QP)
                b.s(x, floor + 13, z, QC)
        else:                                        # parapet + finials
            b.f(x, floor + 1, z, x, floor + 3, z, QW)
            if i % 18 == 0:
                b.f(x, floor + 4, z, x, floor + 8, z, QP)
                b.s(x, floor + 9, z, GO)
b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 tier styles')
print('v5 tier styles done')
