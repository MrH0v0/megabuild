from PIL import Image
import os
O = r"C:\Users\H\Desktop\宏伟巨筑\build\_review2"
p = r"C:\Users\H\Desktop\宏伟巨筑\mcserver\lab\server\renders\render-20261128-020011-9xxkrg3l.png"
im = Image.open(p).convert("RGB")
im.crop((0, 0, 960, 380)).resize((1440, 570), Image.NEAREST).save(os.path.join(O, "court_up.png"))
p2 = r"C:\Users\H\Desktop\宏伟巨筑\mcserver\lab\server\renders\render-20261128-015947-ht2vy5hj.png"
Image.open(p2).convert("RGB").crop((0, 0, 960, 320)).resize((1440, 480), Image.NEAREST).save(os.path.join(O, "portal_up.png"))
print("ok")
