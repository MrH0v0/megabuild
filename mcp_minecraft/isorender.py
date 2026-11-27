"""Textured isometric renderer for Minecraft worlds (uses block textures from the installed game jar).

Used by the render tool and for the README images. Textures are read from your own game install, not shipped.
"""
import io, math, os, re, sys, zipfile
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mc  # noqa: E402
from blockcolors import color as flat_color  # noqa: E402

GRASS = (124, 189, 92)
FOLIAGE = {'oak': (89, 174, 48), 'birch': (128, 167, 85), 'spruce': (97, 153, 97), 'jungle': (48, 187, 11),
           'acacia': (89, 174, 48), 'dark_oak': (89, 174, 48), 'mangrove': (141, 177, 39)}
WATER = (63, 118, 228)


class Textures:
    def __init__(self):
        if not mc.VERSION:
            raise FileNotFoundError('No installed Minecraft version for block textures')
        jar = os.path.join(mc.MC, 'versions', mc.VERSION, mc.VERSION + '.jar')
        self.z = zipfile.ZipFile(jar)
        self.names = {n[len('assets/minecraft/textures/block/'):-4] for n in self.z.namelist()
                      if n.startswith('assets/minecraft/textures/block/') and n.endswith('.png')}
        self.cache = {}

    def get(self, name, tint=None):
        key = (name, tint)
        if key in self.cache:
            return self.cache[key]
        if name not in self.names:
            self.cache[key] = None
            return None
        im = Image.open(io.BytesIO(self.z.read(f'assets/minecraft/textures/block/{name}.png'))).convert('RGBA')
        w = im.width
        im = im.crop((0, 0, w, w))            # animated strips: first frame
        if w != 16:
            im = im.resize((16, 16), Image.NEAREST)
        a = np.asarray(im).astype(np.float32)
        if tint:
            a[..., :3] *= np.array(tint, np.float32) / 255.0
        self.cache[key] = a
        return a

    def first(self, *names, tint=None):
        for n in names:
            t = self.get(n, tint)
            if t is not None:
                return t
        return None


def solid_color_tex(rgb):
    a = np.zeros((16, 16, 4), np.float32)
    a[..., :3] = rgb
    a[..., 3] = 255
    # subtle noise so flat colours do not look plastic
    rnd = np.random.RandomState(hash(rgb) & 0xffff).rand(16, 16, 1) * 18 - 9
    a[..., :3] = np.clip(a[..., :3] + rnd, 0, 255)
    return a


PLANT_WORDS = ('short_grass', 'tall_grass', 'fern', 'poppy', 'dandelion', 'cornflower', 'oxeye_daisy', 'azure_bluet',
               'allium', 'blue_orchid', 'tulip', 'lily_of_the_valley', 'dead_bush', 'dry_grass', 'sugar_cane', 'lilac',
               'peony', 'rose_bush', 'sunflower', 'bush', 'cactus_flower', 'sapling', 'hanging_roots', 'cave_vines',
               'pointed_dripstone', 'amethyst_cluster', 'amethyst_bud', 'cocoa', 'sweet_berry', 'vine', 'glow_lichen',
               'spore_blossom', 'torch', 'mushroom')
FLAT_WORDS = ('pink_petals', 'wildflowers', 'leaf_litter', 'lily_pad')
THIN_WORDS = ('_fence', '_wall', 'iron_chain', 'iron_bars', '_pane', 'end_rod', 'lightning_rod')
FACINGS = ('north', 'east', 'south', 'west')


def parse(state):
    name = state.replace('minecraft:', '')
    props = {}
    if '[' in name:
        name, p = name[:-1].split('[', 1)
        for kv in p.split(','):
            if '=' in kv:
                k, v = kv.split('=', 1)
                props[k] = v
    return name, props


def material(name):
    """Base material texture names for slabs/stairs/walls/fences."""
    for suf in ('_slab', '_stairs', '_wall', '_fence_gate', '_fence', '_trapdoor', '_pressure_plate', '_button'):
        if name.endswith(suf):
            m = name[:-len(suf)]
            cands = [m, m + 's', m + '_planks', m.replace('_brick', '_bricks'), m.replace('_tile', '_tiles')]
            if 'sandstone' in m:
                cands = [m.replace('smooth_', '') + '_top', m] + cands
            if m in ('smooth_stone',):
                cands = ['smooth_stone']
            return cands
    return None


