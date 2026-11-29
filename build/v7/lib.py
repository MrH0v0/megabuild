"""V7 building blocks: 2D masks, vertical-run emission, facades, spires.

Everything is expressed as axis-aligned fills so the server does the heavy lifting in one
command per run.  A footprint mask is rasterised over its bbox, then extruded vertically:
boundary cells become wall runs (merged along the face axis), interior cells become slabs.
"""
import math

import numpy as np

# ---------------------------------------------------------------- palette
WHITE = 'smooth_quartz'          # main alabaster
WHITE2 = 'quartz_block'          # slight grit variation
WHITE3 = 'calcite'               # brightest highlight
TRIM = 'quartz_bricks'           # cornice / moulding
TRIM2 = 'light_gray_concrete'    # shadow band, less saturated
SLOT = 'deepslate_tiles'         # dark lancet / arcade void
SLOT2 = 'gray_concrete'          # softer recess
GLASS = 'light_blue_stained_glass'
GOLD = 'gold_block'
GOLD2 = 'waxed_exposed_copper'
ROCK = ['deepslate', 'tuff', 'stone', 'andesite', 'cobbled_deepslate']
ROCK_DARK = 'deepslate'
GRASS = 'grass_block'
MOSS = 'moss_block'
LEAF = 'azalea_leaves'
LEAF2 = 'dark_oak_leaves'
TRUNK = 'dark_oak_log'
WATER = 'water'
LANTERN = 'lantern'
SEA = 'sea_lantern'


class Boxes:
    """Collects axis-aligned boxes, merging and deduplicating nothing - the writer tiles them."""

    def __init__(self):
        self.items = []

    def box(self, x0, y0, z0, x1, y1, z1, mat):
        x0, y0, z0 = int(x0), int(y0), int(z0)
        x1, y1, z1 = int(x1), int(y1), int(z1)
        if x0 > x1:
            x0, x1 = x1, x0
        if y0 > y1:
            y0, y1 = y1, y0
        if z0 > z1:
            z0, z1 = z1, z0
        self.items.append((x0, y0, z0, x1, y1, z1, mat))

    def __len__(self):
        return len(self.items)

    def volume(self):
        return sum((b[3] - b[0] + 1) * (b[4] - b[1] + 1) * (b[5] - b[2] + 1) for b in self.items)


