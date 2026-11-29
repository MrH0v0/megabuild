import re, io
p = 'v5_mass.py'
s = open(p, encoding='utf-8').read()
s = s.replace("""Y_FOOT = 1686
BASE_TOP = 1730
TOP = 2031""", """Y_FOOT = 1660
BASE_TOP = 1764
TOP = 2031""")
s = s.replace("""BANDS = [
    (320, 1740),
    (252, 1800),
    (190, 1856),
    (136, 1908),
    (92, 1956),
]""", """BANDS = [
    (320, 1764),
    (252, 1798),
    (192, 1830),
    (138, 1860),
    (92, 1888),
]""")
s = s.replace("CORE_TOP = 1992", "CORE_TOP = 1956")
s = s.replace("def arch_wall(b, radius, y_low, y_top, thick=8, period=12, open_w=5, depth=5):",
              "def arch_wall(b, radius, y_low, y_top, thick=12, period=14, open_w=8, depth=8):")
s = s.replace("b.f(x, y_low + 1, z, x + 1, y_top - 9, z + 1, 'air')   # 2x2 footprint: diagonals stay open",
              "b.f(x, y_low + 1, z, x + 1, y_top - 13, z + 1, 'air')   # 2x2 footprint: diagonals stay open")
s = s.replace("b.f(x, y_top - 8, z, x + 1, y_top - 8, z + 1, QC)",
              "b.f(x, y_top - 12, z, x + 1, y_top - 12, z + 1, QC)")
open(p, 'w', encoding='utf-8').write(s)
print('mass patched')
