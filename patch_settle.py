p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("            time.sleep(2)", "            time.sleep(25)")
open(p,'w',encoding='utf-8').write(s)
print('tile settle raised to 25 s')
