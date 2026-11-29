"""v5 stage F — the forecourt in front of the great arch: paved precinct, obelisk,
twin colonnade screens and a fountain, so the approach is designed rather than bare.

Run:  python build/v5_dress.py
"""
from cc import Builder, Q, QS, QC, QP, QW, SB, BC, BG, GO, LA, LTH, QSL, MO, CF
from v5_mass import CX, CZ, BANDS

F = BANDS[2][1]          # 1830, the wide terrace below the portal


def main():
    b = Builder()
    z0, z1 = CZ + 138, CZ + 186          # -1662 .. -1614, the apron below the portal
    # paving + kerb
    b.f(CX - 92, F, z0, CX + 92, F, z1, QSL)
    b.f(CX - 92, F, z0, CX - 91, F + 1, z1, QC)
    b.f(CX + 91, F, z0, CX + 92, F + 1, z1, QC)
    b.f(CX - 92, F, z1, CX + 92, F + 1, z1, QC)
    # twin colonnade screens flanking the approach
    for side in (-1, 1):
        x = CX + side * 34
        for z in range(z0 + 2, z1 - 1, 4):
            b.f(x, F + 1, z, x, F + 9, z, QP)
            b.s(x, F + 10, z, QC)
        b.f(x, F + 11, z0 + 1, x, F + 12, z1 - 1, QW)
        for z in range(z0 + 4, z1 - 2, 8):
            b.f(x - side, F + 11, z, x, F + 12, z + 1, QC)
    # obelisk on the axis
    b.f(CX - 2, F + 1, CZ + 150, CX + 2, F + 3, CZ + 154, SB)
    b.f(CX - 1, F + 4, CZ + 151, CX + 1, F + 34, CZ + 153, Q)
    b.f(CX - 1, F + 35, CZ + 151, CX + 1, F + 35, CZ + 153, QC)
    b.s(CX, F + 36, CZ + 152, GO)
    # fountain basins at the flanks
    for side in (-1, 1):
        fx, fz = CX + side * 62, CZ + 152
        b.ring(fx, fz, 7, 5, F, F, QC)
        b.ring(fx, fz, 5, 4, F, F, 'water')
        b.f(fx, F + 1, fz, fx, F + 5, fz, QP)
        b.s(fx, F + 6, fz, GO)
    # lamp posts along the kerb
    for x in range(CX - 80, CX + 81, 16):
        b.f(x, F + 1, z1 - 1, x, F + 4, z1 - 1, QP)
        b.s(x, F + 5, z1 - 1, LA)
    b.flush(CX - 100, z0 - 6, CX + 100, z1 + 6, 'v5 forecourt')
    print('v5 forecourt done')


if __name__ == '__main__':
    main()
