"""Ceremonial stair from band2 up to the portal apron, with parapets and lamps."""
from cc import Builder, Q, QS, QC, QP, QW, GO, LA
from v5_mass import CX, CZ, BANDS

Y_LO, Y_HI = BANDS[2][1], BANDS[3][1]      # 1830 -> 1860
Z0, Z1 = CZ + 138, CZ + 164                 # -1662 .. -1636

b = Builder()
span = Z1 - Z0
for i, z in enumerate(range(Z0, Z1 + 1)):
    y = Y_LO + (i * (Y_HI - Y_LO)) // span
    b.f(CX - 13, y, z, CX + 13, y, z, QS)
    b.f(CX - 13, y - 2, z, CX + 13, y - 1, z, Q)
    if i % 5 == 0:
        b.f(CX - 13, y + 1, z, CX + 13, y + 1, z, QC)
for side in (-1, 1):
    x = CX + side * 14
    for i, z in enumerate(range(Z0, Z1 + 1)):
        y = Y_LO + (i * (Y_HI - Y_LO)) // span
        b.f(x, y + 1, z, x, y + 3, z, QP)
        if i % 8 == 0:
            b.s(x, y + 4, z, LA)
b.flush(CX - 20, Z0 - 4, CX + 20, Z1 + 4, 'v5 stair')
print('v5 stair done')
