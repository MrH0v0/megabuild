"""v2 core: site constants, avenue profile, irregular terrace geometry, terrain builder.

Section (bottom -> top):
   rock island underside  ~1770
   outer town         1908   band r 94..110  (rampart at r 112)
   second terrace     1920   band r 74..94
   third terrace      1932   band r 54..74
   citadel shelf      1944   band r 40..54
   crown platform     1956   rectangle x +-40, z -172..-92 (the arch + palace stand here)
Ceiling is y=2031, so ~75 blocks of architecture above the crown.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cc import *          # noqa: F401,F403  (Builder, palette, mc, ...)
from cc import Builder, mc

CX, CZ = 0, -130
Y_ISLAND = 1770
Y_TOWN = 1908
Y_CROWN = 1956
PLAT_HALF_X = 40
PLAT_Z0, PLAT_Z1 = -172, -92          # platform north / south edges
PLAT_CZ = (PLAT_Z0 + PLAT_Z1) // 2    # -132

LEVELS = [(110, 1908), (94, 1920), (74, 1932), (54, 1944)]

# avenue: south axis, distance d from centre -> walking height
_PROFILE = [(110, 1908), (102, 1908), (88, 1922), (82, 1922), (68, 1936),
            (62, 1936), (48, 1950), (42, 1956), (0, 1956)]


def prof(d):
    """Walking height of the main avenue at distance d from the centre."""
    if d >= _PROFILE[0][0]:
        return _PROFILE[0][1]
    for (d0, y0), (d1, y1) in zip(_PROFILE, _PROFILE[1:]):
        if d1 <= d <= d0:
            if d0 == d1 or y0 == y1:
                return y0
            t = (d0 - d) / float(d0 - d1)
            return int(round(y0 + (y1 - y0) * t))
    return 1956


def terrace_floor(x, z):
    d = math.hypot(x - CX, z - CZ)
    for R, f in LEVELS:
        if d <= R:
            return f
    return Y_TOWN


def in_platform(x, z, grow=0):
    dx = abs(x - CX)
    dz = abs(z - PLAT_CZ)
    hx, hz = PLAT_HALF_X + grow, (PLAT_Z1 - PLAT_Z0) // 2 + grow
    if dx > hx or dz > hz:
        return False
    if dx > hx - 12 and dz > hz - 12 and (dx - (hx - 12)) + (dz - (hz - 12)) > 14:
        return False
    return True


def irregular_radius(theta, R, phase=0.0, amp=5.0):
    return R + amp * (0.62 * math.sin(3 * theta + phase)
                      + 0.28 * math.sin(5 * theta + 1.7 * phase)
                      + 0.14 * math.sin(9 * theta - 2.3 * phase))


def inside(x, z, R, phase=0.0, amp=5.0):
    dx, dz = x - CX, z - CZ
    r = math.hypot(dx, dz)
    if r > R + amp + 2:
        return False
    return r <= irregular_radius(math.atan2(dz, dx), R, phase, amp)


def rows_spans(pred, xtreme, z_from, z_to):
    """Yield (z, xa, xb) runs where pred(x, z) is true."""
    for z in range(z_from, z_to + 1):
        run = None
        for x in range(-xtreme, xtreme + 1):
            ok = pred(x, z)
            if ok and run is None:
                run = x
            elif not ok and run is not None:
                yield z, run, x - 1
                run = None
        if run is not None:
            yield z, run, xtreme


def plate(b, pred, y1, y2, top_block, body_block=None, xtreme=None):
    """Fill a level: body from y1..y2-1 and a surface layer at y2."""
    if xtreme is None:
        xtreme = 125
    body = body_block or Q
    for z, xa, xb in rows_spans(pred, xtreme, CZ - xtreme, CZ + xtreme):
        if y2 > y1:
            b.f(xa, y1, z, xb, y2 - 1, z, body)
        b.f(xa, y2, z, xb, y2, z, top_block)


def rock_of(y, x, z):
    band = int((y + 3 * math.sin(x * 0.07) + 2 * math.sin(z * 0.05)) / 4) % 5
    if y > 1895:
        return [CA, 'andesite', 'stone', TU, CA][band]
    if y > 1850:
        return [ST, AN, TU, 'andesite', ST][band]
    return [DS, TU, 'deepslate_tiles', ST, DS][band]