# ---------------------------------------------------------------- masks
class Mask:
    """2D boolean footprint with world-space origin."""

    __slots__ = ('x0', 'z0', 'a')

    def __init__(self, x0, z0, a):
        self.x0 = int(x0)
        self.z0 = int(z0)
        self.a = a.astype(bool)

    @property
    def x1(self):
        return self.x0 + self.a.shape[0] - 1

    @property
    def z1(self):
        return self.z0 + self.a.shape[1] - 1

    def erode(self, iters=1):
        a = self.a
        for _ in range(iters):
            p = a.copy()
            p[1:, :] &= a[:-1, :]
            p[:-1, :] &= a[1:, :]
            p[:, 1:] &= a[:, :-1]
            p[:, :-1] &= a[:, 1:]
            a = p
        return Mask(self.x0 + iters, self.z0 + iters, a[iters:-iters, iters:-iters] if iters else a)

    def dilate(self, iters=1):
        a = self.a
        for _ in range(iters):
            p = a.copy()
            p[1:, :] |= a[:-1, :]
            p[:-1, :] |= a[1:, :]
            p[:, 1:] |= a[:, :-1]
            p[:, :-1] |= a[:, 1:]
            a = p
        return Mask(self.x0 - iters, self.z0 - iters, a)

    def shrink_to(self, keep):
        """Keep `keep` cells of erosion, then return."""
        return self.erode(keep) if keep else self

    def __and__(self, other):
        x0 = min(self.x0, other.x0)
        x1 = max(self.x1, other.x1)
        z0 = min(self.z0, other.z0)
        z1 = max(self.z1, other.z1)
        a = np.zeros((x1 - x0 + 1, z1 - z0 + 1), bool)
        a[self.x0 - x0:self.x1 - x0 + 1, self.z0 - z0:self.z1 - z0 + 1] |= self.a
        b = np.zeros_like(a)
        b[other.x0 - x0:other.x1 - x0 + 1, other.z0 - z0:other.z1 - z0 + 1] |= other.a
        return Mask(x0, z0, a & b)

    def __or__(self, other):
        x0 = min(self.x0, other.x0)
        x1 = max(self.x1, other.x1)
        z0 = min(self.z0, other.z0)
        z1 = max(self.z1, other.z1)
        a = np.zeros((x1 - x0 + 1, z1 - z0 + 1), bool)
        a[self.x0 - x0:self.x1 - x0 + 1, self.z0 - z0:self.z1 - z0 + 1] |= self.a
        a[other.x0 - x0:other.x1 - x0 + 1, other.z0 - z0:other.z1 - z0 + 1] |= other.a
        return Mask(x0, z0, a)

    def minus(self, other):
        x0 = min(self.x0, other.x0)
        x1 = max(self.x1, other.x1)
        z0 = min(self.z0, other.z0)
        z1 = max(self.z1, other.z1)
        a = np.zeros((x1 - x0 + 1, z1 - z0 + 1), bool)
        a[self.x0 - x0:self.x1 - x0 + 1, self.z0 - z0:self.z1 - z0 + 1] |= self.a
        b = np.zeros_like(a)
        b[other.x0 - x0:other.x1 - x0 + 1, other.z0 - z0:other.z1 - z0 + 1] |= other.a
        return Mask(x0, z0, a & ~b)

    def count(self):
        return int(self.a.sum())

    def bbox(self):
        xs = np.flatnonzero(self.a.any(axis=1))
        zs = np.flatnonzero(self.a.any(axis=0))
        if not len(xs):
            return None
        return (self.x0 + xs[0], self.z0 + zs[0], self.x0 + xs[-1], self.z0 + zs[-1])

    def rows(self):
        """[(z, [(xstart, xend), ...]), ...] runs along x."""
        for j in range(self.a.shape[1]):
            row = self.a[:, j]
            if not row.any():
                continue
            d = np.flatnonzero(np.diff(np.concatenate(([0], row.view(np.int8), [0]))))
            for k in range(0, len(d), 2):
                yield self.z0 + j, self.x0 + int(d[k]), self.x0 + int(d[k + 1]) - 1

    def cols(self):
        """[(x, [(zstart, zend), ...]), ...] runs along z."""
        for i in range(self.a.shape[0]):
            col = self.a[i, :]
            if not col.any():
                continue
            d = np.flatnonzero(np.diff(np.concatenate(([0], col.view(np.int8), [0]))))
            for k in range(0, len(d), 2):
                yield self.x0 + i, self.z0 + int(d[k]), self.z0 + int(d[k + 1]) - 1

    def boundary(self):
        """(x, z, axis) boundary cells; axis is the run direction ('x' or 'z')."""
        a = self.a
        er = np.ones_like(a)
        er[1:, :] &= a[:-1, :]
        er[:-1, :] &= a[1:, :]
        er[:, 1:] &= a[:, :-1]
        er[:, :-1] &= a[:, 1:]
        edge = a & ~er
        nx, nz = a.shape
        out = []
        xs, zs = np.nonzero(edge)
        for i, j in zip(xs.tolist(), zs.tolist()):
            oz = (j == 0 or not a[i, j - 1]) or (j + 1 == nz or not a[i, j + 1])
            ox = (i == 0 or not a[i - 1, j]) or (i + 1 == nx or not a[i + 1, j])
            out.append((self.x0 + i, self.z0 + j, 'x' if (oz and not ox) else 'z'))
        return out

    def rects(self):
        """Greedy decomposition into rectangles - one fill can cover a whole straight edge."""
        a = self.a
        nx, nz = a.shape
        free = a.copy()
        out = []
        for i in range(nx):
            row = free[i]
            j = 0
            while j < nz:
                if not row[j]:
                    j += 1
                    continue
                i2 = i
                while i2 + 1 < nx and free[i2 + 1, j]:
                    i2 += 1
                j2 = j
                while j2 + 1 < nz and free[i:i2 + 1, j2 + 1].all():
                    j2 += 1
                free[i:i2 + 1, j:j2 + 1] = False
                out.append((self.x0 + i, self.z0 + j, self.x0 + i2, self.z0 + j2))
                j = j2 + 1
        return out