def cube_textures(textures, name, props):
    """Top and side textures for a block or its underlying building material."""
    if name == 'grass_block':
        if props.get('snowy') == 'true':
            return textures.get('snow'), textures.get('grass_block_snow')
        top = textures.get('grass_block_top', GRASS)
        side = textures.get('grass_block_side')
        overlay = textures.get('grass_block_side_overlay', GRASS)
        if side is not None and overlay is not None:
            side = np.where(overlay[..., 3:4] > 20, overlay, side)
        return top, side
    candidates = material(name)
    if candidates:
        top = textures.first(*candidates)
        if top is None:
            top = solid_color_tex(flat_color(name))
            return top, top
        side = textures.first(candidates[0].replace('_top', ''), 'sandstone') if 'sandstone' in candidates[0] else top
        return top, side
    top = textures.first(name + '_top', name + '_end', name)
    side = textures.first(name + '_side', name, name + '_front')
    if name.endswith(('_log', '_stem')) or name in ('basalt', 'polished_basalt', 'hay_block', 'bone_block',
                                                  'quartz_pillar', 'purpur_pillar'):
        if props.get('axis', 'y') != 'y':
            top = side
    if name in ('chiseled_sandstone', 'cut_sandstone'):
        top = textures.get('sandstone_top')
    if top is None and side is None:
        top = solid_color_tex(flat_color(name))
        return top, top
    return top if top is not None else side, side if side is not None else top


def stair_slab_shape(name, props, rotation=0):
    """Occupancy in half-block cells [x, y, z], or None for other blocks."""
    cells = np.zeros((2, 2, 2), bool)
    if name.endswith('_slab'):
        slab = props.get('type', 'bottom')
        if slab == 'double':
            cells[:] = True
        else:
            cells[:, int(slab == 'top'), :] = True
        return cells
    if not name.endswith('_stairs'):
        return None

    x, z = np.indices((2, 2))
    sides = (z == 0, x == 1, z == 1, x == 0)
    facing = props.get('facing', 'north')
    facing_index = (FACINGS.index(facing) + rotation) % 4
    back = sides[facing_index]
    shape = props.get('shape', 'straight')
    if shape.startswith(('inner_', 'outer_')):
        side = sides[(facing_index + (1 if shape.endswith('_right') else -1)) % 4]
        back = back | side if shape.startswith('inner_') else back & side
    base = int(props.get('half') == 'top')
    cells[:, base, :] = True
    cells[:, 1 - base, :] = back
    return cells


