"""Voxel world buffer + Anvil writer + noise helpers."""
import math, os, sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'mcp_minecraft'))
import nbt  # noqa: E402
from nbt import Compound, List, Int, Long, Byte, String, LongArray, TAG_COMPOUND, TAG_STRING

DATA_VERSION = 4790  # 26.1.2 chunk format; 26.3 upgrades it on load

AIR = 0


def norm(s):
    if ':' not in s.split('[')[0]:
        s = 'minecraft:' + s
    return s


def package_world(world, out):
    world, out = Path(world).resolve(), Path(out).resolve()
    if not (world / 'level.dat').is_file():
        raise ValueError('The generated world has no level.dat')
    if out.is_relative_to(world):
        raise ValueError('The output archive must be outside the generated world')
    out.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=out.parent, prefix='.map-', suffix='.zip', delete=False) as staged:
        path = Path(staged.name)
    try:
        with ZipFile(path, 'w', ZIP_DEFLATED, compresslevel=9) as bundle:
            for entry in sorted(world.rglob('*')):
                if entry.is_file() and entry.name != 'session.lock':
                    bundle.write(entry, 'sky-gardens/' + entry.relative_to(world).as_posix())
        with ZipFile(path) as bundle:
            if error := bundle.testzip():
                raise ValueError(f'Could not verify the generated archive entry {error}')
        path.replace(out)
    finally:
        path.unlink(missing_ok=True)


class World:
    def __init__(self, x0, z0, w, ymin, h):
        self.x0, self.z0, self.w, self.ymin, self.h = x0, z0, w, ymin, h
        self.a = np.zeros((w, h, w), np.uint16)          # [x, y, z]
        self.palette = ['minecraft:air']
        self.ids = {'minecraft:air': 0}
        self.biome_cols = None                           # [w//4, w//4] ints into biome list
        self.biomes = ['minecraft:the_void']
        self.fluid_ticks = []

    # ---- palette ----
    def bid(self, s):
        s = norm(s)
        i = self.ids.get(s)
        if i is None:
            i = len(self.palette)
            self.palette.append(s)
            self.ids[s] = i
        return i

    def name(self, i):
        return self.palette[i]

    # ---- coords ----
    def inb(self, x, y, z):
        return (0 <= x - self.x0 < self.w and 0 <= z - self.z0 < self.w and 0 <= y - self.ymin < self.h)

    def set(self, x, y, z, s, only_air=False):
        x, y, z = int(round(x)), int(round(y)), int(round(z))
        if not self.inb(x, y, z):
            return
        ix, iy, iz = x - self.x0, y - self.ymin, z - self.z0
        if only_air and self.a[ix, iy, iz] != 0:
            return
        self.a[ix, iy, iz] = self.bid(s) if isinstance(s, str) else s

    def get(self, x, y, z):
        if not self.inb(x, y, z):
            return 0
        return int(self.a[x - self.x0, y - self.ymin, z - self.z0])

    def getn(self, x, y, z):
        return self.palette[self.get(x, y, z)]

    def is_air(self, x, y, z):
        return self.get(x, y, z) == 0

    def top(self, x, z, below=None):
        """Highest non-air y in column (or None)."""
        if not (0 <= x - self.x0 < self.w and 0 <= z - self.z0 < self.w):
            return None
        col = self.a[x - self.x0, :, z - self.z0]
        if below is not None:
            col = col[:max(0, below - self.ymin)]
        nz = np.nonzero(col)[0]
        if len(nz) == 0:
            return None
        return int(nz[-1]) + self.ymin

    # ---- writing ----
    def save_regions(self, region_dir):
        if self.w <= 0 or self.x0 % 16 or self.z0 % 16 or self.w % 16:
            raise ValueError('Region output requires chunk-aligned X/Z origins and width')
        os.makedirs(region_dir, exist_ok=True)
        cx0, cz0 = self.x0 // 16, self.z0 // 16
        n = self.w // 16
        regions = {}
        for cxi in range(n):
            for czi in range(n):
                cx, cz = cx0 + cxi, cz0 + czi
                raw = self._chunk_nbt(cx, cz)
                regions.setdefault((cx >> 5, cz >> 5), {})[(cx & 31, cz & 31)] = raw
        for (rx, rz), chunks in regions.items():
            nbt.write_region(os.path.join(region_dir, f'r.{rx}.{rz}.mca'), chunks)
        return len(regions)

    def _chunk_nbt(self, cx, cz):
        ox, oz = cx * 16 - self.x0, cz * 16 - self.z0
        sub = self.a[ox:ox + 16, :, oz:oz + 16]  # [x, y, z]
        sections = List(TAG_COMPOUND)
        for sy in range(-4, 20):
            y0 = sy * 16 - self.ymin
            if 0 <= y0 and y0 + 16 <= self.h:
                blk = sub[:, y0:y0 + 16, :]
            else:
                blk = np.zeros((16, 16, 16), np.uint16)
            # index order y, z, x
            flat = np.ascontiguousarray(blk.transpose(1, 2, 0)).reshape(-1)
            uniq, inv = np.unique(flat, return_inverse=True)
            pal = List(TAG_COMPOUND, [self._state_nbt(self.palette[u]) for u in uniq])
            bs = Compound(palette=pal)
            if len(uniq) > 1:
                bits = max(4, int(math.ceil(math.log2(len(uniq)))))
                bs['data'] = LongArray(pack(inv, bits))
            # biomes 4x4x4
            bsec = self._biome_section(cx, cz)
            sections.append(Compound(Y=Byte(sy), block_states=bs, biomes=bsec))
        ticks = List(TAG_COMPOUND)
        for (fx, fy, fz, fl) in self.fluid_ticks:
            if fx >> 4 == cx and fz >> 4 == cz:
                ticks.append(Compound(i=String(fl), x=Int(fx), y=Int(fy), z=Int(fz), t=Int(1), p=Int(0)))
        c = Compound(
            DataVersion=Int(DATA_VERSION),
            xPos=Int(cx), yPos=Int(-4), zPos=Int(cz),
            Status=String('minecraft:full'),
            LastUpdate=Long(0), InhabitedTime=Long(0),
            isLightOn=Byte(0),
            sections=sections,
            block_entities=List(TAG_COMPOUND),
            block_ticks=List(TAG_COMPOUND),
            fluid_ticks=ticks,
            PostProcessing=List(9, [List(0) for _ in range(24)]),
            structures=Compound(References=Compound(), starts=Compound()),
        )
        return nbt.dumps(c)

    def _biome_section(self, cx, cz):
        if self.biome_cols is None:
            return Compound(palette=List(TAG_STRING, [String(self.biomes[0])]))
        bx0, bz0 = (cx * 16 - self.x0) // 4, (cz * 16 - self.z0) // 4
        cols = self.biome_cols[bx0:bx0 + 4, bz0:bz0 + 4]  # [x, z]
        uniq, inv = np.unique(cols, return_inverse=True)
        inv = inv.reshape(4, 4)
        pal = List(TAG_STRING, [String(self.biomes[u]) for u in uniq])
        out = Compound(palette=pal)
        if len(uniq) > 1:
            bits = int(math.ceil(math.log2(len(uniq))))
            # index order y, z, x  (same for every y layer)
            idx = np.tile(inv.T.reshape(-1), 4)
            out['data'] = LongArray(pack(idx, bits))
        return out

    _state_cache = {}

    def _state_nbt(self, s):
        c = self._state_cache.get(s)
        if c is None:
            if '[' in s:
                name, props = s[:-1].split('[', 1)
                p = Compound()
                for kv in props.split(','):
                    k, v = kv.split('=')
                    p[k.strip()] = String(v.strip())
                c = Compound(Name=String(name), Properties=p)
            else:
                c = Compound(Name=String(s))
            self._state_cache[s] = c
        return c


