import numpy as np
from PIL import Image

W = r"C:\Users\H\Desktop\宏伟巨筑"
def mask(p):
    a = np.asarray(Image.open(p).convert("RGB")).astype(int)
    c = a[2:12, 2:12].reshape(-1, 3).mean(0)
    return np.abs(a - c).max(2) > 18

m = mask(W + r"\build\renders_v5\70-第七轮-中轴剖面.png")
h, w = m.shape
mm = m[:, ::-1]
inter = (m & mm).sum(); union = (m | mm).sum()
print("section mirror IoU (full):", round(inter / union, 3))
# central band only (drop frame-edge posts)
sub = m[:, 150:1140]
print("section mirror IoU (x150-1140):", round((sub & sub[:, ::-1]).sum() / (sub | sub[:, ::-1]).sum(), 3))

# solid area ratios
for tag, p in [("section", r"\build\renders_v5\70-第七轮-中轴剖面.png"),
               ("east", r"\build\renders_v5\71-第七轮-东半全景.png"),
               ("blk", r"\build\renders_v5\60-第六轮-街区压边.png")]:
    mm2 = mask(W + p)
    ys, xs = np.nonzero(mm2)
    bb = (xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1)
    print(tag, "solidity:", round(mm2.sum() / bb, 3), "bbox", xs.max()-xs.min()+1, ys.max()-ys.min()+1)

# east: how much of the object is a single large flat-color region (the lid)
a = np.asarray(Image.open(W + r"\build\renders_v5\71-第七轮-东半全景.png").convert("RGB")).astype(int)
# sample the lid color, then count within tol across whole image
lid = a[60:120, 450:650].reshape(-1, 3)
col = lid.mean(0)
d = np.abs(a - col).max(2)
flat = d < 6
print("lid-like flat px:", int(flat.sum()), "object px:", int(mask(W + r"\build\renders_v5\71-第七轮-东半全景.png").sum()))
print("lid colour:", col.round(0))
