"""Review fix — enlarge the great arch so the opening dominates the portal mass."""
import math
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from v3core import Builder, CX, CZ, Y_C, Y_T
from cc import Q, QC, QS, QP, GO, BG, QW, SB

Z0, Z1 = CZ + 14, CZ + 104
SPRING = Y_C + 22


def main():
    b = Builder()
    # 1) remove the stepped storeys above the arch
    b.f(CX - 72, Y_C + 41, Z0, CX + 72, Y_T, Z1, 'air')
    # 2) one continuous attic mass over the portal
    b.f(CX - 70, Y_C + 41, Z0 + 6, CX + 70, Y_C + 71, Z1 - 6, Q)
    b.f(CX - 71, Y_C + 72, Z0 + 5, CX + 71, Y_C + 73, Z1 - 5, QC)
    b.f(CX - 70, Y_C + 74, Z0 + 6, CX + 70, Y_C + 74, Z1 - 6, QS)
    # 3) re-carve the whole tunnel with the enlarged opening (r 45 -> 50)
    for z in range(Z0 + 2, Z1 - 1):
        t = (z - (Z0 + 2)) / float(Z1 - 3 - Z0)
        r = 45 + 5 * t
        span = int(math.floor(r))
        for x in range(-span, span + 1):
            dy = int(math.floor(math.sqrt(max(0.0, r * r - x * x))))
            b.f(CX + x, Y_C - 1, z, CX + x, SPRING + dy, z, 'air')
            if (z - Z0) % 4 == 0:
                b.s(CX + x, SPRING + dy, z, QC)
    # 4) archivolt rings at the enlarged radius
    for i, (rin, rout, zo) in enumerate(((50, 53, 1), (53, 57, 2), (57, 63, 3))):
        for x in range(-rout, rout + 1):
            y0 = SPRING + int(math.floor(math.sqrt(max(0.0, rin * rin - x * x)))) if abs(x) < rin else SPRING
            y1 = SPRING + int(math.floor(math.sqrt(max(0.0, rout * rout - x * x))))
            if y1 > y0:
                b.f(CX + x, y0, Z1 - 1 + zo, CX + x, y1, Z1 - 1 + zo, (QC, QW, Q)[i])
    b.f(CX - 2, SPRING + 46, Z1 + 3, CX + 2, SPRING + 56, Z1 + 3, GO)
    # 5) buttress piers framing the opening
    for sx in (-1, 1):
        for k in range(2):
            x = CX + sx * (52 + k * 8)
            b.f(x, Y_C + 6, Z1 + 1, x, Y_C + 40, Z1 + 1, QP)
            b.s(x, Y_C + 40, Z1 + 1, GO)
    b.flush(CX - 80, Z0 - 4, CX + 80, Z1 + 8, 'arch v2')
    print('arch enlarged')


if __name__ == '__main__':
    main()