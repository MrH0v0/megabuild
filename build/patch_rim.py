p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("            if r < R_in + 12 or r > R_out - 1:", "            if r < R_in + 12 or r > R_out + 6:")
open(p,'w',encoding='utf-8').write(s)
print('rim cells allowed: buildings now stand on the platform edge')
