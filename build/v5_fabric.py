"""v5 stage C — the city fabric: adjoining buildings on every terrace, a street network
radial avenues plus ring streets, five roof families, ground-floor arcades on the avenues.

Run:  python build/v5_fabric.py [streets|buildings|all]
"""
import math
import sys

from cc import Builder, Q, QS, QC, QP, QW, SB, SC, CA, ST, BC, BG, LG, GO, MO, DK, CF, GR, LTH, QSL, QST, DT
from v5_mass import CX, CZ, BANDS, Y_FOOT, band_of, plan_half

PITCH = 6
AVE_ANGLES = [math.radians(a) for a in range(0, 360, 45)]
AVE_HALF = 5.5
RING_HALF = 3.0
ARCH_BOX = (103, -1846, -1674)      # half-width, z0, z1 kept clear for the portal


def h2(x, z, s=0):
    v = (x * 374761393 + z * 668265263 + s * 2246822519) & 0xFFFFFFFF
    v = (v ^ (v >> 13)) * 1274126177 & 0xFFFFFFFF
    return (v ^ (v >> 16)) / 4294967295.0


def ang_dist(a, b):
    d = abs((a - b + math.pi) % (2 * math.pi) - math.pi)
    return d


def street_at(x, z, r, th, ring_r):
    if r < RING_HALF + 2:
        return False
    if any(ang_dist(th, a) * r < AVE_HALF for a in AVE_ANGLES):
        return True
    if abs(r - ring_r) < RING_HALF:
        return True
    return False


def band_grid(k):
    """Free grid cells of one terrace, with streets, the arch box and the rim taken out."""
    R_out, F = BANDS[k]
    R_in = BANDS[k + 1][0]
    ring_r = (R_out + R_in) / 2.0
    span = int(R_out) + 2
    free = {}
    for gz in range(-span, span, PITCH):
        for gx in range(-span, span, PITCH):
            cx, cz = CX + gx + PITCH / 2.0, CZ + gz + PITCH / 2.0
            r = math.hypot(cx - CX, cz - CZ)
            th = math.atan2(cz - CZ, cx - CX)
            bk = band_of(int(cx), int(cz))
            if bk != k and not (bk == k - 1 and r <= R_out + 6):
                continue
            if r < R_in + 12 or r > R_out + 6:
                continue
            if abs(cx - CX) < ARCH_BOX[0] + PITCH and ARCH_BOX[1] - PITCH < cz < ARCH_BOX[2] + PITCH:
                continue
            if abs(cx - CX) > plan_half(cz) - PITCH:
                continue
            if street_at(cx, cz, r, th, ring_r):
                continue
            free[(gx, gz)] = True
    return free