def chamf_rect(cx, cz, w, d, c, q=0, jitter=None, seed=0):
    """Chamfered rectangle (octagon) mask; w/d are full sizes, c the corner chamfer.

    q>0 quantises the chamfer into big steps (keeps the fill count low while still reading
    as a cut corner).
    """
    hw, hd = w / 2.0, d / 2.0
    x0, x1 = int(math.floor(cx - hw)) - 1, int(math.ceil(cx + hw)) + 1
    z0, z1 = int(math.floor(cz - hd)) - 1, int(math.ceil(cz + hd)) + 1
    xs = np.arange(x0, x1 + 1)
    zs = np.arange(z0, z1 + 1)
    ax = np.abs(xs - cx)[:, None]
    az = np.abs(zs - cz)[None, :]
    if q > 0:
        diag = np.floor(ax / q) * q + np.floor(az / q) * q
    else:
        diag = ax + az
    a = (ax <= hw) & (az <= hd) & (diag <= (hw + hd - c))
    return Mask(x0, z0, a)


def ellipse(cx, cz, rx, rz, seed=0, wobble=0.0, harm=3):
    x0, x1 = int(math.floor(cx - rx)) - 2, int(math.ceil(cx + rx)) + 2
    z0, z1 = int(math.floor(cz - rz)) - 2, int(math.ceil(cz + rz)) + 2
    xs = np.arange(x0, x1 + 1)
    zs = np.arange(z0, z1 + 1)
    dx = (xs - cx) / rx
    dz = (zs - cz) / rz
    r = np.sqrt(dx[:, None] ** 2 + dz[None, :] ** 2)
    a = r <= 1.0
    if wobble:
        rng = np.random.default_rng(seed)
        ph = rng.uniform(0, 6.283, harm)
        ang = np.arctan2(dz[None, :], dx[:, None])
        bump = sum(np.sin(ph[k] + (k + 2) * ang) for k in range(harm)) / harm
        a &= r <= (1.0 + wobble * bump)
    return Mask(x0, z0, a)


def rand_poly_blob(cx, cz, w, d, sides=8, wob=0.18, seed=0):
    """Irregular convex-ish polygon footprint (rounded via angle-bucket radii)."""
    rng = np.random.default_rng(seed)
    xs = np.arange(int(cx - w), int(cx + w) + 1)
    zs = np.arange(int(cz - d), int(cz + d) + 1)
    ang = np.arctan2((zs - cz)[None, :] / max(d, 1), (xs - cx)[:, None] / max(w, 1))
    rr = np.sqrt(((xs - cx)[:, None] / w) ** 2 + ((zs - cz)[None, :] / d) ** 2)
    base = 0.82 + rng.uniform(-wob, wob, sides)
    phase = rng.uniform(0, 6.283, sides)
    lim = np.zeros_like(rr)
    for k in range(sides):
        lim = np.maximum(lim, base[k] * np.cos(np.minimum(np.abs(ang * sides / (2 * math.pi) - k), 1.0) * math.pi / sides))
    # simpler: bucket by nearest side
    bucket = np.floor(((ang + math.pi) / (2 * math.pi)) * sides).astype(int) % sides
    lim = base[bucket] * 0.5 / np.cos(np.abs(((ang + math.pi) / (2 * math.pi) * sides - bucket - 0.5) * 2 * math.pi / sides))
    a = rr <= lim
    _ = phase
    return Mask(int(xs[0]), int(zs[0]), a)


