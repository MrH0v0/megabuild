"""Tie the twin towers into the portal with arched links, and open the base wall."""
import math
from cc import Builder, Q, QS, QC, QP, QW, GO, SB
from v5_mass import CX, CZ, BANDS
from v5_arch import Z0, Z1, X0, X1, Y_BASE, Y_TOP

b = Builder()
# 1) three arched links between the portal flanks and each tower
for side in (-1, 1):
    x0, x1 = sorted((CX + side * 100, CX + side * 106))
    for y in (Y_BASE + 30, Y_BASE + 70, Y_BASE + 110):
        b.f(x0, y, CZ - 40, x1, y + 2, CZ + 30, Q)
        b.f(x0, y - 2, CZ - 38, x1, y - 1, CZ - 20, QC)
        b.f(x0, y - 2, CZ + 10, x1, y - 1, CZ + 28, QC)
# 2) big arcade openings in the base wall, every 26 blocks of arc
R, floor = BANDS[0]
n = int(2 * math.pi * (R + 4))
for i in range(n):
    th = 2 * math.pi * i / n
    if (i % 26) >= 12:
        continue
    for off in range(10):
        r = R + 12 - off
        x = int(round(CX + r * math.cos(th)))
        z = int(round(CZ + r * math.sin(th)))
        b.f(x, floor - 40, z, x + 1, floor - 22, z + 1, 'air')
    x = int(round(CX + (R + 4) * math.cos(th)))
    z = int(round(CZ + (R + 4) * math.sin(th)))
    b.f(x, floor - 21, z, x + 1, floor - 21, z + 1, QC)
b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 links')
print('v5 links done')
