p='v5_mass.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""PHASES = {'reset': reset, 'shell': shell, 'platforms': platforms, 'scour': scour}""",
'''def plan_half(z):
    """Half-width of the footprint: circular in front, tapering wedge to the north."""
    dz = z - CZ
    circ = math.sqrt(max(0.0, BANDS[0][0] ** 2 - dz * dz))
    if dz >= 0:
        return circ
    wedge = BANDS[0][0] - abs(dz) * (240.0 / 220.0)
    return min(circ, max(0.0, wedge))


def plan():
    """Clip the massif to the asymmetric footprint so the plan stops being concentric."""
    b = Builder()
    for z in range(CZ - BANDS[0][0], CZ + BANDS[0][0] + 1):
        lim = int(plan_half(z))
        if lim >= BANDS[0][0] - 1:
            continue
        b.f(CX - BANDS[0][0], Y_FOOT - 40, z, CX - lim - 1, TOP, z, 'air')
        b.f(CX + lim + 1, Y_FOOT - 40, z, CX + BANDS[0][0], TOP, z, 'air')
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 plan clip')
    print('v5 plan clip done')


def galleries():
    """Hollow a walkway behind each arcade so the openings read as real structure."""
    b = Builder()
    for k in range(1, len(BANDS)):
        R, floor = BANDS[k]
        b.ring(CX, CZ, R - 2, R - 16, floor - 18, floor - 6, 'air')
        b.ring(CX, CZ, R - 16, R - 18, floor - 18, floor - 6, Q)
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 galleries')
    print('v5 galleries done')


PHASES = {'reset': reset, 'shell': shell, 'platforms': platforms, 'scour': scour,
          'plan': plan, 'galleries': galleries}''')
open(p,'w',encoding='utf-8').write(s)
print('mass phases added')
