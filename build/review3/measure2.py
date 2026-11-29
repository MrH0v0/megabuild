import numpy as np
from PIL import Image

W = r"C:\Users\H\Desktop\宏伟巨筑"
out = W + r"\build\review3"
def load(p): return Image.open(p).convert("RGB")
def crop(src, box, scale, name):
    im = load(src).crop(box)
    im = im.resize((int(im.width*scale), int(im.height*scale)), Image.NEAREST)
    p = out + "\\" + name
    im.save(p); print(p, im.size)

east = W + r"\build\renders_v5\71-第七轮-东半全景.png"
blk = W + r"\build\renders_v5\60-第六轮-街区压边.png"

# house cluster + terrace edge closeups
crop(east, (250, 350, 500, 520), 3.4, "c_house4x.png")
crop(east, (300, 520, 700, 660), 2.6, "c_terrace_edge.png")
crop(east, (600, 620, 900, 760), 3.0, "c_podium_edge.png")

# ---- section geometry: count terraces, tread/riser ----
a = np.asarray(load(W + r"\build\renders_v5\70-第七轮-中轴剖面.png")).astype(int)
c = a[2:12, 2:12].reshape(-1, 3).mean(0)
obj = np.abs(a - c).max(2) > 18
h, w = obj.shape
# left-half terrain only (x<600): find topmost occupied y per column, then detect plateaus
top = np.array([np.argmax(obj[:, x]) if obj[:, x].any() else -1 for x in range(w)])
xs = [x for x in range(0, 620) if top[x] > 0]
prof = [(x, top[x]) for x in xs]
# find plateau segments (constant y, length>=10)
segs = []
s = xs[0]; prev = top[xs[0]]
for x in xs[1:]:
    if top[x] != prev:
        if x - s >= 8: segs.append((s, x - 1, prev))
        s = x; prev = top[x]
if xs[-1] - s >= 8: segs.append((s, xs[-1], prev))
print("left-half plateaus (x0,x1,y):", segs)
for i, sg in enumerate(segs):
    print(f"  level{i}: tread={sg[1]-sg[0]+1}px riser_to_next={(segs[i][2]-segs[i+1][2]) if i+1<len(segs) else 0}px")

# ---- arch opening: max horizontal gap in the thin screen band ----
band = obj[286:360, :]
for y in range(286, 360, 4):
    row = obj[y]
    xs2 = np.nonzero(row[380:920])[0]
    if len(xs2):
        gaps = []
        p = xs2[0]
        for x in xs2[1:]:
            if x > p + 1: gaps.append((380 + p, 380 + x, x - p - 1))
            p = x
        gaps = [g for g in gaps if g[2] > 5]
        if gaps: print(f"y={y} gaps={gaps}")

# ---- object width vs image width (clipping check) ----
print("section object columns touching frame edges:",
      bool(obj[:, 0].any()), bool(obj[:, -1].any()), "rows:", int(np.argmax(obj.any(1))), h - 1)

# ---- blue spire count in east panorama ----
e = np.asarray(load(east)).astype(int)
r, g, b = e[:, :, 0], e[:, :, 1], e[:, :, 2]
blue = (b > 90) & (b - r > 30) & (b - g > 40) & (r < 90)
lab = np.zeros(blue.shape, int)
from collections import deque
cur = 0; comps = []
for y in range(blue.shape[0]):
    for x in range(blue.shape[1]):
        if blue[y, x] and lab[y, x] == 0:
            q = deque([(y, x)]); lab[y, x] = 1; n = 0
            ys = []; xs = []
            while q:
                cy, cx = q.popleft(); n += 1; ys.append(cy); xs.append(cx)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < blue.shape[0] and 0 <= nx < blue.shape[1] and blue[ny, nx] and lab[ny, nx] == 0:
                            lab[ny, nx] = 1; q.append((ny, nx))
            if n > 40:
                comps.append((n, max(xs) - min(xs) + 1, max(ys) - min(ys) + 1))
comps.sort(reverse=True)
print("blue solids:", len(comps), "top:", comps[:12])
print("median size:", np.median([c0[0] for c0 in comps]) if comps else None)
