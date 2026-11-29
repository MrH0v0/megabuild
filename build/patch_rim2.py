p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""            if band_of(int(cx), int(cz)) != k:
                continue""","""            bk = band_of(int(cx), int(cz))
            if bk != k and not (bk == k - 1 and r <= R_out + 6):
                continue""")
open(p,'w',encoding='utf-8').write(s)
print('rim row accepted from the band below')
