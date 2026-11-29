p='v5_mass.py'
s=open(p,encoding='utf-8').read()
s=s.replace("b.f(x, y_low + 1, z, x + 1, y_top - 13, z + 1, 'air')   # 2x2 footprint: diagonals stay open",
            "b.f(x, y_low + 1, z, x + 1, y_top - 9, z + 1, 'air')   # 2x2 footprint: diagonals stay open")
s=s.replace("b.f(x, y_top - 12, z, x + 1, y_top - 12, z + 1, QC)",
            "b.f(x, y_top - 8, z, x + 1, y_top - 8, z + 1, QC)")
open(p,'w',encoding='utf-8').write(s)

p='v5_arch.py'
s=open(p,encoding='utf-8').read()
s=s.replace("SPRING = 1954\nR_OPEN = 62", "SPRING = 1894\nR_OPEN = 58")
s=s.replace('''def attic(b):
    """Colonnade band and cornice over the crown of the arch."""
    y0 = SPRING + R_OPEN + 2
    for x in range(X0 + 6, X1 - 5, 4):
        b.f(x, y0 + 1, Z1 - 2, x, Y_TOP - 4, Z1 - 2, QP)
    b.f(X0 + 4, Y_TOP - 3, Z1 - 3, X1 - 4, Y_TOP - 2, Z1 + 1, QC)
    b.f(X0 + 6, Y_TOP - 1, Z1 - 2, X1 - 6, Y_TOP - 1, Z1, QS)
    for x in range(X0 + 8, X1 - 7, 8):
        b.f(x, y0 + 2, Z1 - 3, x + 2, Y_TOP - 6, Z1 - 3, BG)''','''def attic(b):
    """Two colonnade bands, double cornice and a parapet over the crown of the arch."""
    y0 = SPRING + R_OPEN + 2                      # 1952
    mid = y0 + 28
    for band_lo, band_hi in ((y0 + 1, mid), (mid + 9, Y_TOP - 11)):
        for x in range(X0 + 6, X1 - 5, 5):
            b.f(x, band_lo, Z1 - 2, x, band_hi, Z1 - 2, QP)
            b.s(x, band_hi + 1, Z1 - 2, QC)
        for x in range(X0 + 8, X1 - 7, 10):
            b.f(x, band_lo + 4, Z1 - 3, x + 3, band_lo + 12, Z1 - 3, BG)
        b.f(X0 + 4, band_hi + 2, Z1 - 3, X1 - 4, band_hi + 4, Z1 + 1, QC)
    b.f(X0 + 6, Y_TOP - 3, Z1 - 2, X1 - 6, Y_TOP - 2, Z1 + 1, QC)
    for x in range(X0 + 8, X1 - 7, 6):
        b.s(x, Y_TOP - 1, Z1 - 1, QW)
    for px in (X0 + 2, X1 - 2):
        b.f(px, Y_TOP - 2, Z1 - 1, px, Y_TOP + 0, Z1 - 1, QP)''')
open(p,'w',encoding='utf-8').write(s)
print('arch patched')
