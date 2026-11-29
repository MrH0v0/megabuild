p='v5_arch2.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""        for z in range(CZ - 22, Z1 - 2, 7):
            b.f(x, Y_BASE + 6, z, x, Y_DECK + 56, z, QP)""","""        for z in range(CZ - 22, Z1 - 2, 7):
            b.f(x, Y_BASE + 6, z, x, Y_BASE + 142, z, QP)""")
s=s.replace("""        b.f(x, Y_BASE + 6, Z0, x, Y_BASE + 7, Z1, QC)""","""        b.f(x, Y_BASE + 6, Z0, x, Y_BASE + 7, Z1, QC)
        b.f(x, Y_BASE + 143, Z0 + 4, x, Y_BASE + 144, Z1 - 2, QC)""")
open(p,'w',encoding='utf-8').write(s)
print('side faces articulated to 2002')
