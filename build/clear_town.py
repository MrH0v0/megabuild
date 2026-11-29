"""Clear the town volume (everything above each terrace floor, r 34.5..96) so the town can be
rebuilt at final density.  Terrace decoration is restored by redecorate.py, the avenue by batch5.
Run:  python build/clear_town.py
"""
import math
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cc import Builder, CX, CZ

BANDS = [(34.5, 50.5, 1960), (50.5, 66.5, 1950), (66.5, 84.5, 1940), (84.5, 96.0, 1930)]


def main():
    b = Builder()
    for lo, hi, floor in BANDS:
        for dz in range(-int(hi), int(hi) + 1):
            z = CZ + dz
            outer = math.sqrt(max(0.0, hi * hi - dz * dz))
            inner = math.sqrt(max(0.0, lo * lo - dz * dz))
            if outer <= 0:
                continue
            if outer > inner:
                b.f(CX - int(outer), floor + 1, z, CX - int(inner) - 1, 2031, z, 'air')
                b.f(CX + int(inner) + 1, floor + 1, z, CX + int(outer), 2031, z, 'air')
    b.flush(CX - 100, CZ - 100, CX + 100, CZ + 100, 'clear town')


if __name__ == '__main__':
    main()