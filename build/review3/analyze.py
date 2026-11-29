import numpy as np
from PIL import Image

W = r"C:\Users\H\Desktop\宏伟巨筑"
def load(p):
    return np.asarray(Image.open(p).convert("RGB")).astype(int)

def sky_mask(a, tol=26):
    # background sky/aim: corner color
    c = a[2:12, 2:12].reshape(-1,3).mean(0)
    d = np.abs(a - c).max(2)
    return d < tol, c

def analyze(path, tag, corner=(2,2)):
    a = load(path)
    h,w,_ = a.shape
    c = a[corner[0]:corner[0]+10, corner[1]:corner[1]+10].reshape(-1,3).mean(0)
    d = np.abs(a-c).max(2)
    obj = d > 18
    ys,xs = np.nonzero(obj)
    print(f"--- {tag} {w}x{h} bg={c.round(0)}")
    print(f"bbox x[{xs.min()},{xs.max()}] y[{ys.min()},{ys.max()}] W={xs.max()-xs.min()+1} H={ys.max()-ys.min()+1} H/W={(ys.max()-ys.min()+1)/(xs.max()-xs.min()+1):.3f}")
    return a, obj, (xs.min(),xs.max(),ys.min(),ys.max())

p_sec = W + r"\build\renders_v5\70-第七轮-中轴剖面.png"
p_east = W + r"\build\renders_v5\71-第七轮-东半全景.png"
p_ref1 = W + r"\wish\巨型拱门石砌幻城.png"
p_ref2 = W + r"\wish\巨型山城侧面剖视概念图.png"
p_ref3 = W + r"\wish\白石天城：宏伟都城建筑图鉴.png"

a,o,bb = analyze(p_sec, "SECTION")
# row widths of object
ys,xs = np.nonzero(o)
y0,y1 = bb[2],bb[3]
for y in range(y0, y1+1, max(1,(y1-y0)//24)):
    row = np.nonzero(o[y])[0]
    if len(row):
        # contiguous runs
        runs=[]
        s=row[0]; p=row[0]
        for x in row[1:]:
            if x>p+1:
                runs.append((s,p)); s=x
            p=x
        runs.append((s,p))
        runs=[r for r in runs if r[1]-r[0]>=2]
        print(f"y={y:4d} width={len(row):4d} runs={len(runs)} {runs[:8]}")

analyze(p_east, "EAST-PANORAMA")
analyze(p_ref1, "REF1-FRONT", corner=(5,5))
analyze(p_ref2, "REF2-SECTION", corner=(5,5))
analyze(p_ref3, "REF3-SHEET", corner=(5,5))