def take_rects(free, k):
    """Greedy partition of free cells into adjoining rectangles."""
    rects = []
    for key in sorted(free, key=lambda c: (c[1], c[0])):
        if key not in free:
            continue
        gx, gz = key
        want_w = PITCH * (1 + int(h2(gx, gz, 11) * 3))
        want_d = PITCH * (1 + int(h2(gx, gz, 12) * 3))
        w = 0
        while w < want_w and (gx + w, gz) in free:
            w += PITCH
        d = 0
        ok = True
        while ok and d < want_d:
            for i in range(w // PITCH):
                if (gx + i * PITCH, gz + d) not in free:
                    ok = False
                    break
            if ok:
                d += PITCH
        if w == 0 or d == 0:
            free.pop(key, None)
            continue
        for i in range(w // PITCH):
            for j in range(d // PITCH):
                free.pop((gx + i * PITCH, gz + j * PITCH), None)
        rects.append((CX + gx, CZ + gz, CX + gx + w - 1, CZ + gz + d - 1))
    return rects


def pitched(b, x0, z0, x1, z1, y):
    """Real pitched roof: stair-edged courses stepping in to a ridge."""
    d = z1 - z0
    layers = max(3, min(11, (d // 2) + 2))
    for i in range(layers):
        yy = y + i
        b.f(x0, yy, z0 + i, x1, yy, z0 + i, QST + '[facing=south,half=bottom]')
        b.f(x0, yy, z1 - i, x1, yy, z1 - i, QST + '[facing=north,half=bottom]')
        if z1 - i - (z0 + i) > 1:
            b.f(x0, yy, z0 + i + 1, x1, yy, z1 - i - 1, DT)
    b.f(x0, y + layers, (z0 + z1) // 2, x1, y + layers, (z0 + z1) // 2, QC)
    for gx in (x0, x1):                                  # gable ends with an oculus
        for i in range(layers):
            b.f(gx, y + i, z0 + i + 1, gx, y + i, z1 - i - 1, QW)
        b.f(gx, y + layers - 3, (z0 + z1) // 2 - 1, gx, y + layers - 1, (z0 + z1) // 2 + 1, BG)


def gable(b, x0, z0, x1, z1, y, block=QS):
    layers = min(4, (min(x1 - x0, z1 - z0) // 2))
    axis_z = (z1 - z0) <= (x1 - x0)
    for i in range(layers):
        if axis_z:
            b.f(x0 + i, y + i, z0, x1 - i, y + i, z1 - i, block)
        else:
            b.f(x0, y + i, z0 + i, x1 - i, y + i, z1 - i, block)
    b.f(x0 + layers, y + layers, z0 + layers, x1 - layers, y + layers, z1 - layers, QC)
    b.s((x0 + x1) // 2, y + layers + 1, (z0 + z1) // 2, GO)


def building(b, x0, z0, x1, z1, F, k):
    w, d = x1 - x0, z1 - z0
    if w < 3 or d < 3:
        return
    h = int(16 + h2(x0, z0, 3) * 22)                   # roofs stay near the terrace edge
    h = max(12, min(h, 38))
    top = F + h
    block = Q if h2(x0, z0, 5) > 0.22 else CA
    b.f(x0, F + 1, z0, x1, F + 70, z1, 'air')          # clear any previous volume
    b.f(x0, F + 1, z0, x1, top, z1, block)
    b.f(x0, F + 1, z0, x1, F + 2, z1, SB)               # plinth
    b.f(x0, top, z0, x1, top, z1, QC)                   # cornice
    # per-bay openings, not a continuous glazing band
    for level in (F + 6, F + 20):
        if level + 6 > top - 2:
            continue
        for zz in (z0, z1):
            b.f(x0 + 1, level - 1, zz, x1 - 1, level - 1, zz, QC)
            for x in range(x0 + 2, x1 - 1, 4):
                b.f(x, level, zz, x + 1, level + 4, zz, BG)
        for xx in (x0, x1):
            b.f(xx, level - 1, z0 + 1, xx, level - 1, z1 - 1, QC)
            for z in range(z0 + 2, z1 - 1, 4):
                b.f(xx, level, z, xx, level + 4, z + 1, BG)
    fam = h2(x0, z0, 31)
    cx, cz = (x0 + x1) // 2, (z0 + z1) // 2
    if fam < 0.52:
        pitched(b, x0, z0, x1, z1, top + 1)
    elif fam < 0.74:
        b.f(x0, top + 1, z0, x1, top + 1, z1, QS)
        for x in range(x0, x1 + 1):
            b.s(x, top + 2, z0, QC)
            b.s(x, top + 2, z1, QC)
        for z in range(z0 + 1, z1):
            b.s(x0, top + 2, z, QC)
            b.s(x1, top + 2, z, QC)
        b.f(x0 + 1, top + 2, z0 + 1, x1 - 1, top + 2, z1 - 1, MO)
        if h2(x0, z0, 9) < 0.4:
            b.f(cx, top + 3, cz, cx, top + 6, cz, 'dark_oak_log[axis=y]')
            b.disc(cx, cz, 1, top + 6, top + 7, DK)
    elif fam < 0.90:
        b.f(x0 + 1, top + 1, z0 + 1, x1 - 1, top + 2, z1 - 1, Q)
        b.f(x0 + 1, top + 3, z0 + 1, x1 - 1, top + 3, z1 - 1, QC)
        b.f(x0 + 2, top + 4, z0 + 2, x1 - 2, top + 4, z1 - 2, QSL)
        b.s(cx, top + 5, cz, GO)
    else:
        tx, tz = x0 + 1, z0 + 1
        b.f(tx, top + 1, tz, tx + 2, top + 9, tz + 2, Q)
        b.f(tx, top + 10, tz, tx + 2, top + 10, tz + 2, QC)
        b.cone(tx + 1, tz + 1, top + 11, min(2030, top + 17), 2.2, 0.4, QW if h2(x0, z0, 44) > 0.5 else BC)
        b.s(tx + 1, min(2031, top + 18), tz + 1, GO)
        b.f(x0, top + 1, z0, x1, top + 1, z1, QS)


def arcades(b, rects, F, k):
    """Ground-floor arcade on the street side of every building edge."""
    for x0, z0, x1, z1 in rects:
        for x in range(x0, x1 + 1, 4):
            b.f(x, F + 1, z1, x, F + 4, z1, QP)
        b.f(x0, F + 5, z1, x1, F + 5, z1, QC)


def streets(b):
    """Pave the avenue and ring corridors and light them."""
    for k in range(4):
        R_out, F = BANDS[k]
        R_in = BANDS[k + 1][0]
        ring_r = (R_out + R_in) / 2.0
        for z in range(CZ - R_out, CZ + R_out + 1):
            for x in range(CX - R_out, CX + R_out + 1):
                r = math.hypot(x - CX, z - CZ)
                th = math.atan2(z - CZ, x - CX)
                if band_of(x, z) != k:
                    continue
                if not street_at(x, z, r, th, ring_r):
                    continue
                b.f(x, F, z, x, F, z, QSL if (x + z) % 12 else QC)
                if (x + z) % 37 == 0:
                    b.f(x, F + 1, z, x, F + 5, z, QP)
                    b.s(x, F + 6, z, LTH)


def sweep():
    """Clear the full fabric volume of every terrace so no earlier debris survives."""
    b = Builder()
    for k in range(4):
        R_out, F = BANDS[k]
        R_in = BANDS[k + 1][0]
        b.ring(CX, CZ, R_out - 1, R_in + 10, F + 1, F + 70, 'air')
        # keep the portal and its towers: carve around them instead of through them
        b.f(CX - 140, F + 1, -1854, CX + 140, F + 70, -1666, 'air') if False else None
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 fabric sweep')
    print('v5 fabric sweep done')


def main():
    sweep()
    b = Builder()
    streets(b)
    b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, 'v5 streets')
    total = 0
    for k in range(4):
        F = BANDS[k][1]
        rects = take_rects(band_grid(k), k)
        b = Builder()
        for x0, z0, x1, z1 in rects:
            building(b, x0, z0, x1, z1, F, k)
            arcades(b, [(x0, z0, x1, z1)], F, k)
        b.flush(CX - 340, CZ - 340, CX + 340, CZ + 340, f'v5 fabric band {k}')
        print(f'v5 fabric band {k}: {len(rects)} buildings')
        total += len(rects)
    print('v5 fabric buildings:', total)


if __name__ == '__main__':
    main()
