p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""def shelf_of(x, z):
    t = ((CZ + D // 2) - z) / D
    peak = math.exp(-((x - (CX - 380)) ** 2) / (2 * 640 ** 2))
    return int(max(0, min(5, round(t * 5.0 + peak * 2.0))))""",
"""def shelf_of(x, z):
    \"\"\"Height rises toward a peak left of the axis; noise keeps the terraces off rings.\"\"\"
    px, pz = CX - 300, CZ - 120
    d = math.hypot(x - px, (z - pz) * 0.78)
    t = max(0.0, 1.0 - d / 1180.0)
    wobble = 0.55 * math.sin(x / 240.0) * math.cos(z / 260.0)
    return int(max(0, min(5, round(t * 5.6 + wobble))))""")
open(p,'w',encoding='utf-8').write(s)
print('shelf height now radial from a peak with noise')