class Sprites:
    def __init__(self, a, rotation=0, *, textured=True):
        self.a = a                      # half-width of a block in pixels; sprite is 2a x 2a
        self.rotation = rotation
        self.tx = Textures() if textured else None
        self.textured = textured
        self.cache = {}
        n = 2 * a
        yy, xx = np.mgrid[0:n, 0:n]
        self.px = np.stack([xx + 0.5, yy + 0.5], -1).reshape(-1, 2)

    # map a 16x16 texture onto a parallelogram O + u*E1 + v*E2
    def face(self, canvas, tex, O, E1, E2, shade, v0=0.0, v1=1.0, u0=0.0, u1=1.0):
        if tex is None:
            return
        M = np.array([[E1[0], E2[0]], [E1[1], E2[1]]], np.float64)
        inv = np.linalg.inv(M)
        uv = (self.px - np.array(O)) @ inv.T
        u, v = uv[:, 0], uv[:, 1]
        m = (u >= 0) & (u < 1) & (v >= 0) & (v < 1)
        tu = np.clip(((u0 + u[m] * (u1 - u0)) * 16).astype(int), 0, 15)
        tv = np.clip(((v0 + v[m] * (v1 - v0)) * 16).astype(int), 0, 15)
        col = tex[tv, tu].copy()
        col[:, :3] *= shade
        keep = col[:, 3] > 20
        idx = np.nonzero(m)[0][keep]
        flat = canvas.reshape(-1, 4)
        flat[idx] = col[keep]

    def cube(self, top, side_x, side_z, h=1.0, top_only=False, inset=0.0, alpha=255):
        a = self.a
        c = np.zeros((2 * a, 2 * a, 4), np.float32)
        dy = (1 - h) * a                 # lower the top for slabs / snow / water
        # top face (rhombus)
        O = (a, dy)
        E1, E2 = (a, a / 2), (-a, a / 2)
        if inset:
            O = (a, dy + inset * a)
            E1, E2 = (a * (1 - inset), a / 2 * (1 - inset)), (-a * (1 - inset), a / 2 * (1 - inset))
        if not top_only:
            self.face(c, side_x, (2 * a, a / 2 + dy), (-a, a / 2), (0, a * h), 0.80, 1 - h, 1)
            self.face(c, side_z, (0, a / 2 + dy), (a, a / 2), (0, a * h), 0.62, 1 - h, 1)
        self.face(c, top, O, E1, E2, 1.0)
        if alpha < 255:
            c[..., 3] = np.minimum(c[..., 3], alpha)
        return c

    def steps(self, cells, top, side):
        a = self.a
        canvas = np.zeros((2 * a, 2 * a, 4), np.float32)
        dx, dz, down = (a / 2, a / 4), (-a / 2, a / 4), (0, a / 2)

        def project(x, y, z):
            return (a + (x - z) * a, (1 - y + (x + z) / 2) * a)

        for i, j, k in sorted(zip(*np.nonzero(cells)), key=lambda p: (p[0] + p[2], p[1])):
            x, y, z = i / 2, (j + 1) / 2, k / 2
            if i == 1 or not cells[i + 1, j, k]:
                self.face(canvas, side, project(x + .5, y, z), dz, down,
                          .80, 1 - y, 1.5 - y, z, z + .5)
            if k == 1 or not cells[i, j, k + 1]:
                self.face(canvas, side, project(x, y, z + .5), dx, down,
                          .62, 1 - y, 1.5 - y, x, x + .5)
            if j == 1 or not cells[i, j + 1, k]:
                self.face(canvas, top, project(x, y, z), dx, dz, 1, z, z + .5, x, x + .5)
        return canvas

    def billboard(self, tex, scale=1.0, hang=False):
        a = self.a
        c = np.zeros((2 * a, 2 * a, 4), np.float32)
        if tex is None:
            return c
        s = max(2, int(round(a * 1.3 * scale)))
        im = Image.fromarray(tex.astype(np.uint8)).resize((s, s), Image.NEAREST)
        t = np.asarray(im).astype(np.float32)
        x0 = a - s // 2
        y0 = int(a * 0.25) if hang else int(1.5 * a - s)
        y0 = max(0, min(2 * a - s, y0))
        x0 = max(0, min(2 * a - s, x0))
        region = c[y0:y0 + s, x0:x0 + s]
        m = t[..., 3] > 20
        region[m] = t[m]
        return c

    def post(self, rgb_tex, width=0.28, h=1.0):
        a = self.a
        c = np.zeros((2 * a, 2 * a, 4), np.float32)
        col = rgb_tex[4:12, 4:12, :3].reshape(-1, 3).mean(0) if rgb_tex is not None else np.array([120, 90, 60])
        w = max(1, int(a * width * 2))
        x0 = a - w // 2
        y0 = int(a * 0.5 + (1 - h) * a)
        c[y0:int(1.5 * a) + 1, x0:x0 + w, :3] = col
        c[y0:int(1.5 * a) + 1, x0:x0 + w // 2 + 1, :3] = col * 0.85
        c[y0:int(1.5 * a) + 1, x0:x0 + w, 3] = 255
        return c

    def get(self, state):
        s = self.cache.get(state)
        if s is None:
            s = self._make(state)
            self.cache[state] = s
        return s

    def _make(self, state):
        T = self.tx
        name, p = parse(state)
        if name in ('air', 'cave_air', 'void_air', 'barrier', 'light', 'structure_void'):
            return None
        if not self.textured:
            texture = np.broadcast_to(np.array((*flat_color(state), 255), np.float32), (16, 16, 4))
            cells = stair_slab_shape(name, p, self.rotation)
            return self.steps(cells, texture, texture) if cells is not None else self.cube(texture, texture, texture)
        # liquids
        if name == 'water':
            t = T.get('water_still', WATER)
            falling = int(p.get('level', 0)) >= 8
            return self.cube(t, t, t, h=1.0 if falling else 0.88)
        if name == 'lava':
            t = T.get('lava_still')
            return self.cube(t, t, t, h=1.0 if int(p.get('level', 0)) >= 8 else 0.88)
        # flat ground covers
        if any(w in name for w in FLAT_WORDS):
            tint = (32, 128, 48) if name == 'lily_pad' else None
            t = T.first(name, name + '_stem', tint=tint)
            if t is None:
                t = solid_color_tex(flat_color(name))
            if name == 'wildflowers' or name == 'pink_petals':
                stem = T.get(name + '_stem', GRASS)
                if stem is not None:
                    t = np.where(t[..., 3:4] > 20, t, stem)
            return self.cube(t, None, None, h=0.06, top_only=True)
        if name == 'snow':
            t = T.get('snow')
            return self.cube(t, t, t, h=int(p.get('layers', 1)) / 8)
        # thin posts
        if any(w in name for w in THIN_WORDS):
            m = material(name) or [name.replace('iron_chain', 'iron_block')]
            t = T.first(*m) if m else None
            if name == 'iron_chain':
                t = T.get('iron_chain')
                return self.post(t, width=0.12) if p.get('axis', 'y') == 'y' else self.cube(None, None, None)
            return self.post(t, width=0.3 if name.endswith('_wall') else 0.16)
        if name in ('lantern', 'soul_lantern'):
            c = self.billboard(T.get(name), 0.7, hang=p.get('hanging') == 'true')
            return c
        # plants & hanging things
        if any(w in name for w in PLANT_WORDS):
            tint = None
            if name in ('short_grass', 'tall_grass', 'fern', 'large_fern', 'sugar_cane', 'vine', 'bush'):
                tint = FOLIAGE['oak'] if name == 'vine' else GRASS
            cands = [name]
            if name.startswith('tall_grass') or name in ('lilac', 'peony', 'rose_bush', 'sunflower', 'large_fern'):
                cands = [f'{name}_{"top" if p.get("half") == "upper" else "bottom"}', name + '_front']
            if name == 'pointed_dripstone':
                cands = [f'pointed_dripstone_down_{p.get("thickness", "tip")}']
            if name.startswith('cave_vines'):
                cands = ['cave_vines_lit' if p.get('berries') == 'true' else 'cave_vines',
                         'cave_vines_plant_lit' if p.get('berries') == 'true' else 'cave_vines_plant']
            if name == 'cocoa':
                cands = ['cocoa_stage2']
            t = T.first(*cands, tint=tint)
            if t is None:
                t = solid_color_tex(flat_color(name))
            hang = name in ('hanging_roots', 'pointed_dripstone', 'cave_vines', 'cave_vines_plant', 'spore_blossom', 'vine',
                            'glow_lichen')
            return self.billboard(t, 1.05, hang=hang)
        # leaves
        if name.endswith('_leaves'):
            wood = name[:-7]
            tint = FOLIAGE.get(wood)
            t = T.get(name, tint)
            return self.cube(t, t, t)
        # special full blocks
        if name == 'grass_block':
            top, side = cube_textures(T, name, p)
            return self.cube(top, side, side)
        if name == 'dirt_path':
            return self.cube(T.get('dirt_path_top'), T.get('dirt_path_side'), T.get('dirt_path_side'), h=15 / 16)
        if name in ('snow_block',):
            t = T.get('snow')
            return self.cube(t, t, t)
        if name == 'magma_block':
            t = T.get('magma')
            return self.cube(t, t, t)
        if name.endswith('_wood') or name.endswith('_hyphae'):
            base = name.replace('_wood', '_log').replace('_hyphae', '_stem')
            t = T.get(base)
            return self.cube(t, t, t)
        top, side = cube_textures(T, name, p)
        cells = stair_slab_shape(name, p, self.rotation)
        if cells is not None and not cells.all():
            return self.steps(cells, top, side)
        return self.cube(top, side, side)


def render(ids, palette, a=8, sky=True, rotation=0, shadow=True):
    """ids: int array [x, y, z] (y up). Returns a PIL RGBA image."""
    if rotation:
        ids = np.rot90(ids, rotation, axes=(0, 2))
    W, H, D = ids.shape
    sp = Sprites(a, rotation)
    passthru = np.array([parse(s)[0] in mc.INVISIBLE for s in palette])
    full = np.array([not any(w in s for w in PLANT_WORDS + FLAT_WORDS + THIN_WORDS + (
        'leaves', 'water', 'lava', 'slab', 'stairs', 'snow[', 'lantern', 'glass', 'dirt_path')) for s in palette]) & ~passthru
    nz = ~passthru[ids]
    fl = full[ids]
    hidden = np.zeros_like(nz)
    hidden[:-1, :-1, :-1] = fl[:-1, :-1, :-1] & fl[1:, :-1, :-1] & fl[:-1, 1:, :-1] & fl[:-1, :-1, 1:]
    X, Y, Z = np.nonzero(nz & ~hidden)
    order = np.lexsort((Y, X + Z))
    X, Y, Z = X[order], Y[order], Z[order]
    sx = (X - Z) * a - a + D * a
    sy = ((X + Z) * a) // 2 - (Y + 1) * a + H * a
    Wi = (W + D) * a + 2 * a
    Hi = ((W + D) * a) // 2 + H * a + 2 * a
    canvas = np.zeros((Hi, Wi, 4), np.float32)
    sprites = {}
    for x, y, z, px, py in zip(X, Y, Z, sx, sy):
        sid = ids[x, y, z]
        s = sprites.get(sid, False)
        if s is False:
            s = sp.get(palette[sid])
            if s is not None:
                m = s[..., 3] > 20
                s = (s, m) if m.any() else None
            sprites[sid] = s
        if s is None:
            continue
        spr, m = s
        region = canvas[py:py + 2 * a, px:px + 2 * a]
        if region.shape[:2] != m.shape:
            continue
        region[m] = spr[m]
    img = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), 'RGBA')
    bb = img.getbbox()
    if bb:
        pad = 4 * a
        img = img.crop((max(0, bb[0] - pad), max(0, bb[1] - pad), min(img.width, bb[2] + pad), min(img.height, bb[3] + pad)))
    if sky:
        bg = sky_gradient(img.size)
        bg.alpha_composite(img)
        img = bg
    return img


