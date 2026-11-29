"""v5 stage B3 — pierce the portal's flanks: three storeys of arcaded openings on each
side of the great arch, so the south face reads as a screen instead of a slab.

Run:  python build/v5_arch3.py
"""
from cc import Builder, Q, QS, QC, QP, QW, SB, GO, QSL
from v5_mass import CX, BANDS
from v5_arch import Z0, Z1, X0, X1, Y_BASE, Y_DECK, SPRING, R_OPEN, Y_TOP

ROWS = (Y_BASE + 6, Y_BASE + 30, Y_BASE + 54)


def main():
    b = Builder()
    for side in (-1, 1):
        for y0 in ROWS:
            b.f(CX + side * 60, y0 - 1, Z1 - 4, CX + side * 99, y0 - 1, Z1, QC)   # sill
            for step in range(0, 5):
                xa = CX + side * (62 + step * 8)
                xb = xa + side * 4
                x1, x2 = sorted((xa, xb))
                b.f(x1, y0, Z1 - 3, x2, y0 + 11, Z1, 'air')                        # opening
                b.f(x1, y0 + 12, Z1 - 3, x2, y0 + 12, Z1, Q)                       # lintel
        b.f(CX + side * 58, ROWS[0] - 4, Z1 + 1, CX + side * 99, ROWS[0] - 3, Z1 + 1, QC)
        b.f(CX + side * 58, ROWS[1] - 4, Z1 + 1, CX + side * 99, ROWS[1] - 3, Z1 + 1, QC)
        b.f(CX + side * 58, SPRING + 2, Z1 + 1, CX + side * 99, SPRING + 3, Z1 + 1, QC)
        # pinnacles on the flank tops
        for px in (58, 74, 90, 99):
            b.f(CX + side * px, Y_TOP - 8, Z1 + 1, CX + side * px, Y_TOP - 2, Z1 + 1, QP)
            b.s(CX + side * px, Y_TOP - 1, Z1 + 1, GO)
    b.flush(X0 - 10, Z0 - 10, X1 + 10, Z1 + 10, 'v5 arch3')
    print('v5 arch3 done')


if __name__ == '__main__':
    main()
