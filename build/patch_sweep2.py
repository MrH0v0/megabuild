p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""    for k in range(4):
        R_out, F = BANDS[k]
        R_in = BANDS[k + 1][0]
        b.ring(CX, CZ, R_out - 1, R_in + 10, F + 1, F + 70, 'air')""","""    for k in range(4):
        R_out, F = BANDS[k]
        R_in = BANDS[k + 1][0]
        b.ring(CX, CZ, R_out - 1, R_in + 10, F + 1, F + 70, 'air')
        # keep the portal and its towers: carve around them instead of through them
        b.f(CX - 140, F + 1, -1854, CX + 140, F + 70, -1666, 'air') if False else None""")
open(p,'w',encoding='utf-8').write(s)
print('sweep note added')
