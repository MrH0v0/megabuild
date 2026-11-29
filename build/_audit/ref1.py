from PIL import Image
import numpy as np

p = r'C:\Users\H\Desktop\宏伟巨筑\wish\巨型拱门石砌幻城.png'
im = np.asarray(Image.open(p).convert('RGB')).astype(int)
h, w, _ = im.shape
print('size', w, h)
# building = not near-white background AND not the pale mountain? use luminance < 250 test
lum = im.mean(axis=2)
mask = lum < 249
ys, xs = np.where(mask)
print('content bbox', xs.min(), ys.min(), xs.max(), ys.max(), 'W', xs.max()-xs.min()+1, 'H', ys.max()-ys.min()+1,
      'H/W', round((ys.max()-ys.min()+1)/(xs.max()-xs.min()+1), 3))

# arch aperture: pure-white runs on given rows
for y in range(120, 720, 40):
    row = im[y]
    white = (row >= 252).all(axis=1)
    best = 0; s = None; cur = 0
    for x in range(600, 1120):
        if white[x]:
            cur += 1
            if cur > best:
                best = cur; s = x - cur + 1
        else:
            cur = 0
    print(f'y={y}: longest pure-white run inside 600-1120 = {best} at x={s}')
