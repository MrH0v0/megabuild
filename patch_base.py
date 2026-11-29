p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""                g.append(box(x - CELL // 2, hi - 1, z - CELL // 2, x + CELL // 2 - 1, hi,
                             z + CELL // 2 - 1, 'stone'))                     # plate""",
"""                if hi == 1150:
                    g.append(box(x - CELL // 2, hi - 1, z - CELL // 2, x + CELL // 2 - 1, hi,
                                 z + CELL // 2 - 1, 'stone'))                 # only the top plate""")
open(p,'w',encoding='utf-8').write(s)
print('base plates only on the top course')