# ---------------------------------------------------------------- emission
def slab(bx, mask, y0, y1, mat, step=1):
    """Solid horizontal slab over the mask, as greedy rectangles (few, big fills)."""
    for x0, z0, x1, z1 in mask.rects():
        bx.box(x0, y0, z0, x1, y1, z1, mat)


def plate(bx, mask, y0, mat, thick=2):
    slab(bx, mask, y0, y0 + thick - 1, mat)


def wall(bx, mask, y0, y1, mats, pitch=9, slot=1, rib=None, rib_pitch=36, rib_mat=TRIM2,
         rib_out=2, rib_width=2, skip=None):
    """Extrude the mask boundary as 1-thick walls with a vertical bay rhythm.

    mats(x, z, u, kind) -> block id; kind is 'face' | 'rib'
    """
    edge = mask.boundary()
    by_axis = {}
    for x, z, ax in edge:
        by_axis.setdefault(ax, []).append((x, z))
    for ax, cells in by_axis.items():
        # group cells into runs along their axis so a repeated rhythm becomes long fills
        if ax == 'x':
            cells.sort(key=lambda c: (c[1], c[0]))
            keyed = {}
            for x, z in cells:
                keyed.setdefault(z, []).append(x)
            for z, xs in keyed.items():
                xs.sort()
                start = xs[0]
                prev = xs[0]
                runs = []
                for x in xs[1:]:
                    if x != prev + 1:
                        runs.append((start, prev))
                        start = x
                    prev = x
                runs.append((start, prev))
                for a, b in runs:
                    # split a long run by the rhythm
                    s = a
                    while s <= b:
                        u = s
                        mat = mats(s, z, u, 'face')
                        e = s
                        while e + 1 <= b and mats(e + 1, z, e + 1, 'face') == mat:
                            e += 1
                        if mat is not None:
                            bx.box(s, y0, z, e, y1, z, mat)
                        s = e + 1
        else:
            cells.sort(key=lambda c: (c[0], c[1]))
            keyed = {}
            for x, z in cells:
                keyed.setdefault(x, []).append(z)
            for x, zs in keyed.items():
                zs.sort()
                start = zs[0]
                prev = zs[0]
                runs = []
                for z in zs[1:]:
                    if z != prev + 1:
                        runs.append((start, prev))
                        start = z
                    prev = z
                runs.append((start, prev))
                for a, b in runs:
                    s = a
                    while s <= b:
                        mat = mats(x, s, s, 'face')
                        e = s
                        while e + 1 <= b and mats(x, e + 1, e + 1, 'face') == mat:
                            e += 1
                        if mat is not None:
                            bx.box(x, y0, s, x, y1, e, mat)
                        s = e + 1
    if rib:
        ribs(bx, mask, y0, y1, rib, rib_pitch, rib_mat, rib_out, rib_width)


def ribs(bx, mask, y0, y1, sides=('x', 'z'), pitch=36, mat=TRIM2, out=2, width=2):
    """Protruding vertical buttress fins on the mask boundary, every `pitch` blocks."""
    a = mask.a
    nx, nz = a.shape
    for x, z, ax in mask.boundary():
        u = x if ax == 'x' else z
        if (u % pitch) >= width:
            continue
        i, j = x - mask.x0, z - mask.z0
        dz = 0
        if j + 1 < nz and not a[i, j + 1]:
            dz = 1
        elif j - 1 >= 0 and not a[i, j - 1]:
            dz = -1
        dx = 0
        if i + 1 < nx and not a[i + 1, j]:
            dx = 1
        elif i - 1 >= 0 and not a[i - 1, j]:
            dx = -1
        if dz and not dx:
            bx.box(x, y0, z + dz, x, y1, z + dz * out, mat)
        elif dx and not dz:
            bx.box(x + dx, y0, z, x + dx * out, y1, z, mat)


