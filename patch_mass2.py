p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
# districts become contiguous (no 8-block gaps) so the facade reads as one mass
s=s.replace("            w = CELL // 2 - 4", "            w = CELL // 2")
# base top course reaches the first shelf floor, closing the gap
s=s.replace("    courses = [(830, 910, 0), (910, 1000, 70), (1000, 1080, 140), (1080, 1150, 210)]",
            "    courses = [(830, 910, 0), (910, 1000, 70), (1000, 1080, 140), (1080, SHELVES[0], 210)]")
s=s.replace("                if hi == 1150:", "                if hi == SHELVES[0]:")
s=s.replace("            below = SHELVES[k - 1] if k else 1150", "            below = SHELVES[k - 1] if k else SHELVES[0]")
open(p,'w',encoding='utf-8').write(s)
print('districts contiguous; base closes onto shelf 0')
