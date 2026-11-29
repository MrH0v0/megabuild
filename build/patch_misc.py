p='v5_citadel.py'
s=open(p,encoding='utf-8').read()
s=s.replace("b.f(CX - 72, 1909, CZ - 132, CX + 72, Y, CZ - 44, QS)", "b.f(CX - 72, 1861, CZ - 132, CX + 72, Y, CZ - 44, QS)")
open(p,'w',encoding='utf-8').write(s)

p='v5_spires.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""    plan = [(50.0, 185, BANDS[2][1], 100, 72), (130.0, 185, BANDS[2][1], 100, 72),
            (240.0, 150, BANDS[2][1], 100, 72), (300.0, 150, BANDS[2][1], 100, 72)]""",
"""    plan = [(45.0, 150, BANDS[2][1], 124, 72), (135.0, 150, BANDS[2][1], 124, 72),
            (240.0, 130, BANDS[3][1], 92, 70), (300.0, 130, BANDS[3][1], 92, 70)]""")
open(p,'w',encoding='utf-8').write(s)
print('patched citizen/spires')