def cornice(bx, mask, y, thick=3, out=1, mat=TRIM, mat2=TRIM2):
    """Overhanging ring at height y: one greedy fill per straight stretch."""
    ring = mask.dilate(out)
    inner = mask.erode(out) if mask.count() > 8 else Mask(mask.x0, mask.z0, np.zeros((1, 1), bool))
    band = ring.minus(inner) if inner.count() else ring
    for x0, z0, x1, z1 in band.rects():
        bx.box(x0, y, z0, x1, y + thick - 1, z1, mat)
    for x0, z0, x1, z1 in ring.rects():
        bx.box(x0, y, z0, x1, y, z1, mat2)


def _b(m):
    bb = m.bbox()
    return bb or (0, 0, 0, 0)


def balustrade(bx, mask, y, mat=WHITE3, rail=TRIM2, h=4, pitch=6):
    """Post-and-rail parapet on the mask boundary (rails as greedy rects, posts as needles)."""
    if mask.count() < 12:
        return
    ring = mask.dilate(1).minus(mask.erode(1))
    for x0, z0, x1, z1 in ring.rects():
        bx.box(x0, y, z0, x1, y, z1, rail)
        bx.box(x0, y + h - 1, z0, x1, y + h - 1, z1, rail)
    for x, z, _ax in ring.boundary():
        if ((x + z) % pitch) < 2:
            bx.box(x, y + 1, z, x, y + h - 2, z, mat)


def bands(bx, mask, y0, y1, step, mat=TRIM2, thick=2, out=1, inner=2):
    """Horizontal string courses: thin rings every `step` blocks - the floor lines that make
    a tall facade read as storeys instead of stripes."""
    ring = mask.dilate(out).minus(mask.erode(inner))
    rects = ring.rects()
    y = y0 + step
    while y + thick <= y1:
        for x0, z0, x1, z1 in rects:
            bx.box(x0, y, z0, x1, y + thick - 1, z1, mat)
        y += step


