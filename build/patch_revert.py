p='v5_mass.py'
s=open(p,encoding='utf-8').read()
s=s.replace('''def plan_half(z):
    """Half-width: flat facade at z=-1680, circle behind it, wedge tapering north."""
    if z > CZ + 120:
        return 0.0
    dz = z - CZ''','''def plan_half(z):
    """Half-width: circular to the south, wedge tapering to a prow at the north."""
    dz = z - CZ''')
open(p,'w',encoding='utf-8').write(s)

p='v5_spires.py'
s=open(p,encoding='utf-8').read()
s=s.replace("from v5_mass import CX, CZ, BANDS",
            "from v5_mass import CX, CZ, BANDS, plan_half")
s=s.replace("""        if abs(x) < 106 and -1880 < z < -1650:
            continue""","""        if abs(x) < 106 and -1880 < z < -1650:
            continue
        if abs(x - CX) > plan_half(z) - 12:
            continue""")
s=s.replace("""            if abs(x) < 120 and -1870 < z < -1660:      # keep the portal clear
                continue""","""            if abs(x) < 120 and -1870 < z < -1660:      # keep the portal clear
                continue
            if abs(x - CX) > plan_half(z) - 12:
                continue""")
open(p,'w',encoding='utf-8').write(s)
print('reverted flat face; spires respect the plan')