def _surface_points(sections, rotation):
    """Find exposed blocks using local and adjacent section occupancy."""
    palette = {'minecraft:air': 0}
    sections_by_key = {}
    for origin, ids, states in sections:
        mapping = np.array([0 if parse(state)[0] in mc.INVISIBLE else palette.setdefault(state, len(palette))
                            for state in states], np.int32)
        if not mapping.any() or not mapping[ids].any():
            continue
        x, y, z = origin
        w, _, d = ids.shape
        u, v = ((x, z), (-z - d, x), (-x - w, -z - d), (z, -x - w))[rotation]
        base = (u, y, v)
        sections_by_key[tuple(value >> 4 for value in base)] = (base, np.rot90(ids, rotation, (0, 2)), mapping)

    states = list(palette)
    non_full = PLANT_WORDS + FLAT_WORDS + THIN_WORDS + (
        'leaves', 'water', 'lava', 'slab', 'stairs', 'snow[', 'lantern', 'glass', 'dirt_path',
    )
    full = np.array([bool(index) and parse(state)[0] not in ('ice', 'slime_block', 'honey_block', 'cobweb')
                     and not any(word in state for word in non_full) for index, state in enumerate(states)])
    parts = []
    for key, (origin, ids, mapping) in sections_by_key.items():
        solids = full[mapping][ids]
        hidden = solids.copy()
        for axis in range(3):
            neighboring = np.roll(solids, -1, axis)
            next_key = tuple(value + (dim == axis) for dim, value in enumerate(key))
            after = sections_by_key.get(next_key)
            edge = tuple(-1 if dim == axis else slice(None) for dim in range(3))
            if after is None:
                neighboring[edge] = False
            else:
                _, adjacent, remap = after
                first = tuple(0 if dim == axis else slice(None) for dim in range(3))
                neighboring[edge] = full[remap][adjacent[first]]
            hidden &= neighboring
        coordinates = np.nonzero(~hidden & (mapping[ids] != 0))
        if coordinates[0].size:
            parts.append(np.column_stack([axis + start for axis, start in zip(coordinates, origin)]
                                         + [mapping[ids[coordinates]]]))
    points = np.concatenate(parts) if parts else np.empty((0, 4), np.int64)
    return points, states


