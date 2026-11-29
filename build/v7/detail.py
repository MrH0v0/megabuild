"""LOD-B architecture: real arches, string courses, balusters, pitched roofs, stairs.

Used for the representative (hero) area that is inspected close up.  Everything is still
fill-based, so a whole arcade run costs a handful of commands.
"""
from lib import (Boxes, Mask, chamf_rect, slab, plate, wall, cornice, balustrade, spire,
                 WHITE, WHITE2, WHITE3, TRIM, TRIM2, SLOT, SLOT2, GOLD, GOLD2, GLASS,
                 LANTERN, SEA, GRASS, MOSS, LEAF, LEAF2, TRUNK)


def _put(bx, axis, fixed, a, y, mat, span=1, depth=0):
    if axis == 'x':
        bx.box(a, y, fixed, a + span - 1, y, fixed + depth, mat)
    else:
        bx.box(fixed, y, a, fixed + depth, y, a + span - 1, mat)


def arcade(bx, axis, fixed, a0, a1, y0, h, bay=16, mat=SLOT, frame=TRIM2, head=None, depth=0):
    """Blind arcade carved into a wall plane: openings with pointed arch heads.

    depth>0 carves a real recess (air) with the dark backing `depth` blocks in, and builds
    jambs / sill / arch steps out of `frame` so the opening reads as a hole, not a decal.
    """
    n = max(1, (a1 - a0 + 1) // bay)
    for i in range(n):
        a = a0 + i * bay + 3
        b = min(a + bay - 7, a1 - 2)
        if b <= a:
            continue
        body_h = max(4, h - 10)
        steps = min(5, max(1, (b - a + 1) // 2))
        top_y = min(y0 + body_h + steps, y0 + h - 1)
        if depth:
            if axis == 'x':
                bx.box(a, y0, fixed, b, top_y, fixed + depth, 'air')
                bx.box(a, y0, fixed + depth, b, top_y, fixed + depth, mat)
                for k in range(1, steps + 1):
                    y = top_y - k + 1
                    if y < y0 + body_h:
                        break
                    bx.box(a, y, fixed, a + k - 1, y, fixed + depth, frame)
                    bx.box(b - k + 1, y, fixed, b, y, fixed + depth, frame)
                bx.box(a - 2, y0 - 2, fixed, a - 1, top_y + 1, fixed + depth, frame)
                bx.box(b + 1, y0 - 2, fixed, b + 2, top_y + 1, fixed + depth, frame)
                bx.box(a - 2, y0 - 3, fixed, b + 2, y0 - 1, fixed + depth, frame)
            else:
                bx.box(fixed, y0, a, fixed + depth, top_y, b, 'air')
                bx.box(fixed + depth, y0, a, fixed + depth, top_y, b, mat)
                for k in range(1, steps + 1):
                    y = top_y - k + 1
                    if y < y0 + body_h:
                        break
                    bx.box(fixed, y, a, fixed + depth, y, a + k - 1, frame)
                    bx.box(fixed, y, b - k + 1, fixed + depth, y, b, frame)
                bx.box(fixed, y0 - 2, a - 2, fixed + depth, top_y + 1, a - 1, frame)
                bx.box(fixed, y0 - 2, b + 1, fixed + depth, top_y + 1, b + 2, frame)
                bx.box(fixed, y0 - 3, a - 2, fixed + depth, y0 - 1, b + 2, frame)
        else:
            if axis == 'x':
                bx.box(a, y0, fixed, b, y0 + body_h - 1, fixed, mat)
                for k in range(1, steps + 1):
                    yy = y0 + body_h + k - 1
                    if yy > y0 + h - 1:
                        break
                    _put(bx, axis, fixed, a + k - 1, yy, mat)
                    _put(bx, axis, fixed, b - k + 1, yy, mat)
                if b - a + 1 > 2 * steps:
                    yy = y0 + body_h + steps
                    bx.box(a + steps, yy, fixed, b - steps, yy, fixed, mat)
            else:
                bx.box(fixed, y0, a, fixed, y0 + body_h - 1, b, mat)
                for k in range(1, steps + 1):
                    yy = y0 + body_h + k - 1
                    if yy > y0 + h - 1:
                        break
                    _put(bx, axis, fixed, a + k - 1, yy, mat)
                    _put(bx, axis, fixed, b - k + 1, yy, mat)
            _put(bx, axis, fixed, a - 1, y0 + body_h, frame, span=2)
            _put(bx, axis, fixed, b - 1, y0 + body_h, frame, span=2)


def window_grid(bx, axis, fixed, a0, a1, y0, floors, floor_h, w_open=2, h_open=6,
                spacing=9, mat=SLOT, sill=TRIM2):
    """Rows of lancet windows with sills - the facade rhythm that reads at close range."""
    a = a0 + 2
    while a + w_open <= a1 - 1:
        for f in range(floors):
            y = y0 + f * floor_h + 3
            if axis == 'x':
                bx.box(a, y, fixed, a + w_open - 1, y + h_open - 1, fixed, mat)
                bx.box(a - 1, y - 1, fixed - 1, a + w_open, y - 1, fixed + 1, sill)
            else:
                bx.box(fixed, y, a, fixed, y + h_open - 1, a + w_open - 1, mat)
                bx.box(fixed - 1, y - 1, a - 1, fixed + 1, y - 1, a + w_open, sill)
        a += spacing


def entablature(bx, mask, y, thick=3, out=2, dentil=4):
    ring = mask.dilate(out)
    band = ring.minus(mask.erode(1))
    for x0, z0, x1, z1 in band.rects():
        bx.box(x0, y, z0, x1, y + thick - 1, z1, TRIM)
    for x0, z0, x1, z1 in ring.rects():
        bx.box(x0, y + thick, z0, x1, y + thick, z1, WHITE3)
    # dentils: small blocks under the overhang, every `dentil`
    for x, z, ax in band.boundary():
        u = x if ax == 'x' else z
        if (u % dentil) < 2:
            bx.box(x, y - 2, z, x, y - 1, z, TRIM2)


def balusters(bx, axis, a0, a1, fixed, y, h=6, pitch=4, mat=WHITE3, rail=TRIM2):
    """Real balustrade: rail, base, posts every `pitch`, thin balusters between."""
    if axis == 'x':
        bx.box(a0, y, fixed, a1, y, fixed, rail)
        bx.box(a0, y + h - 1, fixed, a1, y + h - 1, fixed, rail)
        x = a0
        while x <= a1:
            if (x - a0) % pitch < 2:
                bx.box(x, y + 1, fixed, x, y + h - 2, fixed, mat)
            x += 2
    else:
        bx.box(fixed, y, a0, fixed, y, a1, rail)
        bx.box(fixed, y + h - 1, a0, fixed, y + h - 1, a1, rail)
        z = a0
        while z <= a1:
            if (z - a0) % pitch < 2:
                bx.box(fixed, y + 1, z, fixed, y + h - 2, z, mat)
            z += 2


def gable_roof(bx, cx, cz, w, d, y0, rise, mat=WHITE3, mat2=WHITE, over=3):
    """Pitched roof along z: two stepped slopes meeting at a ridge."""
    hw = w // 2 + over
    steps = max(3, rise // 2)
    for k in range(steps + 1):
        yy = y0 + k * 2
        inset = int((hw) * (k / steps))
        x0, x1 = cx - hw + inset, cx + hw - inset
        if x0 > x1:
            break
        half = max(1, (x1 - x0 + 1) // 4)
        bx.box(x0, yy, cz - d // 2 - over, x0 + half, yy, cz + d // 2 + over, mat)
        bx.box(x1 - half, yy, cz - d // 2 - over, x1, yy, cz + d // 2 + over, mat)
        bx.box(x0, yy, cz - d // 2 - over, x1, yy, cz - d // 2 - over + 2, mat2)
        bx.box(x0, yy, cz + d // 2 + over - 2, x1, yy, cz + d // 2 + over, mat2)
    bx.box(cx - 1, y0 + steps * 2, cz - d // 2 - over, cx + 1, y0 + steps * 2,
           cz + d // 2 + over, TRIM2)


def grand_stair(bx, cx, z_top, z_bot, y_top, width, mat=WHITE2, rail=TRIM2, step=2):
    """Straight monumental stair descending toward +z."""
    n = max(1, (y_top - 64) // 1)
    y = y_top
    z = z_top
    while y > 66 and z < z_bot:
        bx.box(cx - width // 2, y - 3, z, cx + width // 2, y, z + step, mat)
        y -= 1
        z += step
    # cheek walls
    for sx in (-1, 1):
        x = cx + sx * (width // 2 + 3)
        bx.box(x - 2, 66, z_top, x + 2, y_top + 2, z_bot, mat)
        balusters(bx, 'z', z_top, z_bot, x, y_top + 3, h=5, pitch=6)


def obelisk(bx, x, z, y0, h, w=6, mat=WHITE3, tip=GOLD2):
    bx.box(x - w // 2 - 2, y0, z - w // 2 - 2, x + w // 2 + 2, y0 + 3, z + w // 2 + 2, TRIM2)
    bx.box(x - w // 2, y0 + 4, z - w // 2, x + w // 2, y0 + h, z + w // 2, mat)
    for k in range(1, 6):
        s = max(0, w // 2 - k // 2)
        bx.box(x - s, y0 + h + k, z - s, x + s, y0 + h + k, z + s, mat)
    bx.box(x, y0 + h + 6, z, x, y0 + h + 10, z, tip)


def statue(bx, x, z, y0, h=14, mat=WHITE3):
    bx.box(x - 3, y0, z - 3, x + 3, y0 + 3, z + 3, TRIM2)
    bx.box(x - 1, y0 + 4, z - 1, x + 1, y0 + h - 4, z + 1, mat)
    bx.box(x - 2, y0 + h - 3, z - 1, x + 2, y0 + h - 1, z + 1, mat)
    bx.box(x - 1, y0 + h, z - 1, x + 1, y0 + h + 2, z + 1, mat)


def niche(bx, axis, face, a0, a1, y0, y1, depth=18, inward=1, back=SLOT, frame=TRIM2):
    """A big deep recess in a face - the shadow event that makes a tall wall read as mass.

    `face` is the wall plane, `inward` the direction the recess goes (+1 = toward +axis).
    """
    d = depth * (1 if inward >= 0 else -1)
    if axis == 'x':
        zi = face + d
        lo, hi = min(face, zi), max(face, zi)
        bx.box(a0, y0, lo, a1, y1, hi, 'air')
        bx.box(a0, y0, zi, a1, y1, zi, back)
        fo = face + (3 if inward >= 0 else -3)
        f0, f1 = min(face, fo), max(face, fo)
        bx.box(a0 - 5, y0 - 5, f0, a1 + 5, y0 - 1, f1, frame)
        bx.box(a0 - 5, y1 + 1, f0, a1 + 5, y1 + 5, f1, frame)
        bx.box(a0 - 5, y0, f0, a0 - 1, y1, f1, frame)
        bx.box(a1 + 1, y0, f0, a1 + 5, y1, f1, frame)
        for k in range(1, 4):
            xx = a0 + (a1 - a0) * k // 4
            bx.box(xx, y0, min(face, zi), xx + 2, y1, max(face, zi), frame)
    else:
        xi = face + d
        lo, hi = min(face, xi), max(face, xi)
        bx.box(lo, y0, a0, hi, y1, a1, 'air')
        bx.box(xi, y0, a0, xi, y1, a1, back)
        fo = face + (3 if inward >= 0 else -3)
        f0, f1 = min(face, fo), max(face, fo)
        bx.box(f0, y0 - 5, a0 - 5, f1, y0 - 1, a1 + 5, frame)
        bx.box(f0, y1 + 1, a0 - 5, f1, y1 + 5, a1 + 5, frame)
        bx.box(f0, y0, a0 - 5, f1, y1, a0 - 1, frame)
        bx.box(f0, y0, a1 + 1, f1, y1, a1 + 5, frame)
        for k in range(1, 4):
            zz = a0 + (a1 - a0) * k // 4
            bx.box(min(face, xi), y0, zz, max(face, xi), y1, zz + 2, frame)


def loggia(bx, mask, y0, h, out=16, mat=WHITE, col=TRIM2, ceil=TRIM):
    """Cantilevered arcaded gallery: a slab band + columns + railing - a horizontal shadow."""
    band = mask.dilate(out).minus(mask.erode(1))
    slab(bx, band, y0, y0 + 2, mat)
    slab(bx, band, y0 + h - 2, y0 + h, ceil)
    edge = mask.dilate(out).minus(mask.dilate(max(0, out - 1)))
    face = edge.boundary()
    for x, z, ax in face:
        u = x if ax == 'x' else z
        if (u % 14) < 4:
            bx.box(x, y0 + 3, z, x, y0 + h - 3, z, col)
    for x, z, ax in face:
        u = x if ax == 'x' else z
        if (u % 6) < 2:
            bx.box(x, y0 + 3, z, x, y0 + 5, z, col)


def tree_cypress(bx, x, z, y0, h=26, r=3):
    bx.box(x, y0, z, x, y0 + 4, z, TRUNK)
    for k in range(0, h, 2):
        rr = max(0, r - k // 8)
        bx.box(x - rr, y0 + 4 + k, z - rr, x + rr, y0 + 5 + k, z + rr, LEAF2)


def planter(bx, x, z, y0, r=5):
    bx.box(x - r, y0, z - r, x + r, y0 + 2, z + r, TRIM2)
    bx.box(x - r + 1, y0 + 3, z - r + 1, x + r - 1, y0 + 3, z + r - 1, GRASS)
    bx.box(x - r + 2, y0 + 4, z - r + 2, x + r - 2, y0 + 8, z + r - 2, LEAF)
