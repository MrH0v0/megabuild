p='v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""    t = (dz + half) / D                       # 0 back .. 1 front
    left = -W // 2
    right = W // 2 if dz < 0 else W // 2 - 260 * (t ** 1.6)   # front right corner cut back
    return left <= dx <= right""",
"""    t = (dz + half) / D                       # 0 back .. 1 front
    left = -W // 2
    # the right flank is cut back into a bay so the gate stands at the edge of the mass
    right = W // 2 - 320 * max(0.0, (t - 0.35)) ** 1.2
    return left <= dx <= right""")
s=s.replace("""    cx, spring, r = CX + 300, 1430, 264
    z0, z1 = CZ + 300, CZ + 460""",
"""    cx, spring, r = CX + 620, 1430, 230
    z0, z1 = CZ + 320, CZ + 470""")
open(p,'w',encoding='utf-8').write(s)
print('gate moved to the right flank, footprint bay cut')
