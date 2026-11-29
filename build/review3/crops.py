import numpy as np
from PIL import Image
from collections import deque

W = r"C:\Users\H\Desktop\宏伟巨筑"
out = W + r"\build\review3"

def load(p): return Image.open(p).convert("RGB")

def crop(src, box, scale, name):
    im = load(src).crop(box)
    im = im.resize((int(im.width*scale), int(im.height*scale)), Image.NEAREST)
    p = out + "\\" + name
    im.save(p)
    print(p, im.size)

sec = W + r"\build\renders_v5\70-第七轮-中轴剖面.png"
east = W + r"\build\renders_v5\71-第七轮-东半全景.png"
blk = W + r"\build\renders_v5\60-第六轮-街区压边.png"
pal = W + r"\build\renders_v5\61-第六轮-宫殿院落.png"
scr = W + r"\build\renders_v5\51-第五轮-拱屏与宫殿.png"
foot = W + r"\build\renders_v5\50-第五轮-山脚与街区.png"

crop(sec, (330, 240, 950, 420), 2.0, "c_sec_arch.png")
crop(sec, (0, 240, 1282, 744), 1.0, "c_sec_body.png")
crop(east, (200, 0, 900, 380), 1.6, "c_east_top.png")
crop(east, (600, 300, 1200, 760), 1.5, "c_east_mid.png")
crop(foot, (700, 600, 1300, 1100), 1.6, "c_foot_wall.png")
crop(foot, (900, 380, 1250, 620), 2.4, "c_foot_ribbon.png")
crop(scr, (280, 150, 700, 520), 2.0, "c_screen_arch.png")
crop(pal, (0, 0, 620, 420), 1.6, "c_pal_roof.png")
crop(pal, (380, 240, 800, 560), 1.8, "c_pal_dome.png")
crop(blk, (330, 10, 640, 280), 2.2, "c_blk_box.png")

# connected components on section mask
a = np.asarray(load(sec)).astype(int)
c = a[2:12, 2:12].reshape(-1, 3).mean(0)
obj = (np.abs(a - c).max(2) > 18)
h, w = obj.shape
lab = np.zeros((h, w), int)
cur = 1
sizes = {}
for y in range(h):
    for x in range(w):
        if obj[y, x] and lab[y, x] == 0:
            q = deque([(y, x)]); lab[y, x] = cur; n = 0
            while q:
                cy, cx = q.popleft(); n += 1
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = cy+dy, cx+dx
                        if 0 <= ny < h and 0 <= nx < w and obj[ny, nx] and lab[ny, nx] == 0:
                            lab[ny, nx] = cur; q.append((ny, nx))
            sizes[cur] = n; cur += 1
big = sorted(sizes.items(), key=lambda kv: -kv[1])[:8]
print("components:", [(k, v) for k, v in big])
main = big[0][0]
for k, v in big[:6]:
    ys, xs = np.nonzero(lab == k)
    print(f"  comp{k} size={v} bbox x[{xs.min()},{xs.max()}] y[{ys.min()},{ys.max()}]")

# section: horizontal void width at several y inside central band
for y in [360, 400, 450, 500, 550, 600, 650, 700]:
    row = obj[y]
    seg = np.nonzero(row[150:1140])[0]
    if len(seg):
        print(f"y={y}: occupied within 150..1140 = {len(seg)}")
    else:
        print(f"y={y}: fully void 150..1140")
