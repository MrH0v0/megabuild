from cc import Builder, Q, QC, QP, GO, QW
from v5_mass import CX
from v5_arch import Z0, Z1, X0, X1, Y_TOP

b = Builder()
for side in (-1, 1):
    for x in range(60, 100, 4):
        px = CX + side * x
        b.f(px, 1936, Z1 + 1, px + side, 1938, Z1 + 1, QC if (x // 4) % 2 else GO)
    b.f(CX + side * 60, 1944, Z1 + 1, CX + side * 99, 1945, Z1 + 1, QC)
b.f(CX - 3, 1946, Z1 + 2, CX + 3, 1952, Z1 + 2, GO)
b.flush(X0 - 10, Z0 - 6, X1 + 10, Z1 + 6, 'v5 frieze')
print('v5 frieze done')
