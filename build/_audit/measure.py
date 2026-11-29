"""Adversarial audit measurements: scene geometry from v5 scripts + render silhouettes."""
import math, sys
from PIL import Image

CX, CZ = 0, -1800
Y_FOOT, TOP = 1686, 2031
BANDS = [(320, 1740), (252, 1800), (190, 1856), (136, 1908), (92, 1956)]
PITCH = 6
AVE_HALF, RING_HALF = 5.5, 3.0
AVE = [math.radians(a) for a in range(0, 360, 45)]
ARCH_BOX = (108, -1850, -1670)

def wob(th, r0, amp=0.012):
    return r0 * (1.0 + amp * math.sin(3 * th + 0.4) + 0.6 * amp * math.sin(7 * th + 1.7))

def band_of(x, z):
    dx, dz = x - CX, z - CZ
    r = math.hypot(dx, dz); th = math.atan2(dz, dx)
    for k in range(len(BANDS) - 1, -1, -1):
        if r <= wob(th, BANDS[k][0]):
            return k
    return -1

def h2(x, z, s=0):
    v = (x * 374761393 + z * 668265263 + s * 2246822519) & 0xFFFFFFFF
    v = (v ^ (v >> 13)) * 1274126177 & 0xFFFFFFFF
    return (v ^ (v >> 16)) / 4294967295.0

def ang_dist(a, b):
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)

def street_at(x, z, r, th, ring_r):
    if r < RING_HALF + 2: return False
    if any(ang_dist(th, a) * r < AVE_HALF for a in AVE): return True
    if abs(r - ring_r) < RING_HALF: return True
    return False

def band_grid(k):
    R_out, F = BANDS[k]; R_in = BANDS[k + 1][0]
    ring_r = (R_out + R_in) / 2.0; span = int(R_out) + 2; free = {}
    for gz in range(-span, span, PITCH):
        for gx in range(-span, span, PITCH):
            cx, cz = CX + gx + PITCH / 2.0, CZ + gz + PITCH / 2.0
            r = math.hypot(cx - CX, cz - CZ); th = math.atan2(cz - CZ, cx - CX)
            if band_of(int(cx), int(cz)) != k: continue
            if r < R_in + 3 or r > R_out - 2: continue
            if abs(cx - CX) < ARCH_BOX[0] + PITCH and ARCH_BOX[1] - PITCH < cz < ARCH_BOX[2] + PITCH: continue
            if street_at(cx, cz, r, th, ring_r): continue
            free[(gx, gz)] = True
    return free

