import math
from cc import Builder, ST, DS, TU, AN, CA, Q, QS, QC, QP
from v5_mass import CX, CZ, BANDS, Y_FOOT

def main():
    b = Builder()
    # 1) remove the 62-block skirt that pushed the visible height to Y=1598
    span = int(BANDS[0][0] * 1.06)
    for z in range(CZ - span, CZ + span + 1):
        dz = z - CZ
        half = int(math.sqrt(max(0.0, span * span - dz * dz)))
        b.f(CX - half, 1560, z, CX + half, Y_FOOT - 1, z, 'air')
    # 2) rock outcrops + buttress spurs on the base face
    for deg in range(0, 360, 15):
        a = math.radians(deg)
        r = BANDS[0][0]
        x = int(round(CX + r * math.cos(a)))
        z = int(round(CZ + r * math.sin(a)))
        h = 18 + (deg % 45)
        b.f(x - 3, Y_FOOT, z - 3, x + 3, Y_FOOT + h, z + 3, ST if deg % 30 else DS)
        b.f(x - 2, Y_FOOT + h + 1, z - 2, x + 2, Y_FOOT + h + 4, z + 2, AN)
    # 3) three waterfall strips down the base face
    for deg in (75, 90, 105):
        a = math.radians(deg)
        for i in range(26):
            r = BANDS[0][0] + 4 - i * 0.15
            x = int(round(CX + r * math.cos(a)))
            z = int(round(CZ + r * math.sin(a)))
            b.f(x, Y_FOOT + 6 + i * 3, z, x, Y_FOOT + 8 + i * 3, z, 'water')
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 base')
    print('v5 base done')

if __name__ == '__main__':
    main()
