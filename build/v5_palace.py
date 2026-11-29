"""v5 stage J — palace wings and courtyard on the acropolis, so the summit is a complex, not a box."""
from cc import Builder, Q, QS, QC, QP, QW, SB, BC, BG, GO, QSL, LA, MO
from v5_mass import CX, CZ, BANDS

Y = BANDS[4][1]        # 1888 deck
Z0, Z1 = CZ - 126, CZ - 62

b = Builder()
for side in (-1, 1):
    xa, xb = sorted((CX + side * 56, CX + side * 70))
    b.f(xa, Y, Z0, xb, Y + 80, Z1, Q)
    b.f(xa, Y, Z0, xb, Y + 4, Z1, SB)
    b.f(xa - 1, Y + 81, Z0 - 1, xb + 1, Y + 82, Z1 + 1, QC)
    b.f(xa - 1, Y + 40, Z0, xb + 1, Y + 41, Z1, QC)
    inner = CX + side * 56
    for z in range(Z0 + 4, Z1 - 1, 6):
        b.f(inner, Y + 5, z, inner, Y + 34, z, QP)
        b.s(inner, Y + 35, z, QC)
    for z in range(Z0 + 6, Z1 - 2, 10):
        b.f(inner, Y + 48, z, inner, Y + 62, z + 3, BG)
    for px, pz in ((xa, Z0), (xb, Z0), (xa, Z1), (xb, Z1)):
        b.f(px, Y + 83, pz, px, Y + 90, pz, QP)
        b.s(px, Y + 91, pz, GO)
# courtyard floor + fountain between the wings
b.f(CX - 54, Y, CZ - 120, CX + 54, Y, CZ - 66, QSL)
b.ring(CX, CZ - 94, 10, 7, Y, Y, QC)
b.ring(CX, CZ - 94, 7, 6, Y, Y, 'water')
b.f(CX, Y + 1, CZ - 94, CX, Y + 7, CZ - 94, QP)
b.s(CX, Y + 8, CZ - 94, GO)
for x in range(CX - 48, CX + 49, 16):
    b.f(x, Y + 1, CZ - 70, x, Y + 4, CZ - 70, QP)
    b.s(x, Y + 5, CZ - 70, LA)
b.flush(CX - 80, CZ - 136, CX + 80, CZ - 56, 'v5 palace wings')
print('v5 palace wings done')
