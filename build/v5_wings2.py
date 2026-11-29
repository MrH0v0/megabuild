"""Give the palace wings real bays: window rows, string courses and a base course."""
from cc import Builder, Q, QC, QP, BG, SB, GO
from v5_mass import CX, CZ, BANDS

Y = BANDS[4][1]
Z0, Z1 = CZ - 126, CZ - 62

b = Builder()
for side in (-1, 1):
    xa, xb = sorted((CX + side * 56, CX + side * 70))
    for face_x in (xa, xb):
        for level in (Y + 14, Y + 34, Y + 56):
            b.f(face_x, level - 2, Z0 + 2, face_x, level - 2, Z1 - 2, QC)
            for z in range(Z0 + 5, Z1 - 3, 7):
                b.f(face_x, level, z, face_x, level + 9, z + 3, BG)
        b.f(face_x, Y + 76, Z0, face_x, Y + 77, Z1, QC)
b.flush(CX - 80, CZ - 136, CX + 80, CZ - 56, 'v5 wing bays')
print('v5 wing bays done')
