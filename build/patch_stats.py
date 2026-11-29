p='v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("        if g[7] == 'outline':", "        if g[7] in ('outline', 'hollow'):")
open(p,'w',encoding='utf-8').write(s)
print('stats count hollow boxes as shells')