def pinnacle(bx, x, z, y0, h, w, mat=WHITE, trim=TRIM, mat2=WHITE3, tip=GOLD2, minis=4):
    """Gothic pinnacle: square base turret with a cornice, four corner mini-spires and a
    central tapered spire - reads as an architectural element instead of a hair line."""
    w = max(6, int(w))
    base_h = max(10, int(h * 0.30))
    half = w // 2
    bx.box(x - half, y0, z - half, x + half, y0 + 3, z + half, trim)
    bx.box(x - half + 1, y0 + 4, z - half + 1, x + half - 1, y0 + base_h, z + half - 1, mat)
    # shaft grooves
    for gx in (-half + 3, half - 3):
        bx.box(x + gx, y0 + 5, z - half, x + gx, y0 + base_h, z - half, mat2)
        bx.box(x + gx, y0 + 5, z + half, x + gx, y0 + base_h, z + half, mat2)
    bx.box(x - half - 1, y0 + base_h + 1, z - half - 1, x + half + 1, y0 + base_h + 3,
           z + half + 1, trim)
    # corner mini spires
    if minis:
        cx = half - 1
        for sx in (-1, 1):
            for sz in (-1, 1):
                px, pz = x + sx * cx, z + sz * cx
                bx.box(px - 1, y0 + base_h + 4, pz - 1, px + 1, y0 + base_h + 8, pz + 1, mat)
                spire_cone(bx, px, pz, y0 + base_h + 9, max(6, h // 4), 3, mat2, tip)
    # central spire
    spire_cone(bx, x, z, y0 + base_h + 4, max(10, h - base_h - 4), max(3, w - 4), mat, tip)


def spire_cone(bx, x, z, y0, h, w, mat=WHITE3, tip=GOLD2, step=3):
    """Tapered spire: stepped square pyramid with a finial."""
    half = max(0, w // 2)
    y = y0
    done = 0
    while done < h - 6 and half > 0:
        dy = min(step, h - 6 - done)
        bx.box(x - half, y, z - half, x + half, y + dy - 1, z + half, mat)
        y += dy
        done += dy
        if done % (step * 3) == 0:
            half -= 1
    if h > 6:
        bx.box(x, y, z, x, y + 5, z, tip)
        bx.box(x - 1, y + 4, z, x + 1, y + 4, z, tip)


def spire(bx, x, z, y0, h, w0, mat=WHITE, trim=TRIM, tip=GOLD2, step=3, taper=0.62,
          mat2=WHITE3, tip_h=0.18):
    """Needle pinnacle: straight shaft, then a tapered crown, then a finial."""
    base = max(2, int(w0))
    shaft_h = int(h * (1 - taper - tip_h))
    crown_h = int(h * taper)
    fin_h = h - shaft_h - crown_h
    y = y0
    # plinth
    bx.box(x - base // 2 - 1, y, z - base // 2 - 1, x + base // 2 + 1, y + 2, z + base // 2 + 1, trim)
    y += 3
    # shaft
    sh = 0
    while sh < shaft_h:
        dy = min(step, shaft_h - sh)
        bx.box(x - base // 2, y, z - base // 2, x + base // 2, y + dy - 1, z + base // 2, mat)
        y += dy
        sh += dy
    # crown: taper to 1-2 blocks
    cw = float(base)
    done = 0
    while done < crown_h:
        dy = min(step, crown_h - done)
        half = max(0, int(round(cw / 2)))
        if half <= 0:
            break
        bx.box(x - half, y, z - half, x + half, y + dy - 1, z + half, mat2 if (done // step) % 2 else mat)
        cw = max(1.0, cw - (base / max(1, crown_h / step)) * 0.9)
        y += dy
        done += dy
    # finial
    if fin_h > 0:
        bx.box(x, y, z, x, y + fin_h - 1, z, tip)
        bx.box(x - 1, y + fin_h - 2, z, x + 1, y + fin_h - 2, z, tip)
        bx.box(x, y + fin_h - 2, z - 1, x, y + fin_h - 2, z + 1, tip)


def arcade_wall(bx, x0, x1, z, y0, bays, bay_w, pier_w, h, mat=WHITE, mir=TRIM, axis='x', face=1):
    """A run of blind arcade openings carved in a wall strip (single-sided decoration)."""
    step = bay_w + pier_w
    for i in range(bays):
        a = x0 + i * step
        b = a + bay_w - 1
        if b > x1:
            break
        if axis == 'x':
            bx.box(a, y0, z, b, y0 + h - 1, z, SLOT)
            # arch head as a stepped approximation
            for k in range(1, min(bay_w // 2, 6) + 1):
                bx.box(a + k - 1, y0 + h + k - 1, z, a + k - 1, y0 + h + k - 1, z, SLOT)
                bx.box(b - k + 1, y0 + h + k - 1, z, b - k + 1, y0 + h + k - 1, z, SLOT)
            bx.box(a, y0, z + face, b, y0 + h - 1, z + face, SLOT)
        else:
            bx.box(x0, y0, a, x0, y0 + h - 1, b, SLOT)
    _ = mir


def tree(bx, x, y, z, h, leaf=LEAF, r=3, seed=0):
    rng = np.random.default_rng(seed)
    th = h
    bx.box(x, y, z, x, y + th, z, TRUNK)
    for dy in range(max(1, th - 4), th + 2):
        rr = max(1, r - (th + 1 - dy) // 2)
        bx.box(x - rr, y + dy, z - rr, x + rr, y + dy, z + rr, leaf if rng.random() > 0.15 else LEAF2)
