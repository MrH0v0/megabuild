"""Wipe everything above the plateau floor so terraces can be rebuilt at new radii."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cc import Builder, CX, CZ


def main():
    b = Builder()
    b.f(CX - 104, 1931, CZ - 104, CX + 104, 2031, CZ + 104, 'air')
    b.flush(CX - 110, CZ - 110, CX + 110, CZ + 110, 'wipe city')


if __name__ == '__main__':
    main()