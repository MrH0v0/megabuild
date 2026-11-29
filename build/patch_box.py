p='v5_fabric.py'
s=open(p,encoding='utf-8').read()
s=s.replace("ARCH_BOX = (108, -1850, -1670)", "ARCH_BOX = (103, -1846, -1674)")
open(p,'w',encoding='utf-8').write(s)
print('exclusion tightened to the actual portal footprint')
