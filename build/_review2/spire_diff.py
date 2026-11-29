from PIL import Image
import os, numpy as np
D = r"C:\Users\H\Desktop\宏伟巨筑\build\renders_v5"
O = r"C:\Users\H\Desktop\宏伟巨筑\build\_review2"
box = (250, 150, 400, 320)
a = Image.open(os.path.join(D, "30-第三轮-全景.png")).convert("RGB").crop(box)
b = Image.open(os.path.join(D, "40-第四轮-全景.png")).convert("RGB").crop(box)
w, h = a.size
canvas = Image.new("RGB", (w*2*3 + 12, h*3), (255, 255, 255))
canvas.paste(a.resize((w*3, h*3), Image.NEAREST), (0, 0))
canvas.paste(b.resize((w*3, h*3), Image.NEAREST), (w*3+12, 0))
canvas.save(os.path.join(O, "spire_side_r3_r4.png"))
print(canvas.size)
# numeric: height of mass per column in that band
def top_profile(im):
    arr = np.array(im)
    r,g,bl = arr[:,:,0].astype(int), arr[:,:,1].astype(int), arr[:,:,2].astype(int)
    sky = (bl>168)&(bl-r>18)&(g>150)&(r<210)
    m = ~sky
    prof = []
    for x in range(m.shape[1]):
        c = np.where(m[:,x])[0]
        prof.append(c.min() if len(c) else 999)
    return np.array(prof)
p3 = top_profile(a); p4 = top_profile(b)
for i in range(0, w, 10):
    print(f"x={box[0]+i}: r3_top={p3[i]} r4_top={p4[i]} diff={p4[i]-p3[i]}")
