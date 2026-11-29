from PIL import Image
import os
D = r"C:\Users\H\Desktop\宏伟巨筑\build\renders_v5"
O = r"C:\Users\H\Desktop\宏伟巨筑\build\_review2"
def crop(name, box, scale, out):
    im = Image.open(os.path.join(D, name)).convert("RGB")
    c = im.crop(box)
    c = c.resize((int(c.width*scale), int(c.height*scale)), Image.NEAREST)
    c.save(os.path.join(O, out))
    print(out, c.size)

# crown / arch block, round 3 vs round 4
crop("30-第三轮-全景.png", (330, 0, 660, 300), 3.0, "crown_r3.png")
crop("40-第四轮-全景.png", (330, 0, 660, 300), 3.0, "crown_r4.png")
# terrace fabric close-up
crop("40-第四轮-全景.png", (150, 360, 470, 560), 3.0, "fabric_r4.png")
crop("30-第三轮-全景.png", (150, 360, 470, 560), 3.0, "fabric_r3.png")
# front elevation arch zone
crop("32-第三轮-正立面.png", (150, 0, 800, 300), 1.6, "front_arch.png")
# front elevation lower terraces
crop("32-第三轮-正立面.png", (60, 240, 900, 540), 1.2, "front_lower.png")
# arch-front near view 41 full, upscaled
crop("41-第四轮-拱前近景.png", (0, 0, 960, 540), 1.4, "archfront4_up.png")
# plaza empty
crop("33-第三轮-台地空场.png", (200, 60, 800, 480), 1.6, "plaza_up.png")
