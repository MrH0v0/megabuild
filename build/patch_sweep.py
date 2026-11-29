p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""def main():
    b = Builder()
    streets(b)""", """def sweep():
    \"\"\"Clear the full fabric volume of every terrace so no earlier debris survives.\"\"\"
    b = Builder()
    for k in range(4):
        R_out, F = BANDS[k]
        R_in = BANDS[k + 1][0]
        b.ring(CX, CZ, R_out - 1, R_in + 10, F + 1, F + 70, 'air')
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 fabric sweep')
    print('v5 fabric sweep done')


def main():
    sweep()
    b = Builder()
    streets(b)""")
open(p,'w',encoding='utf-8').write(s)
print('sweep added')
