"""Regenerate README images from the bundled map.  python docs/make_images.py [world_dir]"""
import os, sys, zipfile, tempfile
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'mcp_minecraft'))
import isorender as R  # noqa: E402


def world_dir():
    if len(sys.argv) > 1:
        return sys.argv[1]
    tmp = os.path.join(tempfile.gettempdir(), 'sky-gardens-render')
    if not os.path.exists(os.path.join(tmp, 'sky-gardens', 'level.dat')):
        zipfile.ZipFile(os.path.join(HERE, '..', 'maps', 'sky-gardens.zip')).extractall(tmp)
    return os.path.join(tmp, 'sky-gardens')


def font(size):
    for f in ('C:/Windows/Fonts/segoeuib.ttf', 'C:/Windows/Fonts/arialbd.ttf',
              '/System/Library/Fonts/Supplemental/Arial Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'):
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def shot(wd, box, a, out, width, rotation=0):
    ids, pal = R.load_box(wd, *box)
    raw = R.render(ids, pal, a=a, rotation=rotation, sky=False)
    if raw.width > width:
        raw = raw.resize((width, int(raw.height * width / raw.width)), Image.LANCZOS)
    img = R.sky_gradient(raw.size)
    img.alpha_composite(raw)
    img = img.convert('RGB')
    img.save(out, optimize=True)
    print('saved', out, img.size)
    return raw


def fit(img, w, h):
    """Scale to fit inside w x h and centre on a sky background."""
    s = min(w / img.width, h / img.height) * 0.94
    im = img.resize((int(img.width * s), int(img.height * s)), Image.LANCZOS)
    bg = R.sky_gradient((w, h))
    bg.alpha_composite(im, ((w - im.width) // 2, (h - im.height) // 2 + h // 40))
    return bg.convert('RGB')


def label(img, text):
    d = ImageDraw.Draw(img)
    f = font(max(18, img.width // 22))
    pad = img.width // 40
    bb = d.textbbox((0, 0), text, font=f)
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    d.rounded_rectangle((pad, pad, pad + w + pad, pad + h + pad), radius=pad // 2, fill=(20, 24, 36))
    d.text((pad + pad // 2 - bb[0], pad + pad // 2 - bb[1]), text, font=f, fill=(255, 255, 255))
    return img


if __name__ == '__main__':
    wd = world_dir()
    out = HERE
    shot(wd, (-150, 35, -150, 150, 165, 150), 6, os.path.join(out, 'hero.png'), 1800)
    shot(wd, (-46, 40, -46, 46, 150, 46), 12, os.path.join(out, 'lobby.png'), 1400)
    islands = [
        ('Cherry Grove', (62, 60, -38, 134, 135, 38)),
        ('Frost Peak', (-38, 60, -134, 38, 140, -62)),
        ('Oasis', (-38, 60, 62, 38, 130, 134)),
        ('Volcano', (-142, 60, -38, -62, 140, 38)),
    ]
    tiles = []
    for name, box in islands:
        fn = os.path.join(tempfile.gettempdir(), f'island_{name.split()[0].lower()}.png')
        img = shot(wd, box, 10, fn, 900)
        tiles.append(label(fit(img, 900, 760), name))
    # 2x2 grid of equal tiles
    tw, th, gap = 900, 760, 12
    grid = Image.new('RGB', (tw * 2 + gap, th * 2 + gap), (255, 255, 255))
    for i, t in enumerate(tiles):
        grid.paste(t, ((i % 2) * (tw + gap), (i // 2) * (th + gap)))
    grid.save(os.path.join(out, 'islands.png'), optimize=True)
    print('saved islands.png', grid.size)
