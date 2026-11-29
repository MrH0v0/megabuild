"""v3 core — mountain city at the scale of the new reference sheets.

Section (target, per sheets): width ~660, total height ~260, crown platform 1951, top 2031.
Layers L1..L5 are quantised 18-block terraces cut into a continuous mountain, not discs.
"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cc import *          # noqa: F401,F403
from cc import Builder, mc

CX, CZ = 0, -500
Y_B = 1771            # mountain foot
Y_C = 1951            # crown platform
Y_T = 2031            # ceiling
R0 = 330.0            # mean radius
TIER_H = 18
N_TIER = 10


def radius_of(theta):
    return R0 * (1.0 + 0.09 * math.sin(3 * theta + 0.7)
                 + 0.045 * math.sin(5 * theta + 2.1)
                 + 0.03 * math.sin(9 * theta - 1.3))


def tier_of(x, z):
    dx, dz = x - CX, z - CZ
    r = math.hypot(dx, dz)
    th = math.atan2(dz, dx)
    R = radius_of(th)
    if r > R + 2:
        return -1
    t = min(1.0, r / R)
    if r < 0.36 * R:
        return N_TIER
    h = 180.0 * (1.0 - t ** 1.65) ** 0.85
    h += 4.0 * math.sin(5 * th + 1.3) * min(1.0, (1 - t) * 3)
    h = max(0.0, min(h, 180.0))
    return int(round(h / TIER_H))


def y_of_tier(k):
    return Y_B + k * TIER_H


def rows_of(mask, xs, zs):
    """Yield (z, xa, xb) runs of a boolean 2-D mask indexed [ix, iz]."""
    for iz in range(mask.shape[1]):
        run = None
        for ix in range(mask.shape[0]):
            if mask[ix, iz]:
                if run is None:
                    run = ix
            elif run is not None:
                yield zs[iz], xs[run], xs[ix - 1]
                run = None
        if run is not None:
            yield zs[iz], xs[run], xs[-1]


def tier_maps():
    span = int(R0 * 1.25) + 8
    xs = np.arange(CX - span, CX + span + 1, dtype=np.int32)
    zs = np.arange(CZ - span, CZ + span + 1, dtype=np.int32)
    t = np.full((len(xs), len(zs)), -1, dtype=np.int16)
    for ix, x in enumerate(xs):
        for iz, z in enumerate(zs):
            t[ix, iz] = tier_of(x, z)
    return xs, zs, t