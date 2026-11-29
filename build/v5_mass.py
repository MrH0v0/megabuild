"""v5 stage A — the massif: seven steep terraces cut as a shell, cantilevered platforms
on open arcades, rock base and skirt. Numbers come from the front elevation:
width 640, height 340 (1690..2030), terrace risers 40, arch span 0.25 W.

Run:  python build/v5_mass.py [shell|plazas|all]
"""
import math
import sys

from cc import Builder, Q, QS, QC, QP, QW, SB, SC, ST, AN, PA, TU, DS, DT, CA, GR, MO, QSL

CX, CZ = 0, -1800
Y_FOOT = 1660
BASE_TOP = 1764
TOP = 2031

# (outer radius, platform floor) — five deep terraces, each deeper than it is tall
BANDS = [
    (320, 1764),
    (252, 1798),
    (192, 1830),
    (138, 1860),
    (92, 1888),
]
CORE_R = 92
CORE_TOP = 1956
OVERHANG = 11            # platform projection beyond the rock face
SLAB = 4                 # platform slab thickness


def wob(theta, r0, amp=0.012):
    """Low-frequency plan irregularity so the terraces are not perfect circles."""
    return r0 * (1.0 + amp * math.sin(3 * theta + 0.4) + 0.6 * amp * math.sin(7 * theta + 1.7))


def band_of(x, z):
    dx, dz = x - CX, z - CZ
    r = math.hypot(dx, dz)
    th = math.atan2(dz, dx)
    for k in range(len(BANDS) - 1, -1, -1):
        if r <= wob(th, BANDS[k][0]):
            return k
    return -1


def rows():
    """Yield (z, k, x1, x2) runs of each terrace plateau, one band at a time."""
    span = int(BANDS[0][0] * 1.1) + 2
    for z in range(CZ - span, CZ + span + 1):
        run_k, run_x = None, None
        for x in range(CX - span, CX + span + 1):
            k = band_of(x, z)
            if k != run_k:
                if run_k is not None and run_k >= 0:
                    yield z, run_k, run_x, x - 1
                run_k, run_x = k, x
        if run_k is not None and run_k >= 0:
            yield z, run_k, run_x, CX + span


def shell():
    b = Builder()
    # base plate + rocky skirt, so the massif does not float on the void plane
    for i, (rr, y) in enumerate(((320, Y_FOOT), (300, Y_FOOT - 22), (272, Y_FOOT - 44), (236, Y_FOOT - 62))):
        b.disc(CX, CZ, rr, y, y + 5, ST if i else DS)
    for z, k, x1, x2 in rows():
        floor = BANDS[k][1]
        block = CA if k >= 4 else (ST if k >= 2 else DS)
        below = BANDS[k - 1][1] - 4 if k else Y_FOOT
        b.f(x1, min(below, floor - 44), z, x2, floor - 1, z, block)    # solid band, no hollow rim
        b.f(x1, floor, z, x2, floor, z, QS if k >= 2 else GR)
    # core column under the citadel platform
    b.disc(CX, CZ, CORE_R, CORE_TOP - 70, CORE_TOP, CA)
    b.disc(CX, CZ, CORE_R, CORE_TOP, CORE_TOP, QS)
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 shell')
    print('v5 shell done')


def arch_wall(b, radius, y_low, y_top, thick=12, period=14, open_w=8, depth=8):
    """A thick arcaded retaining wall: solid wall first, then the arches are cut out of it."""
    b.ring(CX, CZ, radius + thick, radius - 2, y_low, y_top, Q)
    n = int(2 * math.pi * (radius + 2))
    for i in range(n):
        phase = i % period
        th = 2 * math.pi * i / n
        if phase < open_w:
            for off in range(depth):
                r = radius + thick - off
                x = int(round(CX + r * math.cos(th)))
                z = int(round(CZ + r * math.sin(th)))
                b.f(x, y_low + 1, z, x + 1, y_top - 9, z + 1, 'air')   # 2x2 footprint: diagonals stay open
                b.f(x, y_top - 8, z, x + 1, y_top - 8, z + 1, QC)
        if i % 30 < 3:                                                   # buttress every 30 blocks
            for off in (9, 10):
                r = radius + off
                x = int(round(CX + r * math.cos(th)))
                z = int(round(CZ + r * math.sin(th)))
                b.f(x, y_low, z, x, y_top + 1, z, QP)


