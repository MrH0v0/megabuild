p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("            if r < R_in + 3 or r > R_out - 2:", "            if r < R_in + 12 or r > R_out - 1:")
s=s.replace("""    h = int(9 + h2(x0, z0, 3) * 16 + (3 - k) * 3)      # taller toward the crown
    h = max(8, min(h, 34))""", """    h = int(34 + h2(x0, z0, 3) * 30)                   # tall enough to bite over the terrace edge
    h = max(28, min(h, 64))""")
s=s.replace("""    # window bands on all four faces
    for yy in (F + 5, F + 11):
        if yy + 1 < top - 1:
            b.f(x0 + 1, yy, z1, x1 - 1, yy + 1, z1, BG)
            b.f(x0 + 1, yy, z0, x1 - 1, yy + 1, z0, BG)
            b.f(x0, yy, z0 + 1, x0, yy + 1, z1 - 1, BG)
            b.f(x1, yy, z0 + 1, x1, yy + 1, z1 - 1, BG)""", """    # per-bay openings, not a continuous glazing band
    for level in (F + 6, F + 20):
        if level + 6 > top - 2:
            continue
        for zz in (z0, z1):
            b.f(x0 + 1, level - 1, zz, x1 - 1, level - 1, zz, QC)
            for x in range(x0 + 2, x1 - 1, 4):
                b.f(x, level, zz, x + 1, level + 4, zz, BG)
        for xx in (x0, x1):
            b.f(xx, level - 1, z0 + 1, xx, level - 1, z1 - 1, QC)
            for z in range(z0 + 2, z1 - 1, 4):
                b.f(xx, level, z, xx, level + 4, z + 1, BG)""")
open(p,'w',encoding='utf-8').write(s)
print('fabric patched')
