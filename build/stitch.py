"""Composite orthographic slices into one full panel.

The renderer caps a single request at 40M voxels, so a 640-wide elevation cannot be
rendered in one call. Slices taken with the SAME x/y bounds share scale and alignment,
so they can be merged: start from the backmost slice and paste each nearer slice where
it is not background.

Usage:
    python build/stitch.py out.png back.png mid.png front.png [--scale 2] [--bg auto|RRGGBB]
"""
import argparse
import sys

from PIL import Image


def background(image, override=None, tolerance=6):
    if override and override != 'auto':
        value = override.lstrip('#')
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    # the sky/void colour occupies the corners of an orthographic panel
    corners = [image.getpixel(p) for p in ((0, 0), (image.width - 1, 0),
                                           (0, image.height - 1), (image.width - 1, image.height - 1))]
    from collections import Counter
    return Counter(corners).most_common(1)[0][0]


def composite(paths, bg=None, tolerance=6):
    images = [Image.open(p).convert('RGB') for p in paths]
    size = images[0].size
    for path, image in zip(paths, images):
        if image.size != size:
            raise SystemExit(f'{path} is {image.size}, expected {size}: slices must share bounds')
    bg_color = background(images[0], bg, tolerance)
    tol = tolerance
    out = images[0].copy()
    for image in images[1:]:
        mask = Image.new('L', size, 0)
        src = image.load()
        msk = mask.load()
        for y in range(size[1]):
            for x in range(size[0]):
                pixel = src[x, y]
                if max(abs(pixel[i] - bg_color[i]) for i in range(3)) > tol:
                    msk[x, y] = 255
        out.paste(image, (0, 0), mask)
    return out, bg_color


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('slices', nargs='+', help='backmost first, frontmost last')
    ap.add_argument('--scale', type=int, default=1)
    ap.add_argument('--bg', default='auto')
    ap.add_argument('--tolerance', type=int, default=6)
    args = ap.parse_args()

    out, bg = composite(args.slices, args.bg, args.tolerance)
    if args.scale > 1:
        out = out.resize((out.width * args.scale, out.height * args.scale), Image.NEAREST)
    out.save(args.out)
    print(f'{args.out}  {out.size[0]}x{out.size[1]}  slices={len(args.slices)}  bg={bg}')


if __name__ == '__main__':
    main()
