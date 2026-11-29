p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("PALACE_TOP = SHELVES[-1] + 258", "PALACE_TOP = min(2028, SHELVES[-1] + 168)")
s=s.replace("    peak = 0.9 * math.exp(-((x - (CX - 260)) ** 2) / (2 * 560 ** 2))",
            "    peak = 0.4 * math.exp(-((x - (CX - 260)) ** 2) / (2 * 560 ** 2))")
open(p,'w',encoding='utf-8').write(s)
print('palace capped at 2028, peak reduced')
