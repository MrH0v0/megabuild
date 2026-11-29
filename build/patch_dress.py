p='v5_dress.py'
s=open(p,encoding='utf-8').read()
s=s.replace("F = BANDS[3][1]          # 1860, the terrace in front of the portal",
            "F = BANDS[2][1]          # 1830, the wide terrace below the portal")
s=s.replace("z0, z1 = CZ + 130, CZ + 185          # -1670 .. -1615, the apron south of the portal",
            "z0, z1 = CZ + 138, CZ + 186          # -1662 .. -1614, the apron below the portal")
open(p,'w',encoding='utf-8').write(s)
print('forecourt moved to band 2')
