from cc import Builder, Q, QS, QC, QP, GO
from v5_mass import CX
from v5_arch import Z0, Z1, X0, X1, Y_TOP

b = Builder()
# step the crown back in both axes instead of leaving a hood over the north setback
b.f(X0 - 2, 2011, Z0 - 2, CX - 77, Y_TOP, Z1 + 2, 'air')
b.f(CX + 77, 2011, Z0 - 2, X1 + 2, Y_TOP, Z1 + 2, 'air')
b.f(X0 - 2, 2023, Z0 - 2, CX - 57, Y_TOP, Z1 + 2, 'air')
b.f(CX + 57, 2023, Z0 - 2, X1 + 2, Y_TOP, Z1 + 2, 'air')
# cornices on the two new setbacks
b.f(CX - 78, 2011, Z1 - 1, CX - 76, 2012, Z1 + 1, QC)
b.f(CX + 76, 2011, Z1 - 1, CX + 78, 2012, Z1 + 1, QC)
b.f(CX - 58, 2023, Z1 - 1, CX - 56, 2024, Z1 + 1, QC)
b.f(CX + 56, 2023, Z1 - 1, CX + 58, 2024, Z1 + 1, QC)
# parapet + finials on the top
b.f(CX - 56, Y_TOP, Z1 - 2, CX + 56, Y_TOP, Z1 + 1, QS)
for px in (CX - 54, CX - 18, CX + 18, CX + 54):
    b.f(px, Y_TOP - 6, Z1 - 1, px, Y_TOP - 2, Z1 - 1, QP)
    b.s(px, Y_TOP - 1, Z1 - 1, GO)
b.flush(X0 - 10, Z0 - 10, X1 + 10, Z1 + 10, 'v5 crown steps')
print('v5 crown steps done')
