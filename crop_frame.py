from PIL import Image
src = Image.open('wish/巨型山城侧面剖视概念图.png').convert('RGB')
print('sheet', src.size)
# the "参考画面（原视频截帧）" thumbnail sits at the upper left of the sheet
crop = src.crop((18, 100, 270, 320)).resize((252*4, 220*4), Image.LANCZOS)
crop.save('build/wish-video-frame.png')
print('saved build/wish-video-frame.png', crop.size)
