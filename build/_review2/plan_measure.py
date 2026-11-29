import numpy as np
from PIL import Image
p = r"C:\Users\H\Desktop\宏伟巨筑\mcserver\lab\server\renders\render-20261128-020339-tewhgo_5.png"
a = np.array(Image.open(p).convert("RGB")).astype(int)
h, w, _ = a.shape
print("size", w, h)
bg = a[3, 3]
print("bg", bg)
m = (np.abs(a-bg).sum(axis=2) > 20)
rows = []
for y in range(h):
    xs = np.where(m[y])[0]
    if len(xs) > 3:
        rows.append((y, xs.min(), xs.max(), len(xs)))
print("first/last built row:", rows[0], rows[-1])
for q in [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]:
    y = min(h-1, int(q*(h-1)))
    xs = np.where(m[y])[0]
    if len(xs) > 3:
        print(f"row y={y:4d} (q={q:.1f}) span {xs.min():4d}..{xs.max():4d} width={xs.max()-xs.min():4d} nsolid={len(xs)}")
    else:
        print(f"row y={y:4d} (q={q:.1f}) empty")
# white buildings vs grey mass
r,g,b = a[:,:,0], a[:,:,1], a[:,:,2]
white = (r>225)&(g>222)&(b>215)
green = (g>110)&(g-r>18)
print("white px frac", white.mean())
for q in [0.06,0.15,0.3,0.5,0.7,0.85,0.94]:
    y = int(q*(h-1))
    print(f"band y={y}: white={white[y].sum():4d} green={green[y].sum():4d} solid={m[y].sum():4d}")
