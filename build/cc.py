"""Core for '蓝穹阶梯圣城' — white-marble, blue-dome, terraced holy city on a sky island.

World facts (probed):
  built area available: y from 1846 up to 2031 (2031 is the last valid block y).
  the lab world is empty void; the only existing blocks are the tiny spawn platform at 0..17 / y2029..2031.

Design axis (world coords):
  centre (CX, CZ) = (0, -120);  main processional avenue runs south (+Z) toward the spawn platform.
  tiers, bottom to top: outer town 1930 / T3 1940 / T2 1950 / T1 1960 / summit 1970.
  the Great Arch stands on the summit and reaches y=2031.
"""
import math
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('MC_SERVER_DIR', os.path.join(ROOT, 'mcserver', 'lab', 'server'))
sys.path.insert(0, os.path.join(ROOT, 'mcp_minecraft'))
import mc  # noqa: E402

# ------------------------------------------------------------------ design constants
CX, CZ = 0, -120
Y_OUT = 1930            # outer town floor (plateau top)
TIERS = [(34, 1970), (50, 1960), (66, 1950), (84, 1940), (96, 1930)]   # (radius, floor)
R_WALL = 100            # outer city wall centre-line
Y_MAX = 2031
ISLAND_BOTTOM = 1848

# ------------------------------------------------------------------ palette
Q = 'quartz_block'
QS = 'smooth_quartz'
QC = 'chiseled_quartz_block'
QP = 'quartz_pillar'
QW = 'white_concrete'
SB = 'stone_bricks'
SC = 'chiseled_stone_bricks'
ST = 'stone'
AN = 'andesite'
PA = 'polished_andesite'
TU = 'tuff'
DS = 'deepslate'
DT = 'deepslate_tiles'
DR = 'dripstone_block'
CA = 'calcite'
GR = 'grass_block'
MO = 'moss_block'
GO = 'gold_block'
LP = 'lapis_block'
BC = 'blue_concrete'
BW = 'blue_wool'
BG = 'blue_stained_glass'
LG = 'light_blue_stained_glass'
GL = 'glowstone'
LA = 'lantern'
LTH = 'lantern[hanging=true]'
END = 'end_rod'
DK = 'dark_oak_leaves'
OL = 'oak_leaves'
AZ = 'azalea_leaves'
CF = 'cornflower'
WA = 'water'
IR = 'iron_bars'
SBS = 'stone_brick_slab'
QSL = 'quartz_slab'
QST = 'quartz_stairs'
SST = 'stone_brick_stairs'
PAST = 'polished_andesite_stairs'


