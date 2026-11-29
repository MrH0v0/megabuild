p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""    h = int(34 + h2(x0, z0, 3) * 30)                   # tall enough to bite over the terrace edge
    h = max(28, min(h, 64))""", """    h = int(16 + h2(x0, z0, 3) * 22)                   # roofs stay near the terrace edge
    h = max(12, min(h, 38))""")
s=s.replace("""    block = Q if h2(x0, z0, 5) > 0.22 else CA
    b.f(x0, F + 1, z0, x1, top, z1, block)""", """    block = Q if h2(x0, z0, 5) > 0.22 else CA
    b.f(x0, F + 1, z0, x1, F + 70, z1, 'air')          # clear any previous volume
    b.f(x0, F + 1, z0, x1, top, z1, block)""")
s=s.replace("""    if fam < 0.40:
        gable(b, x0, z0, x1, z1, top + 1)
    elif fam < 0.58:""", """    if fam < 0.52:
        gable(b, x0, z0, x1, z1, top + 1)
    elif fam < 0.74:""")
s=s.replace("""    elif fam < 0.74:
        b.f(x0 + 1, top + 1, z0 + 1, x1 - 1, top + 2, z1 - 1, Q)
        b.f(x0 + 1, top + 3, z0 + 1, x1 - 1, top + 3, z1 - 1, QC)
        apex = b.dome(cx, cz, top + 4, min(w, d) / 2.0 - 1.2, BC, ribs=4, rib_block=GO)
        b.s(cx, apex + 1, cz, GO)
    else:""", """    elif fam < 0.90:
        b.f(x0 + 1, top + 1, z0 + 1, x1 - 1, top + 2, z1 - 1, Q)
        b.f(x0 + 1, top + 3, z0 + 1, x1 - 1, top + 3, z1 - 1, QC)
        b.f(x0 + 2, top + 4, z0 + 2, x1 - 2, top + 4, z1 - 2, QSL)
        b.s(cx, top + 5, cz, GO)
    else:""")
open(p,'w',encoding='utf-8').write(s)
print('fabric heights patched')
