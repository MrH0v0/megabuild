p='v5_mass.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""PHASES = {'reset': reset, 'shell': shell, 'platforms': platforms}""",
'''def scour():
    """Clear every terrace ring right up to the ceiling, sparing the portal footprint."""
    b = Builder()
    for z, k, x1, x2 in rows():
        if k >= 4:
            continue
        floor = BANDS[k][1]
        if x1 < 112 and x2 > -112 and -1852 < z < -1668:
            continue                                  # keep the portal and its towers
        b.f(x1, floor + 1, z, x2, TOP, z, 'air')
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 scour')
    print('v5 scour done')


PHASES = {'reset': reset, 'shell': shell, 'platforms': platforms, 'scour': scour}''')
open(p,'w',encoding='utf-8').write(s)
print('scour added')
