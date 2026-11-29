p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""def gable(b, x0, z0, x1, z1, y, block=QS):""", """def pitched(b, x0, z0, x1, z1, y):
    \"\"\"Real pitched roof: stair-edged courses stepping in to a ridge.\"\"\"
    d = z1 - z0
    layers = max(1, min(6, d // 2))
    for i in range(layers):
        yy = y + i
        b.f(x0, yy, z0 + i, x1, yy, z0 + i, QST + '[facing=south,half=bottom]')
        b.f(x0, yy, z1 - i, x1, yy, z1 - i, QST + '[facing=north,half=bottom]')
        if z1 - i - (z0 + i) > 1:
            b.f(x0, yy, z0 + i + 1, x1, yy, z1 - i - 1, QS)
    b.f(x0, y + layers, (z0 + z1) // 2, x1, y + layers, (z0 + z1) // 2, QC)


def gable(b, x0, z0, x1, z1, y, block=QS):""")
s=s.replace("""    if fam < 0.52:
        gable(b, x0, z0, x1, z1, top + 1)""", """    if fam < 0.52:
        pitched(b, x0, z0, x1, z1, top + 1)""")
s=s.replace("from cc import Builder, Q, QS, QC, QP, QW, SB, SC, CA, ST, BC, BG, LG, GO, MO, DK, CF, GR, LTH, QSL",
            "from cc import Builder, Q, QS, QC, QP, QW, SB, SC, CA, ST, BC, BG, LG, GO, MO, DK, CF, GR, LTH, QSL, QST")
open(p,'w',encoding='utf-8').write(s)

p='v5_spires.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""def tower(b, x, z, y0, body_h, spire_h, rad=4, block=Q, cap=QW):
    b.f(x - rad, y0, z - rad, x + rad, y0 + body_h, z + rad, block)""", """def tower(b, x, z, y0, body_h, spire_h, rad=4, block=Q, cap=QW):
    # three-part shaft: square base, round drum, tapered spire
    base_h = int(body_h * 0.55)
    drum_h = int(body_h * 0.30)
    b.f(x - rad, y0, z - rad, x + rad, y0 + base_h, z + rad, block)
    b.cyl(x, z, rad - 0.8, y0 + base_h + 1, y0 + base_h + drum_h, block)
    b.f(x - rad + 1, y0 + base_h + drum_h + 1, z - rad + 1, x + rad - 1,
        y0 + body_h, z + rad - 1, block)""")
open(p,'w',encoding='utf-8').write(s)
print('fabric roof + spire profile patched')