def render_sparse(reader, bounds, max_px, rotation, style):
    """Project saved sparse geometry onto one bounded raster."""
    from worldview import composite_front

    points, palette = _surface_points(reader.sections(*bounds), rotation)
    w, h, d = (end - start + 1 for start, end in zip(bounds[:3], bounds[3:]))
    scale = max(2, min(16, int(max_px / max(w + d, h + (w + d) / 2))))
    if len(points):
        x, y, z, material_ids = points.T
        depth = x + z
        u, v = x - z, depth / 2 - y
        span = max(np.ptp(u), np.ptp(v)) + 10
        if scale * span > min(3000, 2 * max_px):
            scale = max_px / span
    sprite_size = max(1, round(2 * scale))
    try:
        sprites = Sprites(max(2, math.ceil(scale)), rotation, textured=style == 'textured')
    except (OSError, zipfile.BadZipFile):
        style = 'flat'
        sprites = Sprites(max(2, math.ceil(scale)), rotation, textured=False)
    try:
        if not len(points):
            blank = (max(1, min(max_px, (w + d) * int(scale))),
                     max(1, min(max_px, ((w + d) // 2 + h) * int(scale))))
            return sky_gradient(blank).convert('RGB'), style

        pad = math.ceil(4 * scale)
        px = np.floor((u - u.min()) * scale).astype(int) + pad
        py = np.floor((v - v.min()) * scale).astype(int) + pad
        width, height = int(px.max()) + sprite_size + pad, int(py.max()) + sprite_size + pad
        canvas = np.zeros((height, width, 4), np.float32)
        canvas[..., 3] = 1.0
        tiles = {}
        for index in np.lexsort((x, y, depth))[::-1]:
            left, top = px[index], py[index]
            patch = canvas[top:top + sprite_size, left:left + sprite_size]
            if not patch[..., 3].any():
                continue
            state = material_ids[index]
            if state not in tiles:
                rgba = sprites.get(palette[state]).copy()
                if rgba.shape[:2] != (sprite_size, sprite_size):
                    native = Image.fromarray(np.clip(rgba, 0, 255).astype(np.uint8))
                    rgba = np.asarray(native.resize((sprite_size, sprite_size), Image.Resampling.BOX),
                                      dtype=np.float32)
                rgba[..., 3] /= 255
                rgba[..., :3] *= rgba[..., 3:4]
                tiles[state] = rgba
            composite_front(patch, tiles[state])
        gradient = np.linspace((112, 165, 235), (214, 231, 248), height, dtype=np.float32)
        canvas[..., :3] += canvas[..., 3:4] * gradient[:, None, :]
        return Image.fromarray(np.clip(canvas[..., :3], 0, 255).astype(np.uint8)), style
    finally:
        if sprites.tx is not None:
            sprites.tx.z.close()


def sky_gradient(size, top=(112, 165, 235), bottom=(214, 231, 248)):
    w, h = size
    g = np.linspace(0, 1, h)[:, None, None]
    arr = np.array(top, np.float32) * (1 - g) + np.array(bottom, np.float32) * g
    arr = np.repeat(arr, w, axis=1)
    a = np.concatenate([arr, np.full((h, w, 1), 255, np.float32)], -1)
    return Image.fromarray(a.astype(np.uint8), 'RGBA')


def load_box(world_dir, x1, y1, z1, x2, y2, z2):
    wr = mc.WorldReader(world_dir)
    return wr.box(x1, y1, z1, x2, y2, z2)
