p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("SHELF_STEPS = (60, 110, 150, 130, 100, 70)", "SHELF_STEPS = (110, 140, 160, 150, 120, 90)")
s=s.replace("_y = 1150", "_y = 1090")
s=s.replace("    courses = [(830, 910, 0), (910, 1000, 70), (1000, 1080, 140), (1080, SHELVES[0], 210)]",
            "    courses = [(830, 900, 0), (900, 970, 70), (970, 1030, 140), (1030, SHELVES[0], 210)]")
s=s.replace("""    px, pz = CX - 300, CZ - 120
    d = math.hypot(x - px, (z - pz) * 0.78)
    t = max(0.0, 1.0 - d / 1180.0)
    wobble = 0.55 * math.sin(x / 240.0) * math.cos(z / 260.0)
    return int(max(0, min(5, round(t * 5.6 + wobble))))""",
"""    t = (CZ + D // 2 - z) / D                 # 0 front .. 1 back
    t = max(0.0, min(1.0, t)) ** 0.55         # compress: the front half climbs most of the height
    peak = 0.9 * math.exp(-((x - (CX - 260)) ** 2) / (2 * 560 ** 2))
    wobble = 0.35 * math.sin(x / 240.0) * math.cos(z / 260.0)
    return int(max(0, min(5, round(t * 5.4 + peak + wobble))))""")
open(p,'w',encoding='utf-8').write(s)
print('steeper profile: front-loaded shelves, taller risers')