def take_rects(free, k):
    rects = []
    for key in sorted(free, key=lambda c: (c[1], c[0])):
        if key not in free: continue
        gx, gz = key
        want_w = PITCH * (1 + int(h2(gx, gz, 11) * 3)); want_d = PITCH * (1 + int(h2(gx, gz, 12) * 3))
        w = 0
        while w < want_w and (gx + w, gz) in free: w += PITCH
        d = 0; ok = True
        while ok and d < want_d:
            for i in range(w // PITCH):
                if (gx + i * PITCH, gz + d) not in free: ok = False; break
            if ok: d += PITCH
        if w == 0 or d == 0: free.pop(key, None); continue
        for i in range(w // PITCH):
            for j in range(d // PITCH): free.pop((gx + i * PITCH, gz + j * PITCH), None)
        rects.append((CX + gx, CZ + gz, CX + gx + w - 1, CZ + gz + d - 1))
    return rects

print('== terrace section (radial) ==')
prev_floor, prev_r = Y_FOOT, 320
for k, (R, F) in enumerate(BANDS):
    tread = (prev_r - R) if k else 0
    riser = F - (prev_floor if k else Y_FOOT)
    print(f'band{k}: R={R} floor={F} riser={riser} tread_next={tread} '
          f'{"ratio(next)=" + format(tread / riser, ".2f") if tread else ""}')
    prev_floor, prev_r = F, R

print('\n== tread/riser between consecutive edges ==')
for k in range(len(BANDS) - 1):
    tread = BANDS[k][0] - BANDS[k + 1][0]
    riser = BANDS[k + 1][1] - BANDS[k][1]
    print(f'L{k}->L{k+1}: tread={tread} riser={riser} tread/riser={tread/riser:.2f}  '
          f'{"PASS(>=1.5)" if tread/riser>=1.5 else "FAIL(<1.5)"}')

print('\n== city fabric coverage ==')
tot_rect_area = 0; tot_ring = 0; tot_street = 0
for k in range(4):
    R_out, F = BANDS[k]; R_in = BANDS[k + 1][0]
    ring_area = math.pi * (R_out**2 - R_in**2)
    free = band_grid(k); rects = take_rects(free, k)
    area = sum((x1-x0+1)*(z1-z0+1) for x0,z0,x1,z1 in rects)
    # street area inside band
    st = 0
    for z in range(CZ-R_out, CZ+R_out+1):
        for x in range(CX-R_out, CX+R_out+1):
            r = math.hypot(x-CX, z-CZ); th = math.atan2(z-CZ, x-CX)
            if band_of(x,z)==k and street_at(x,z,r,th,(R_out+R_in)/2.0): st += 1
    print(f'band{k}: ring={ring_area:.0f} blocks2  buildings={len(rects)}  '
          f'footprint={area} ({100*area/ring_area:.1f}% of ring)  streets={st} ({100*st/ring_area:.1f}%)  '
          f'bare/unbuilt={100*(1-(area+st)/ring_area):.1f}%')
    tot_rect_area += area; tot_ring += ring_area; tot_street += st
print(f'TOTAL L0-L3: ring={tot_ring:.0f} bldg={tot_rect_area} ({100*tot_rect_area/tot_ring:.1f}%) '
      f'street={tot_street} ({100*tot_street/tot_ring:.1f}%) '
      f'bare={100*(1-(tot_rect_area+tot_street)/tot_ring):.1f}%')
deck = math.pi * 92**2
cit = (104+4)*(60+4) + 34*34
print(f'band4 top deck: area={deck:.0f}  citadel+setback footprint={cit} '
      f'({100*cit/deck:.1f}%)  bare deck={100*(1-cit/deck):.1f}%')

print('\n== building heights vs terrace risers ==')
hs = [max(8, min(int(9 + h2(x, z, 3) * 16 + (3 - k) * 3), 34))
      for k in range(4) for x in range(-300, 301, 21) for z in range(-300, 301, 21)]
print(f'building body height min/median/max = {min(hs)}/{sorted(hs)[len(hs)//2]}/{max(hs)}')
risers = [BANDS[i+1][1] - BANDS[i][1] for i in range(4)] + [BANDS[0][1]-Y_FOOT]
print(f'terrace risers = {risers}  -> every building is shorter than every riser: '
      f'{max(hs) < min(risers)}')

print('\n== global envelope ==')
print(f'width=640 (r320*2)  height={TOP-Y_FOOT}  h/w={(TOP-Y_FOOT)/640:.3f}')
print(f'main arch span=124 -> {124/640:.3f} of width ; arch block 200x160 footprint, '
      f'height 2031-1908=123')
print(f'tunnel depth = 160 (Z0 CZ-40 .. Z1 CZ+120); arch crown 2016, top 2031 -> {2031-2016} blocks above crown')
print(f'arch radius / arch block half-width = 62/100 = 0.62 ; archivolt total 15 thick')

print('\n== render silhouettes ==')
for name in ['10-整体-西南三点透视', '11-台地-肌理与屋顶', '12-台地-近景', '13-主拱与次级拱', '14-平面-东半']:
    p = rf'C:\Users\H\Desktop\宏伟巨筑\build\renders_v5\{name}.png'
    im = Image.open(p).convert('RGB'); w, h = im.size
    px = im.load()
    bg = px[2, 2]
    xs, ys = [], []
    # ignore background-ish sky gradient: sample column/row extremes by comparing to bg tolerance
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if abs(r-bg[0]) + abs(g-bg[1]) + abs(b-bg[2]) > 26:
                xs.append(x); ys.append(y)
    if not xs:
        print(f'{name}: no foreground'); continue
    W = max(xs)-min(xs)+1; H = max(ys)-min(ys)+1
    print(f'{name}: img={w}x{h} fg_bbox=({min(xs)},{min(ys)})-({max(xs)},{max(ys)}) '
          f'W={W} H={H} H/W={H/W:.3f} fill={100*len(xs)/(w*h):.1f}%')