def pack(values, bits):
    vpl = 64 // bits
    v = np.asarray(values, np.uint64)
    n = (len(v) + vpl - 1) // vpl
    pad = np.zeros(n * vpl, np.uint64)
    pad[:len(v)] = v
    pad = pad.reshape(n, vpl)
    shifts = (np.arange(vpl, dtype=np.uint64) * np.uint64(bits))
    longs = np.bitwise_or.reduce(pad << shifts, axis=1)
    return [int(x) for x in longs.view(np.int64)]


# ---------------- noise ----------------
class Perlin:
    def __init__(self, seed):
        rng = np.random.RandomState(seed)
        p = rng.permutation(256)
        self.p = np.concatenate([p, p]).astype(np.int64)
        ang = rng.rand(256) * 2 * np.pi
        self.gx, self.gy = np.cos(ang), np.sin(ang)

    def __call__(self, x, y):
        x = np.asarray(x, float); y = np.asarray(y, float)
        xi = np.floor(x).astype(np.int64); yi = np.floor(y).astype(np.int64)
        xf = x - xi; yf = y - yi
        xi &= 255; yi &= 255
        p = self.p
        def g(ix, iy, dx, dy):
            h = p[p[ix] + iy]
            return self.gx[h] * dx + self.gy[h] * dy
        u = xf * xf * xf * (xf * (xf * 6 - 15) + 10)
        v = yf * yf * yf * (yf * (yf * 6 - 15) + 10)
        n00 = g(xi, yi, xf, yf); n10 = g(xi + 1, yi, xf - 1, yf)
        n01 = g(xi, yi + 1, xf, yf - 1); n11 = g(xi + 1, yi + 1, xf - 1, yf - 1)
        a = n00 + u * (n10 - n00); b = n01 + u * (n11 - n01)
        return (a + v * (b - a)) * 1.414


def fbm(noise, x, y, oct=4, lac=2.0, gain=0.5):
    s = 0.0; amp = 1.0; f = 1.0; norm_ = 0.0
    for i in range(oct):
        s = s + amp * noise(x * f + i * 17.3, y * f - i * 31.7)
        norm_ += amp; amp *= gain; f *= lac
    return s / norm_
