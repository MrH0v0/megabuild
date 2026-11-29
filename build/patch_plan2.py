p='v5_mass.py'
s=open(p,encoding='utf-8').read()
s=s.replace('''def plan_half(z):
    """Half-width of the footprint: circular in front, tapering wedge to the north."""
    dz = z - CZ
    circ = math.sqrt(max(0.0, BANDS[0][0] ** 2 - dz * dz))
    if dz >= 0:
        return circ''','''def plan_half(z):
    """Half-width: flat facade at z=-1680, circle behind it, wedge tapering north."""
    if z > CZ + 120:
        return 0.0
    dz = z - CZ
    circ = math.sqrt(max(0.0, BANDS[0][0] ** 2 - dz * dz))
    if dz >= 0:
        return circ''')
open(p,'w',encoding='utf-8').write(s)

p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("from v5_mass import CX, CZ, BANDS, Y_FOOT, band_of",
            "from v5_mass import CX, CZ, BANDS, Y_FOOT, band_of, plan_half")
s=s.replace("""            if abs(cx - CX) < ARCH_BOX[0] + PITCH and ARCH_BOX[1] - PITCH < cz < ARCH_BOX[2] + PITCH:
                continue""","""            if abs(cx - CX) < ARCH_BOX[0] + PITCH and ARCH_BOX[1] - PITCH < cz < ARCH_BOX[2] + PITCH:
                continue
            if abs(cx - CX) > plan_half(cz) - PITCH:
                continue""")
open(p,'w',encoding='utf-8').write(s)
print('plan patched')
