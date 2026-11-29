"""v5 stage H — the crown above the arch becomes two arcade bands instead of a plain wall:
through openings, piers, double cornices and a parapet with finials.

Run:  python build/v5_arch8.py
"""
from cc import Builder, Q, QS, QC, QP, QW, GO
from v5_mass import CX
from v5_arch import Z0, Z1, X0, X1, Y_TOP

ROWS = ((1954, 17), (1980, 17))       # (bottom, height) of each arcade band


def main():
    b = Builder()
    for y0, h in ROWS:
        for x in range(-92, 93, 13):
            b.f(x, y0, Z1 - 13, x + 7, y0 + h, Z1 + 1, 'air')      # through opening
            b.f(x, y0 + h + 1, Z1 - 13, x + 7, y0 + h + 2, Z1 + 1, QC)   # arch head
            b.f(x - 1, y0 - 1, Z1, x + 8, y0 - 1, Z1 + 1, QS)      # sill
        b.f(-96, y0 + h + 4, Z1 - 1, 96, y0 + h + 6, Z1 + 1, QC)   # cornice between bands
    # parapet with finials at the very top
    b.f(-96, 2024, Z1 - 1, 96, 2025, Z1 + 1, QC)
    for x in range(-92, 93, 26):
        b.f(x, 2026, Z1 - 1, x, 2029, Z1 - 1, QP)
        b.s(x, 2030, Z1 - 1, GO)
    b.flush(X0 - 10, Z0 - 10, X1 + 10, Z1 + 10, 'v5 crown arcades')
    print('v5 crown arcades done')


if __name__ == '__main__':
    main()
