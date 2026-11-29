from PIL import Image
import os
D = r"C:\Users\H\Desktop\宏伟巨筑\build\renders_v5"
O = r"C:\Users\H\Desktop\宏伟巨筑\build\_review2"
def crop(name, box, scale, out):
    im = Image.open(os.path.join(D, name)).convert("RGB")
    c = im.crop(box)
    c = c.resize((int(c.width*scale), int(c.height*scale)), Image.NEAREST)
    c.save(os.path.join(O, out)); print(out, c.size)
crop("33-第三轮-台地空场.png", (470, 0, 560, 100), 6.0, "spire33.png")
crop("40-第四轮-全景.png", (600, 130, 760, 320), 4.0, "east_towers.png")
crop("32-第三轮-正立面.png", (0, 150, 320, 460), 3.0, "front_left.png")
