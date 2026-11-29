"""v5 stage G2 — spread mountain foot: the massif sits on a widening rock apron, not a plate."""
import math
from cc import Builder, ST, DS, TU, AN, CA, MO, GR
from v5_mass import CX, CZ, BANDS, Y_FOOT

def main():
    b = Builder()
    # widening apron: three rock courses stepping out and down
    for r, y0, y1, blk in ((382, 1608, 1632, DS), (362, 1632, 1646, ST), (342, 1646, 1659, AN)):
        b.disc(CX, CZ, r, y0, y1, blk)
    # rocky spurs radiating from the foot
    for deg in range(0, 360, 30):
        a = math.radians(deg)
        for i in range(14):
            r = 334 + i * 4
            x = int(round(CX + r * math.cos(a)))
            z = int(round(CZ + r * math.sin(a)))
            h = 14 + (i * 3) % 12
            b.f(x - 2, 1632, z - 2, x + 2, 1632 + h, z + 2, ST if i % 2 else DS)
    # green shelf on the apron
    for deg in range(0, 360, 12):
        a = math.radians(deg)
        r = 366
        x = int(round(CX + r * math.cos(a)))
        z = int(round(CZ + r * math.sin(a)))
        b.f(x - 3, 1647, z - 3, x + 3, 1647, z + 3, MO if deg % 24 else GR)
    b.flush(CX - 400, CZ - 400, CX + 400, CZ + 400, 'v5 foot')
    print('v5 foot done')

if __name__ == '__main__':
    main()
