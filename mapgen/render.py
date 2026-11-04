"""Preview renders of the generated voxel array."""
import sys, os
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
a = np.load(os.path.join(HERE, 'preview_blocks.npy'))
pal = open(os.path.join(HERE, 'preview_palette.txt')).read().split('\n')

COL = [
    ('cherry_leaves', (240, 170, 210)), ('flowering_azalea', (150, 160, 70)), ('azalea_leaves', (95, 140, 50)),
    ('spruce_leaves', (50, 90, 60)), ('birch_leaves', (120, 160, 80)), ('jungle_leaves', (60, 150, 40)),
    ('oak_leaves', (70, 135, 45)), ('pink_petals', (240, 160, 200)), ('grass_block', (100, 170, 70)),
    ('moss', (90, 140, 50)), ('short_grass', (110, 175, 75)), ('tall_grass', (110, 175, 75)),
    ('water', (60, 110, 230)), ('lava', (255, 120, 20)), ('magma', (200, 80, 20)),
    ('snow', (245, 250, 255)), ('blue_ice', (120, 170, 255)), ('packed_ice', (160, 190, 245)), ('ice', (170, 200, 250)),
    ('red_sand', (190, 100, 40)), ('sandstone', (220, 205, 150)), ('sand', (230, 215, 160)),
    ('orange_terracotta', (160, 85, 40)), ('yellow_terracotta', (185, 135, 40)), ('white_terracotta', (210, 180, 160)),
    ('red_terracotta', (145, 60, 45)), ('brown_terracotta', (80, 55, 35)), ('light_gray_terracotta', (135, 105, 95)),
    ('terracotta', (150, 95, 65)), ('blackstone', (45, 40, 45)), ('basalt', (75, 75, 80)), ('deepslate', (70, 70, 75)),
    ('obsidian', (25, 15, 40)), ('tuff', (110, 110, 100)), ('calcite', (225, 225, 220)), ('andesite', (135, 135, 135)),
    ('stone_brick', (125, 125, 125)), ('cobble', (115, 115, 115)), ('stone', (125, 125, 125)), ('gravel', (130, 120, 115)),
    ('dirt_path', (150, 120, 70)), ('coarse_dirt', (120, 85, 60)), ('rooted', (130, 95, 70)), ('dirt', (125, 90, 60)),
    ('clay', (160, 165, 180)), ('mud', (60, 55, 60)), ('dark_oak', (65, 45, 25)), ('cherry_wood', (55, 30, 40)),
    ('cherry', (225, 170, 165)), ('spruce', (110, 80, 50)), ('birch', (215, 205, 160)), ('jungle', (150, 110, 70)),
    ('oak', (160, 130, 80)), ('wool', (240, 240, 245)), ('amethyst', (160, 110, 210)), ('lantern', (255, 200, 90)),
    ('chain', (60, 60, 70)), ('vine', (60, 110, 40)), ('roots', (140, 100, 70)), ('cave_vines', (90, 130, 40)),
    ('lily', (40, 120, 30)), ('cane', (130, 180, 80)), ('cactus', (60, 130, 40)), ('flower', (230, 100, 100)),
    ('tulip', (240, 150, 190)), ('poppy', (220, 40, 40)), ('dandelion', (250, 220, 40)), ('cornflower', (80, 110, 230)),
    ('daisy', (240, 240, 230)), ('allium', (190, 120, 230)), ('bluet', (220, 230, 240)), ('deepslate_tile', (55, 55, 60)),
    ('wildflowers', (240, 220, 90)), ('firefly', (60, 90, 40)), ('rose', (200, 30, 40)), ('peony', (230, 170, 220)),
    ('lilac', (200, 150, 220)), ('orchid', (60, 170, 230)), ('leaf_litter', (170, 120, 60)),
    ('dry_grass', (190, 170, 100)), ('dead_bush', (130, 95, 50)), ('bush', (80, 130, 50)), ('copper', (190, 110, 80)),
]


def color(n):
    s = n.replace('minecraft:', '')
    for k, c in COL:
        if k in s:
            return c
    return (200, 0, 200)


cols = np.array([color(n) for n in pal], np.float32)
cols[0] = 0
W_, H_, _ = a.shape


def topdown(path):
    nz = a != 0
    ys = np.where(nz.any(1), H_ - 1 - np.argmax(nz[:, ::-1, :], axis=1), -1)  # [x,z]
    ids = np.take_along_axis(a, np.clip(ys, 0, None)[:, None, :], 1)[:, 0, :]
    img = cols[ids]
    shade = np.ones_like(ys, np.float32)
    gx = np.zeros_like(shade); gx[1:, :] = ys[1:, :] - ys[:-1, :]
    gz = np.zeros_like(shade); gz[:, 1:] = ys[:, 1:] - ys[:, :-1]
    shade = np.clip(1 + 0.08 * (gx + gz), 0.6, 1.3)
    hgt = np.clip((ys - 40) / 120, 0, 1) * 0.35 + 0.75
    img = img * (shade * hgt)[..., None]
    img[ys < 0] = (25, 35, 60)
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8).transpose(1, 0, 2))
    im = im.resize((im.width * 3, im.height * 3), Image.NEAREST)
    im.save(path)


def iso(path, x0=0, x1=None, z0=0, z1=None, scale=2, rot=0):
    sub = a[x0:x1, :, z0:z1]
    if rot:
        sub = np.rot90(sub, rot, axes=(0, 2))
    w, h, d = sub.shape
    nz = sub != 0
    # exposed voxels only
    exp = nz.copy()
    inner = nz[1:-1, 1:-1, 1:-1] & nz[2:, 1:-1, 1:-1] & nz[1:-1, 2:, 1:-1] & nz[1:-1, 1:-1, 2:]
    exp[1:-1, 1:-1, 1:-1] &= ~inner
    X, Y, Z = np.nonzero(exp)
    ids = sub[X, Y, Z]
    above_air = np.ones(len(X), bool)
    m = Y < h - 1
    above_air[m] = sub[X[m], Y[m] + 1, Z[m]] == 0
    c = cols[ids] * np.where(above_air, 1.0, 0.72)[:, None]
    sx = (X - Z) * 2 + 2 * d
    sy = (X + Z) - 2 * Y + 2 * h
    depth = X + Z + Y * 1.0001
    order = np.argsort(depth)
    Wimg, Himg = 2 * (w + d) + 4, (w + d) + 2 * h + 4
    img = np.zeros((Himg, Wimg, 3), np.float32)
    img[:] = (150, 190, 235)
    grad = np.linspace(0, 1, Himg)[:, None, None]
    img = img * (1 - grad) + np.array([225, 235, 245]) * grad
    for dy in (0, 1):
        for dx in (0, 1):
            img[sy[order] + dy, sx[order] + dx] = c[order]
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    bb = im.getbbox()
    im = im.resize((im.width * scale, im.height * scale), Image.NEAREST)
    im.save(path)


if __name__ == '__main__':
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    topdown(os.path.join(out, 'top.png'))
    iso(os.path.join(out, 'iso_all.png'), scale=1)
    c = 160
    iso(os.path.join(out, 'iso_center.png'), c - 45, c + 45, c - 45, c + 45, scale=3)
    for name, (cx, cz) in {'frost': (0, -98), 'desert': (0, 98), 'cherry': (98, 0), 'volcano': (-99, 0)}.items():
        iso(os.path.join(out, f'iso_{name}.png'), c + cx - 38, c + cx + 38, c + cz - 38, c + cz + 38, scale=3)
