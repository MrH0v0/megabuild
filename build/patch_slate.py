p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("from cc import Builder, Q, QS, QC, QP, QW, SB, SC, CA, ST, BC, BG, LG, GO, MO, DK, CF, GR, LTH, QSL, QST",
            "from cc import Builder, Q, QS, QC, QP, QW, SB, SC, CA, ST, BC, BG, LG, GO, MO, DK, CF, GR, LTH, QSL, QST, DT")
s=s.replace("""        if z1 - i - (z0 + i) > 1:
            b.f(x0, yy, z0 + i + 1, x1, yy, z1 - i - 1, QS)""","""        if z1 - i - (z0 + i) > 1:
            b.f(x0, yy, z0 + i + 1, x1, yy, z1 - i - 1, DT)""")
open(p,'w',encoding='utf-8').write(s)
print('pitched roofs switched to slate')