# ------------------------------------------------------------------ command collector
class Builder:
    def __init__(self):
        self.cmds = []
        self.block_count = 0

    # ---- primitives (auto-split at the /fill limit of 32768 blocks)
    def f(self, x1, y1, z1, x2, y2, z2, block):
        x1, x2 = sorted((int(x1), int(x2)))
        y1, y2 = sorted((int(y1), int(y2)))
        z1, z2 = sorted((int(z1), int(z2)))
        if x2 < x1 or y2 < y1 or z2 < z1:
            return
        if y1 < -2032 or y2 > Y_MAX:
            y2 = min(y2, Y_MAX)
            y1 = max(y1, -2032)
        nx, ny, nz = x2 - x1 + 1, y2 - y1 + 1, z2 - z1 + 1
        total = nx * ny * nz
        if total <= 0:
            return
        if total <= 32768:
            self.cmds.append(f'fill {x1} {y1} {z1} {x2} {y2} {z2} {block}')
            self.block_count += total
            return
        # split along the largest axis, recursively
        if nx >= ny and nx >= nz:
            mid = (x1 + x2) // 2
            self.f(x1, y1, z1, mid, y2, z2, block)
            self.f(mid + 1, y1, z1, x2, y2, z2, block)
        elif ny >= nz:
            mid = (y1 + y2) // 2
            self.f(x1, y1, z1, x2, mid, z2, block)
            self.f(x1, mid + 1, z1, x2, y2, z2, block)
        else:
            mid = (z1 + z2) // 2
            self.f(x1, y1, z1, x2, y2, mid, block)
            self.f(x1, y1, mid + 1, x2, y2, z2, block)

    def s(self, x, y, z, block):
        self.cmds.append(f'setblock {int(x)} {int(y)} {int(z)} {block}')
        self.block_count += 1

    # ---- horizontal plates
    def disc(self, cx, cz, r, y1, y2, block, hollow_r=None):
        rr = int(math.ceil(r))
        for dz in range(-rr, rr + 1):
            z = cz + dz
            half = math.sqrt(max(0.0, r * r - dz * dz))
            xi = int(math.floor(half))
            if hollow_r is None:
                if xi >= 0:
                    self.f(cx - xi, y1, z, cx + xi, y2, z, block)
            else:
                h2 = math.sqrt(max(0.0, hollow_r * hollow_r - dz * dz))
                hi = int(math.floor(h2))
                if xi >= 0:
                    self.f(cx - xi, y1, z, cx - hi - 1, y2, z, block)
                    self.f(cx + hi + 1, y1, z, cx + xi, y2, z, block)

    def ring(self, cx, cz, r_out, r_in, y1, y2, block):
        self.disc(cx, cz, r_out, y1, y2, block, hollow_r=r_in)

    def cyl(self, cx, cz, r, y1, y2, block):
        self.disc(cx, cz, r, y1, y2, block)

    # ---- vertical shells
    def wall_ring(self, cx, cz, r_out, r_in, y1, y2, block):
        """Thick cylindrical wall (annulus extruded in y)."""
        self.ring(cx, cz, r_out, r_in, y1, y2, block)

    def dome(self, cx, cz, y0, r, block, thick=1, squash=1.0, ribs=0, rib_block=None,
             rib_phase=0.0, base_ring=None, base_ring_block=None):
        """Solid smooth hemisphere (squashed), optional gold ribs following the surface.
        Returns the y of the apex."""
        n = int(round(r * squash))
        apex = y0
        for h in range(0, n + 1):
            yy = h / squash
            if yy > r:
                break
            rad = math.sqrt(max(0.0, r * r - yy * yy))
            y = y0 + h
            apex = y
            if rad < 0.6:
                self.s(cx, y, cz, block)
            else:
                self.disc(cx, cz, rad, y, y, block)
            if ribs and rib_block:
                for k in range(ribs):
                    a = 2 * math.pi * k / ribs + rib_phase
                    rr = max(0.0, rad - 0.6)
                    self.s(cx + int(round(rr * math.cos(a))), y, cz + int(round(rr * math.sin(a))), rib_block)
        if base_ring and base_ring_block:
            self.ring(cx, cz, r + 1, r - 1, y0, y0, base_ring_block)
        return apex

    def cone(self, cx, cz, y0, y1, r0, r1, block, hollow=0):
        """Tapered solid from radius r0 at y0 to r1 at y1 (spires, roofs)."""
        y0, y1 = int(y0), int(y1)
        if y1 < y0:
            return
        for y in range(y0, y1 + 1):
            t = (y - y0) / max(1, (y1 - y0))
            r = r0 + (r1 - r0) * t
            if r < 0.6:
                self.s(cx, y, cz, block)
            else:
                self.disc(cx, cz, r, y, y, block, hollow_r=(r - hollow) if hollow else None)

    def column(self, x, z, y1, y2, block):
        self.f(x, y1, z, x, y2, z, block)

    def strut(self, x1, z1, x2, z2, y1, y2, block):
        """Axis-aligned beam."""
        if abs(x2 - x1) >= abs(z2 - z1):
            z = min(z1, z2)
            self.f(x1, y1, z, x2, y2, z, block)
        else:
            x = min(x1, x2)
            self.f(x, y1, z1, x, y2, z2, block)

    # ---- execution
    def flush(self, x1, z1, x2, z2, label=''):
        t0 = time.time()
        ok_prefix = ('changed the block', 'successfully filled', 'no blocks were filled',
                     'could not set the block')   # 26.3 says this when the block is already the target one
        todo = list(self.cmds)
        bad = []
        with mc.loaded_area((x1, z1, x2, z2)):
            for attempt in range(3):
                res = mc.cmds(todo)
                bad = [(c, o) for c, o in res if o and not o.lower().startswith(ok_prefix)]
                if not bad:
                    break
                # a chunk can accept reads a moment before it accepts writes: retry the failures
                todo = [c for c, _ in bad]
                time.sleep(0.6)
        dt = time.time() - t0
        print(f'[{label}] commands={len(self.cmds)} blocks={self.block_count} {dt:.1f}s errors={len(bad)}')
        for c, o in bad[:8]:
            print('   ERR', c, '->', o)
        self.cmds = []
        self.block_count = 0
        return len(bad)


# ------------------------------------------------------------------ shape helpers
def wob(angle, amp=1.0, seed=0.0):
    """Smooth pseudo-noise around a circle (deterministic)."""
    return amp * (0.55 * math.sin(3 * angle + seed) + 0.30 * math.sin(7 * angle + 2.1 * seed)
                  + 0.15 * math.sin(13 * angle + 3.7 * seed))


def terrace_floor(d):
    """Floor height of the terrace ring that contains distance d."""
    if d <= 34:
        return 1970
    if d <= 50:
        return 1960
    if d <= 66:
        return 1950
    if d <= 84:
        return 1940
    return 1930


def prof(d):
    """Walking surface of a radial avenue: 10-step flights + flat landings on each terrace."""
    if d <= 34:
        return 1970
    if d <= 44:
        return 1970 - (d - 34)
    if d <= 50:
        return 1960
    if d <= 60:
        return 1960 - (d - 50)
    if d <= 66:
        return 1950
    if d <= 76:
        return 1950 - (d - 66)
    if d <= 84:
        return 1940
    if d <= 94:
        return 1940 - (d - 84)
    return 1930


def stone_of(y, z, x):
    """Layered rock: pale upper rock, dark deep rock, with strata bands."""
    band = int((y + int(4 * math.sin(x * 0.05) + 3 * math.sin(z * 0.04))) / 5) % 6
    if y >= 1912:
        return [CA, 'andesite', 'tuff', CA, 'stone', 'polished_tuff' if False else TU][band]
    if y >= 1885:
        return [ST, AN, TU, ST, DS, AN][band]
    return [DS, 'tuff', DT, DS, ST, TU][band]


def save_report(name):
    print(f'== {name} done ==')