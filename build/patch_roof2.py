p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""    d = z1 - z0
    layers = max(1, min(6, d // 2))""","""    d = z1 - z0
    layers = max(3, min(11, (d // 2) + 2))""")
s=s.replace("""    b.f(x0, y + layers, (z0 + z1) // 2, x1, y + layers, (z0 + z1) // 2, QC)""","""    b.f(x0, y + layers, (z0 + z1) // 2, x1, y + layers, (z0 + z1) // 2, QC)
    for gx in (x0, x1):                                  # gable ends with an oculus
        for i in range(layers):
            b.f(gx, y + i, z0 + i + 1, gx, y + i, z1 - i - 1, QW)
        b.f(gx, y + layers - 3, (z0 + z1) // 2 - 1, gx, y + layers - 1, (z0 + z1) // 2 + 1, BG)""")
open(p,'w',encoding='utf-8').write(s)
print('taller roofs with gable ends')