def platforms():
    """Terrace edge = thick arcaded retaining wall carrying a cantilevered platform slab."""
    b = Builder()
    for k in range(len(BANDS)):
        R, floor = BANDS[k]
        y_low = Y_FOOT if k == 0 else BANDS[k - 1][1]
        b.ring(CX, CZ, R + 12, R - 12, y_low + 1, floor - 1, 'air')      # clear the old edge
        arch_wall(b, R, y_low, floor - 4)
        b.ring(CX, CZ, R + 9, R - 8, floor - 3, floor, QS)               # slab + cornice
        b.ring(CX, CZ, R + 10, R + 8, floor, floor, QC)                  # outer lip
        if k < 2:
            b.ring(CX, CZ, R - 12, R - 60, floor, floor, GR)             # greenery on the skirt
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 platforms')
    print('v5 platforms done')


def reset():
    """Wipe the whole new site so a re-proportioned massif starts from void."""
    b = Builder()
    span = int(BANDS[0][0] * 1.06)
    for z in range(CZ - span, CZ + span + 1):
        dz = z - CZ
        half = int(math.sqrt(max(0.0, span * span - dz * dz)))
        b.f(CX - half, Y_FOOT - 80, z, CX + half, TOP, z, 'air')
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 reset')
    print('v5 reset done')


def scour():
    """Clear every terrace ring right up to the ceiling, sparing the portal footprint."""
    b = Builder()
    for z, k, x1, x2 in rows():
        if k >= 4:
            continue
        floor = BANDS[k][1]
        if x1 < 112 and x2 > -112 and -1852 < z < -1668:
            continue                                  # keep the portal and its towers
        b.f(x1, floor + 1, z, x2, TOP, z, 'air')
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 scour')
    print('v5 scour done')


def plan_half(z):
    """Half-width: circular to the south, wedge tapering to a prow at the north."""
    dz = z - CZ
    circ = math.sqrt(max(0.0, BANDS[0][0] ** 2 - dz * dz))
    if dz >= 0:
        return circ
    wedge = BANDS[0][0] - abs(dz) * (240.0 / 220.0)
    return min(circ, max(0.0, wedge))


def plan():
    """Clip the massif to the asymmetric footprint so the plan stops being concentric."""
    b = Builder()
    for z in range(CZ - BANDS[0][0], CZ + BANDS[0][0] + 1):
        lim = int(plan_half(z))
        if lim >= BANDS[0][0] - 1:
            continue
        b.f(CX - BANDS[0][0], Y_FOOT - 40, z, CX - lim - 1, TOP, z, 'air')
        b.f(CX + lim + 1, Y_FOOT - 40, z, CX + BANDS[0][0], TOP, z, 'air')
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 plan clip')
    print('v5 plan clip done')


def galleries():
    """Hollow a walkway behind each arcade so the openings read as real structure."""
    b = Builder()
    for k in range(len(BANDS)):
        R, floor = BANDS[k]
        b.ring(CX, CZ, R + 3, R - 16, floor - 18, floor - 6, 'air')   # through the wall's inner face
        b.ring(CX, CZ, R - 16, R - 18, floor - 18, floor - 6, Q)
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 galleries')
    print('v5 galleries done')


PHASES = {'reset': reset, 'shell': shell, 'platforms': platforms, 'scour': scour,
          'plan': plan, 'galleries': galleries}

if __name__ == '__main__':
    for name in sys.argv[1:] or ['shell']:
        PHASES[name]()
