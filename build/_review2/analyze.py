import numpy as np
from PIL import Image, ImageChops
import os, json

D = r"C:\Users\H\Desktop\宏伟巨筑\build\renders_v5"
O = r"C:\Users\H\Desktop\宏伟巨筑\build\_review2"
os.makedirs(O, exist_ok=True)

def load(n):
    return Image.open(os.path.join(D, n)).convert("RGB")

names = {
 "r2": "20-第二轮-全景.png",
 "r3": "30-第三轮-全景.png",
 "r4": "40-第四轮-全景.png",
 "front3": "32-第三轮-正立面.png",
 "archfront4": "41-第四轮-拱前近景.png",
 "plaza3": "33-第三轮-台地空场.png",
}

# sample sky colors
for k in ["r3", "r4", "front3", "archfront4"]:
    im = np.array(load(names[k]))
    print(k, im.shape, "corner", im[5,5], "top-mid", im[5, im.shape[1]//2])

def sky_mask(a):
    r = a[:,:,0].astype(int); g = a[:,:,1].astype(int); b = a[:,:,2].astype(int)
    return (b > 168) & (b - r > 18) & (g > 150) & (r < 210)

def silhouette_stats(a, label):
    m = ~sky_mask(a)
    rows = np.where(m.any(axis=1))[0]
    cols = np.where(m.any(axis=0))[0]
    y0,y1 = rows.min(), rows.max(); x0,x1 = cols.min(), cols.max()
    h = y1-y0+1; w = x1-x0+1
    fill = m.sum()/ (h*w)
    # top profile: first solid row per column
    prof = []
    for x in range(x0, x1+1):
        c = np.where(m[:,x])[0]
        prof.append(c.min()-y0 if len(c) else h)
    prof = np.array(prof, float)
    # roughly ignore transparent gaps
    print(f"[{label}] bbox x{x0}-{x1} y{y0}-{y1} w={w} h={h} h/w={h/w:.3f} fill={fill:.3f}")
    print(f"        top profile: min={prof.min():.0f} max={prof.max():.0f} std={prof.std():.1f} p10={np.percentile(prof,10):.0f} p50={np.percentile(prof,50):.0f} p90={np.percentile(prof,90):.0f}")
    # coarse profile every 5% width
    qs = [int(prof[int(len(prof)*q)]) for q in [0.0,0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8,0.9,0.999]]
    print("        profile@10%:", qs)
    return m, (x0,y0,x1,y1), prof

for k in ["r2","r3","r4","front3"]:
    a = np.array(load(names[k]))
    silhouette_stats(a, k)

# diff between panoramas, resized to r3 size
def diff_pair(a_name, b_name, out):
    A = load(names[a_name]); B = load(names[b_name])
    B = B.resize(A.size, Image.LANCZOS)
    a = np.array(A).astype(int); b = np.array(B).astype(int)
    d = np.abs(a-b).sum(axis=2)
    mask = d > 24
    print(f"diff {a_name} vs {b_name}: changed px = {mask.mean()*100:.2f}%  meanabs={d.mean():.1f}")
    img = np.zeros_like(a)
    img[...,0] = np.clip(d*2,0,255)
    Image.fromarray(img.astype(np.uint8)).save(os.path.join(O, out))
    # where the change is: bbox of change
    ys,xs = np.where(mask)
    if len(ys):
        print(f"   change bbox x{xs.min()}-{xs.max()} y{ys.min()}-{ys.max()}")
    return mask

diff_pair("r3","r4","diff_3_4.png")
diff_pair("r2","r3","diff_2_3.png")
diff_pair("r2","r4","diff_2_4.png")
