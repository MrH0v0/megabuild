p='v5_arch2.py'
s=open(p,encoding='utf-8').read()
s=s.replace("y_top_north = 2018", "y_top_north = 2010")
s=s.replace("b.f(x, Y_BASE + 6, face_z, x, 2014, face_z, QP)", "b.f(x, Y_BASE + 6, face_z, x, 2002, face_z, QP)")
s=s.replace("b.f(X0, 2015, face_z, X1, 2016, face_z, QC)", "b.f(X0, 2003, face_z, X1, 2004, face_z, QC)")
s=s.replace("b.f(x, Y_BASE + 6, z, x, Y_DECK + 26, z, QP)", "b.f(x, Y_BASE + 6, z, x, Y_DECK + 56, z, QP)")
s=s.replace("    r = 30\n    spring = Y_BASE + 6", "    r = 22\n    spring = Y_BASE + 4")
open(p,'w',encoding='utf-8').write(s)
print('arch2 patched')
