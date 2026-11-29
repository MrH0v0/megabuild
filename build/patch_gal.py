p='v5_mass.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""    for k in range(1, len(BANDS)):
        R, floor = BANDS[k]
        b.ring(CX, CZ, R - 2, R - 16, floor - 18, floor - 6, 'air')
        b.ring(CX, CZ, R - 16, R - 18, floor - 18, floor - 6, Q)""","""    for k in range(len(BANDS)):
        R, floor = BANDS[k]
        b.ring(CX, CZ, R + 3, R - 16, floor - 18, floor - 6, 'air')   # through the wall's inner face
        b.ring(CX, CZ, R - 16, R - 18, floor - 18, floor - 6, Q)""")
open(p,'w',encoding='utf-8').write(s)
print('galleries now cut through to the arcade and cover every tier')
