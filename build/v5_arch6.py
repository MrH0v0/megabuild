from cc import Builder, Q, QS, QC, QP, QW, GO
from v5_mass import CX, CZ
from v5_arch import Z1, Y_TOP

b = Builder()
# small temple crown on the attic so the top does not read as a bare slab edge
for x in range(-44, 45, 11):
    for z in (Z1 - 30, Z1 - 18):
        b.f(x, 2024, z, x, 2029, z, QP)
        b.s(x, 2030, z, QC)
b.f(-46, 2030, Z1 - 33, 46, 2031, Z1 - 15, QS)
b.f(-8, 2031, Z1 - 30, 8, 2031, Z1 - 18, QC)
b.f(0, 2031, Z1 - 24, 0, 2031, Z1 - 24, GO)
b.flush(CX - 60, Z1 - 40, CX + 60, Z1 - 10, 'v5 crown temple')
print('v5 crown temple done')
