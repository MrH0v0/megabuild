"""Build and verify the isolated warm-stone capital from reviewed assets."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, replace
from functools import lru_cache
import json
import math
from pathlib import Path
import random
import sys
from time import perf_counter, time_ns

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.mega_runtime import AUDIT, peak_mib
from lab.mega_slice_probe import client, _merge
from megabuild import grammar as g
from megabuild.anvil import AIR, AnvilWorld
from megabuild.audit import _Source
from megabuild.geometry import VoxelPatch
from megabuild.mcp_server import _json, _terrain
from megabuild.prefab import Assembler, Prefab, voxel_recipe
from megabuild.terrain import ContourBench
from megabuild.world_store import LayerStore

C = 6144
BASINS = ((644, 529, 78), (556, 451, 142), (470, 369, 210),
          (381, 293, 278), (299, 223, 346), (225, 173, 414))
SITE = (C-664, 0, C-552, C+663, 835, C+551)
ROUTE = [(525, 79), (488, 79), (424, 143), (420, 143), (352, 211), (346, 211),
         (278, 279), (277, 279), (209, 347), (181, 347), (113, 415), (-64, 415)]
SUN = {'azimuth': 139, 'elevation': 38, 'fog_distance': 4900, 'fog_height': 230}
BENCHES = tuple(ContourBench(C, C, y, rx, rz, 53 if i == 0 else 68,
                            depth=14, bay=(23, 25, 21)[i % 3], stories=3)
                for i, (rx, rz, y) in enumerate(BASINS))


def xyz(x, y, z):
    return C+x, y, C+z


def box(x, y, z, xx, yy, zz):
    return (*xyz(x, y, z), *xyz(xx, yy, zz))


def land_spec():
    return {'bounds': (*SITE[:3], SITE[3], 415, SITE[5]), 'seed': 29591, 'relief': 59,
            'talus': .19, 'benches': [asdict(bench) for bench in BENCHES]}


def hall(width, depth, levels, *, bay=6, stone='smooth_sandstone', porch=False):
    """Long ashlar hall with floor plates, deep traceried windows and a ground entrance."""
    p = VoxelPatch()
    w, d = width//2, depth//2
    height = levels * 9 + 2
    p.paint((-w, 0, -d, w, 1, d), 'polished_andesite')
    p.paint((-w, 2, -d, w, height, d), stone,
            lambda x, y, z: (abs(x) >= w-1) | (abs(z) >= d-1) | (y % 9 == 0) | (y >= height-1))
    for y in range(9, height, 9):
        p.paint((-w-1, y, -d-1, w+1, y, d+1), 'sandstone',
                lambda x, _, z: (abs(x) >= w) | (abs(z) >= d))
    for axis in (0, 2):
        radius, side = (w, d) if axis == 0 else (d, w)
        for sign in (-1, 1):
            for column in range(-radius+5, radius-4, bay):
                for y in range(3, height-5, 9):
                    lo, hi = sorted((side * sign, (side-1)*sign))
                    positions = ((column-1, y, lo, column+1, y+4, hi) if axis == 0 else
                                 (lo, y, column-1, hi, y+4, column+1))
                    p.paint(positions, AIR)
                    x, z = (column, (side-1)*sign) if axis == 0 else ((side-1)*sign, column)
                    p.paint((x, y, z, x, y+3, z), 'cyan_stained_glass_pane')
                    x, z = (column, side*sign) if axis == 0 else (side*sign, column)
                    p.put(x, y+4, z, 'bone_block')
    p.paint((-2, 2, d-1, 2, 6, d), AIR)
    if porch:
        for x in (-4, 4):
            p.paint((x-1, 0, d+1, x+1, 7, d+3), 'bone_block')
            p.paint((x-2, 7, d, x+2, 8, d+4), 'sandstone')
        p.paint((-5, 8, d, 5, 9, d+4), 'smooth_sandstone')
    return p


def roofed(width, depth, floors, *, hip=False, copper=False, porch=False, bay=6):
    p = hall(width, depth, floors, bay=bay, porch=porch)
    materials = g.WARM if not copper else replace(
        g.WARM, roof='waxed_oxidized_cut_copper', roof_stairs='waxed_oxidized_cut_copper_stairs',
        roof_slab='waxed_oxidized_cut_copper_slab')
    _merge(p, g.pitched_roof(width, depth, hipped=hip, materials=materials),
           (-width//2+1, floors*9+3, -depth//2+1))
    return p


def court(layout, depth, height):
    p = VoxelPatch()
    _merge(p, g.court_complex(29, depth, height, wing=9, layout=layout), (-14, 0, -depth//2))
    _merge(p, g.gothic_parapet(29), (-14, height+1, -depth//2))
    return p


def market():
    p = hall(29, 19, 2, porch=True)
    _merge(p, g.columned_portico(3, 9, 11, 5, stories=2), (-13, 0, 12))
    _merge(p, g.gothic_parapet(29), (-14, 23, 12))
    return p


def chapel():
    p = hall(23, 25, 3, porch=True)
    _merge(p, g.royal_dome(10, 14, columns=10, dome_rise=12), (0, 30, 0))
    return p


def loggia():
    p = hall(27, 25, 4, bay=7, stone='sandstone')
    _merge(p, g.bracket_balcony(19, 5), (-9, 14, 12))
    _merge(p, g.bracket_balcony(13, 5), (-6, 25, 12))
    _merge(p, g.gothic_parapet(27), (-13, 39, 10))
    return p


def belfry():
    p = roofed(23, 25, 2, porch=True)
    _merge(p, g.spire_tower(15, 58, stages=3, materials=g.WARM), (-5, 1, -5))
    return p


def guild():
    p = hall(29, 23, 3, bay=5, stone='calcite')
    _merge(p, g.columned_portico(3, 9, 12, 5), (-13, 0, 13))
    return p


def observatory():
    p = VoxelPatch()
    p.paint((-13, 0, -13, 13, 9, 13), 'sandstone',
            lambda x, y, z: (abs(x)+abs(z) <= 22) &
            ((y <= 1) | (y >= 8) | (abs(x)+abs(z) >= 18) | (abs(x) >= 11) | (abs(z) >= 11)))
    _merge(p, g.royal_dome(11, 17, columns=12, dome_rise=15), (0, 10, 0))
    return p


def abbey():
    p = court('u', 31, 29)
    _merge(p, g.royal_dome(8, 14, columns=8, dome_rise=8), (0, 30, -6))
    return p


def palace_wing():
    p = VoxelPatch()
    _merge(p, g.court_complex(66, 73, 54, wing=17), (-33, 0, -36))
    _merge(p, g.columned_portico(5, 12, 16, 8, stories=3), (-30, 0, 37))
    for x in (-26, 26):
        _merge(p, g.spire_tower(29, 126, stages=3, materials=g.WARM), (x, 2, -27))
    return p


def cathedral():
    p = hall(91, 63, 6, bay=8, stone='smooth_sandstone')
    _merge(p, g.royal_dome(29, 48, columns=20, dome_rise=34), (0, 57, -1))
    _merge(p, g.columned_portico(6, 14, 19, 9, stories=2), (-42, 0, 36))
    for x in (-38, 38):
        _merge(p, g.spire_tower(27, 175, stages=4, materials=g.WARM), (x, 1, -20))
    return p


def artisan_boutique():
    p = roofed(15, 19, 2, hip=True, copper=True, bay=5)
    for x in (-6, 6):
        p.paint((x, 0, 8, x, 5, 11), 'sandstone')
    p.paint((-7, 5, 9, 7, 6, 12), 'waxed_cut_copper')
    p.paint((-6, 7, 9, 6, 7, 10), 'bone_block')
    return p


def garden_pavilion():
    p = VoxelPatch()
    p.paint((-8, 0, -8, 8, 1, 8), 'chiseled_sandstone')
    for x in (-6, 6):
        for z in (-6, 6):
            p.paint((x-1, 1, z-1, x+1, 9, z+1), 'smooth_sandstone')
    p.paint((-7, 9, -7, 7, 11, 7), 'sandstone')
    _merge(p, g.royal_dome(7, 8, columns=8, dome_rise=7), (0, 12, 0))
    return p


WARD_ASSETS = {
    'gable-manor': lambda: roofed(25, 25, 3, porch=True),
    'copper-inn': lambda: roofed(27, 21, 2, hip=True, copper=True),
    'clerestory': lambda: roofed(21, 27, 4, hip=False, bay=7),
    'corner-court': lambda: court('l', 31, 31),
    'three-wing-cloister': lambda: court('u', 29, 24),
    'market-loggia': market,
    'domed-chapel': chapel,
    'terrace-palazzo': loggia,
    'ward-belfry': belfry,
    'guildhall': guild,
    'observatory': observatory,
    'abbey-library': abbey,
}
INFILL_ASSETS = {'artisan-boutique': artisan_boutique, 'garden-pavilion': garden_pavilion}
LANDMARKS = {
    'royal-arch': lambda: g.ceremonial_arch(227, 156, 125, 71, rings=6),
    'terrace-arch': lambda: g.ceremonial_arch(77, 44, 43, 17, rings=3, ring_width=3),
    'lower-gate': lambda: g.ceremonial_arch(43, 22, 25, 15, rings=3, ring_width=2),
    'royal-spire': lambda: g.spire_tower(95, 387, stages=5, materials=g.WARM),
    'palace-wing': palace_wing,
    'cathedral': cathedral,
}
ASSETS = {**WARD_ASSETS, **INFILL_ASSETS, **LANDMARKS}
VIEWS = {'top', 'north', 'south', 'east', 'west'}


def initialize():
    with client(AUDIT / f'capital-init-{time_ns()}.log') as mcp:
        mcp.connect()
        report = mcp.tool('mega_world_init', name='golden-mountain-capital', bounds=SITE)
        print(report['world_id'], flush=True)


def assets(folder, names=ASSETS):
    stage = []
    with client(folder/'asset-mcp.log') as mcp:
        mcp.connect()
        for name in names:
            build = ASSETS[name]
            archive, _ = Prefab.paths(folder/'prefabs', name)
            if not archive.exists():
                mcp.tool('mega_prefab_save', world_id=folder.name, name=name, recipe=voxel_recipe(build()))
            check = mcp.tool('mega_prefab_inspect', world_id=folder.name, name=name, size=200)
            _json(folder/'prefab-renders'/f'{name}.json', check['audit'])
            stage.append((name, check['audit']['passed']))
            print(name, check['audit']['passed'], [(e['kind'], e['bbox']) for e in check['audit']['errors'][:4]],
                  flush=True)
    if not all(passed for _, passed in stage):
        raise RuntimeError('Review the individual asset diagnostics before accepting the library')


def accept(folder, names=ASSETS):
    with client(folder/'accept-mcp.log') as mcp:
        mcp.connect()
        for name in names:
            mcp.tool('mega_prefab_inspect', world_id=folder.name, name=name, accept=True)
        _json(folder/'accepted-prefabs.json', mcp.tool('mega_prefab_list', world_id=folder.name))


def terrain(folder):
    started = perf_counter()
    with client(folder/'terrain-mcp.log') as mcp:
        mcp.connect()
        report = mcp.tool('mega_layer_commit', world_id=folder.name, layer='00_cut-and-fill', terrain=land_spec())
    report['write_seconds'] = round(perf_counter()-started, 3)
    _json(folder/'terrain-write.json', report)
    print(report, flush=True)


def stored_placement(folder):
    @lru_cache(maxsize=80)
    def load(name, turn=0):
        asset = Prefab.load(folder/'prefabs', name)
        if not asset.verified:
            raise ValueError(f'{name} has not passed prefab review')
        return asset.transformed(turn) if turn else asset
    return load


def composer(folder):
    return LayerStore(AnvilWorld(folder/'server'/'world'), folder/'layers.sqlite3')


def add_layer(folder, store, name, patch):
    bounds = patch.bounds()
    if not bounds or not all(SITE[i] <= bounds[i] <= bounds[i+3] <= SITE[i+3] for i in range(3)):
        raise ValueError(f'{name} has invalid site bounds {bounds}')
    started = perf_counter()
    version = store.replace_layer(name, patch, patch.palette)
    r = store.commit()
    r.update(layer=name, version=version, write_seconds=round(perf_counter()-started, 3),
             peak_mib=round(peak_mib(), 2), bounds=bounds)
    _json(folder/f'{name}-write.json', r)
    print(r, flush=True)


def city_level(x, z):
    return next((i for i in range(len(BENCHES)-1, -1, -1)
                 if (x/BASINS[i][0])**2 + (z/BASINS[i][1])**2 <= 1), None)


def build_city(folder):
    store = composer(folder)
    field = _terrain(land_spec())
    load = stored_placement(folder)
    features = {}
    paving = VoxelPatch()
    for i, bench in enumerate(BENCHES):
        rx, rz, y = BASINS[i]
        next_bench = BENCHES[i+1] if i+1 < len(BENCHES) else None

        def apron(x, z):
            return (bench.inset(x,z) >= 0) & (True if next_bench is None else next_bench.inset(x,z) < 0)

        paving.paint(box(-rx, y, -rz, rx, y, rz), 'smooth_sandstone', lambda x, _, z: apron(x, z))
        paving.paint(box(-rx, y, -rz, rx, y, rz), 'polished_andesite',
                     lambda x, _, z: apron(x, z) & (((x-C+17) % 34 < 4) | ((z-C+20) % 34 < 4)))
        paving.paint(box(-rx, y, -rz, rx, y, rz), 'sandstone',
                     lambda x, _, z: apron(x, z) & (bench.inset(x,z) < 2))
    add_layer(folder, store, '10_paved_terraces', paving)
    del paving

    roads = Assembler(field)
    for (z, y), (zz, yy) in zip(ROUTE, ROUTE[1:]):
        roads.cut_stairway(xyz(0, y, z), xyz(0, yy, zz), 31, shoulder=2, headroom=5, materials=g.WARM)
    features['20_processional_way'] = roads.patch.features
    add_layer(folder, store, '20_processional_way', roads.patch)
    del roads

    rng = random.Random(19431)
    counts = Counter()
    positions = []
    ward_names = list(WARD_ASSETS)
    for tier, (rx, rz, y) in enumerate(BASINS[:-1]):
        ward = Assembler()
        for z in range(-rz+15, rz-12, 34):
            for x in range(-rx+15, rx-12, 34):
                if abs(x) < 68 and z > 0:
                    continue
                turn = (int(z < 0)*2 + rng.randrange(2)) % 4
                pool = ward_names[:]
                rng.shuffle(pool)
                for name in pool:
                    p = load(name, turn)
                    x0, _, z0, x1, _, z1 = p.patch.bounds(solid=True)
                    ax, _, az = p.anchor
                    envelope = x+x0-ax, z+z0-az, x+x1-ax, z+z1-az
                    xx, zz, xxx, zzz = envelope
                    if (not all(city_level(i, j) == tier for i,j in ((xx,zz),(xxx,zz),(xx,zzz),(xxx,zzz),(x,z)))
                            or any(city_level(i, j) != tier for i,j in
                                   ((x, zz), (x, zzz), (xx, z), (xxx, z)))):
                        continue
                    if xxx-xx > 31 or zzz-zz > 31:
                        continue
                    ward.place(p, xyz(x, y+1, z), grounded=False, strategy='carve_air')
                    counts[name] += 1
                    positions.append([x, y+1, z, name])
                    break
        name = f'3{tier}_ward'
        add_layer(folder, store, name, ward.patch)
    _json(folder/'ward-layout.json', {'counts': counts, 'positions': positions})
    print('Ward buildings', sum(counts.values()), dict(counts), flush=True)

    royal = Assembler(field)
    for x in (-164, 164):
        royal.place(load('royal-spire'), xyz(x, 415, -19), grounded=True, strategy='carve_air')
    for x in (-132, 132):
        for z in (-75, 78):
            royal.place(load('palace-wing', 0 if z > 0 else 2), xyz(x, 415, z),
                        grounded=True, strategy='carve_air')
    royal.place(load('cathedral'), xyz(0, 415, -107), grounded=True, strategy='carve_air')
    for name, y, z in [('royal-arch',415,-19),('terrace-arch',347,195),('lower-gate',79,510)]:
        royal.place(load(name), xyz(0,y,z), grounded=True, strategy='carve_air')
    p = royal.foundations
    for part in royal.patch:
        p.write((part.cx*16, part.sy*16, part.cz*16), part.ids, 'carve_air')
    features['40_palace'] = royal.patch.features
    add_layer(folder, store, '40_palace', p)
    _json(folder/'features.json', features)


def ornament(folder):
    """Install patterned courts, fountain pairs and cypress alleys after first image review."""
    store = composer(folder)
    layer = '50_courts_and_cypresses'
    prior = folder/f'{layer}-write.json'
    if prior.is_file():
        started = perf_counter()
        empty = VoxelPatch()
        store.replace_layer(layer, empty, empty.palette)
        report = store.commit()
        report['write_seconds'] = round(perf_counter()-started, 3)
        _json(folder/'ornament-clear-write.json', report)
        prior.replace(folder/'draft-ornament-write.json')
    p = VoxelPatch()
    for side in (-1, 1):
        for z in (-73, 67):
            for x in (44, 77):
                center = side*x
                p.paint(box(center-11, 415, z-11, center+11, 415, z+11), 'bone_block',
                        lambda u, _, v: (u-C-center)**2+(v-C-z)**2 <= 113)
                p.paint(box(center-9, 416, z-9, center+9, 417, z+9), 'polished_andesite',
                        lambda u, _, v: ((u-C-center)**2+(v-C-z)**2 <= 83) & ((u-C-center)**2+(v-C-z)**2 >= 64))
                p.paint(box(center-7, 416, z-7, center+7, 416, z+7), 'water[level=0]',
                        lambda u, _, v: (u-C-center)**2+(v-C-z)**2 <= 63)
                p.paint(box(center-2, 415, z-2, center+2, 422, z+2), 'chiseled_sandstone')
                p.paint(box(center-1, 423, z-1, center+1, 427, z+1), 'waxed_cut_copper')
                p.put(*xyz(center, 428, z), 'gold_block')
                for dx in (-13, 13):
                    p.paint(box(center+dx-1, 415, z-9, center+dx+1, 415, z+9), 'moss_block')
    source = _Source(folder/'server'/'world')
    for tier, (rx, rz, y) in enumerate(BASINS[:-1]):
        for bearing in range(0, 360, 4):
            theta = math.radians(bearing)
            if abs(math.cos(theta)) < .16 and math.sin(theta) > 0:
                continue
            for offset in (5, 13):
                x = round((rx-offset)*math.cos(theta))
                z = round((rz-offset)*math.sin(theta))
                if source.state(*xyz(x, y+1, z)) != AIR or source.state(*xyz(x, y, z)) == AIR:
                    continue
                tree = g.foliage_cluster(tier*360+bearing*7+offset, 1, radius=0, height=10+tier)
                for part in tree:
                    for u,v,w in np.argwhere(part.ids < len(tree.palette)):
                        state = tree.palette[int(part.ids[u,v,w])]
                        at = xyz(x+part.cx*16+int(u), y+1+part.sy*16+int(v), z+part.cz*16+int(w))
                        if source.state(*at) == AIR and ('_log' in state or p.state(*at) is None):
                            p.put(*at, state)
                for i in (-1, 0, 1):
                    for j in (-1, 0, 1):
                        if (i or j) and source.state(*xyz(x+i,y+1,z+j)) == AIR:
                            p.put(*xyz(x+i,y,z+j), 'moss_block')
    add_layer(folder, store, layer, p)


def infill(folder):
    """Use modest corner lots and dedicate unused boulevard edges to smaller civic buildings."""
    load = stored_placement(folder)
    store = composer(folder)
    layout = json.loads((folder/'ward-layout.json').read_text(encoding='utf-8'))
    rng = random.Random(5302)
    origin_x, origin_z = SITE[0]-C, SITE[2]-C
    shape = (SITE[3]-SITE[0]+1, SITE[5]-SITE[2]+1)
    xg = np.arange(shape[0])[:, None] + origin_x
    zg = np.arange(shape[1])[None, :] + origin_z
    recent = []
    by_height = {y+1:[] for _,_,y in BASINS}
    for x,y,z,name in layout['positions']:
        by_height[y].append((x,z,name))
    dimensions = {}
    for name in WARD_ASSETS:
        limits = [load(name, turn).patch.bounds(solid=True) for turn in range(4)]
        dimensions[name] = max(max(abs(a[0]), abs(a[2]), abs(a[3]), abs(a[5])) for a in limits) + 2

    for tier, (rx,rz,y) in enumerate(BASINS[:-1]):
        bench, inner = BENCHES[tier:tier+2]
        parcel = (bench.inset(xg+C,zg+C) >= 3) & (inner.inset(xg+C,zg+C) <= -3)
        parcel &= ~((abs(xg) <= 25) & (zg > 0))
        parcel &= ~((abs(xg) <= 55) & (194 <= zg) & (zg <= 216))
        parcel &= ~((abs(xg) <= 43) & (491 <= zg) & (zg <= 525))
        for x,z,name in by_height[y+1]:
            margin = dimensions[name]
            u,v = x-origin_x, z-origin_z
            parcel[max(0,u-margin):u+margin+1,max(0,v-margin):v+margin+1] = False
        ward = Assembler()
        candidates = [(x,z) for f in (0,9) for x in range(-rx+8+f,rx-7,19)
                      for z in range(-rz+8+f,rz-7,22)]
        rng.shuffle(candidates)
        for x,z in candidates:
            turn = rng.randrange(4)
            name = rng.choice(tuple(INFILL_ASSETS))
            prefab = load(name,turn)
            a,_,b,c,_,d = prefab.patch.bounds(solid=True)
            ax,_,az = prefab.anchor
            x0,x1 = x+a-ax-origin_x-2, x+c-ax-origin_x+3
            z0,z1 = z+b-az-origin_z-2, z+d-az-origin_z+3
            if min(x0,z0)<0 or x1>shape[0] or z1>shape[1] or not parcel[x0:x1,z0:z1].all():
                continue
            ward.place(prefab, xyz(x,y+1,z), grounded=False, strategy='carve_air')
            parcel[x0:x1,z0:z1] = False
            recent.append([x,y+1,z,name])
        if ward.patch.sections:
            add_layer(folder, store, f'5{tier+1}_infill', ward.patch)
    _json(folder/'infill-layout.json', {'positions':recent, 'counts':Counter(item[3] for item in recent)})
    print('Infill buildings', len(recent), flush=True)


def polish(folder):
    """Repair the reviewed seams and add relief to the dominant tower shafts."""
    source = _Source(folder/'server'/'world')
    prior = json.loads((folder/'audit.json').read_text(encoding='utf-8'))
    p = VoxelPatch()
    for e in prior['errors']:
        if e['kind'] == 'floating_component' and e['voxel_count'] == 1:
            point = tuple(e['bbox'][:3])
            x, y, z = point
            if y > 414 and abs(abs(x-C)-106) <= 2 and abs(z-C+61) <= 2:
                p.put(*point, AIR)

    # Each band follows the existing octagonal shaft, including the depths of
    # its broad flutes. Ledges project only where they touch a masonry voxel.
    wall = {'minecraft:smooth_sandstone', 'minecraft:sandstone', 'minecraft:bone_block',
            'minecraft:quartz_bricks', 'minecraft:polished_andesite'}
    for center in (-164, 164):
        for base in range(426, 715, 12):
            stone = 'bone_block' if (base-426)//12 % 3 else 'polished_andesite'
            for y in range(base, base+3):
                for axis in (0, 2):
                    for sign in (-1, 1):
                        for across in range(-52, 53):
                            for dist in range(59, 1, -1):
                                x,z = ((center+sign*dist,-19+across) if axis == 0 else
                                       (center+across,-19+sign*dist))
                                if abs(x) <= 120 or source.state(*xyz(x,y,z)) not in wall:
                                    continue
                                p.put(*xyz(x,y,z), stone)
                                if y == base+1:
                                    nx,nz = (x+sign,z) if axis == 0 else (x,z+sign)
                                    if abs(nx)>120 and source.state(*xyz(nx,y,nz)) == AIR:
                                        p.put(*xyz(nx,y,nz), 'sandstone')
                                break

    # The four tread colors read as distinct risers under a distant camera.
    features = json.loads((folder/'features.json').read_text(encoding='utf-8'))
    for flight in features['20_processional_way']:
        for index, ((x0,y,z),(x1,_,_)) in enumerate(flight['treads']):
            if index % 7 not in (0,1):
                continue
            for x in range(min(x0,x1),max(x0,x1)+1):
                state = source.state(x,y,z)
                if 'smooth_sandstone_stairs' in state or 'smooth_sandstone_slab' in state:
                    p.put(x,y,z,state.replace('smooth_sandstone', 'polished_andesite'))
    add_layer(folder, composer(folder), '60_reviewed_finishes', p)


def require_pass(report):
    coverage = report['coverage']
    if (not report['passed'] or set(coverage) != VIEWS
            or any(entry['building_share'] < .60 for entry in coverage.values())
            or sum(w['kind'] == 'barcode_facade' for w in report['warnings']) >= 48):
        raise ValueError('The complete city has not passed its final geometric and coverage gates')


def check(folder, gate=False):
    with client(folder/'audit-mcp.log') as mcp:
        mcp.connect()
        groups = json.loads((folder/'features.json').read_text(encoding='utf-8'))
        for layer, entries in groups.items():
            mcp.tool('mega_layer_commit', world_id=folder.name, layer=layer, features=entries)
        r = mcp.tool('mega_audit', world_id=folder.name)
    cover = {k: round(v['building_share']*100, 2) for k,v in r['coverage'].items()}
    warning = Counter(w['kind'] for w in r['warnings'])
    print(r['stats'], cover, warning, r['seconds'], flush=True)
    print([(e['kind'], e.get('feature'), e['bbox'], e['voxel_count']) for e in r['errors'][:20]], flush=True)
    if gate:
        require_pass(r)


def review(folder, mode, selected=()):
    views = {v: (v, None, None) for v in ('south','north','east','west')}
    views['plan'] = ('top', None, None)
    views.update({
        'royal-arch-south': ('perspective', (359,685,499, 0,606,-19, 55), box(-232,350,-172,232,835,182)),
        'royal-arch-north': ('perspective', (-383,695,-479, 0,590,-33, 53), box(-232,351,-182,232,835,182)),
        'palace-east': ('perspective', (715,695,220, 0,575,-18, 51), box(-244,335,-179,244,835,178)),
        'terrace-arch': ('perspective', (92,452,347, 0,405,190, 57), box(-145,266,129,145,558,294)),
        'district': ('perspective', (519,332,426, 315,228,240, 55), box(154,75,92,620,420,402)),
        'processional-way': ('perspective', (136,230,615, 0,154,402, 54), box(-106,70,219,106,361,548)),
        'path-traced': ('perspective', (804,662,1738, 0,282,0, 54), None),
    })
    with client(folder/f'review-{mode}-mcp.log') as mcp:
        mcp.connect()
        for name, (view, shot, bounds) in views.items():
            if selected and name not in selected:
                continue
            if (mode == 'chunky') != (name == 'path-traced'):
                continue
            if mode == 'draft' and name not in {'south','plan','processional-way','royal-arch-south','district','terrace-arch'}:
                continue
            sun = {**SUN, 'azimuth': {'north': 320, 'west': 236, 'royal-arch-north': 323}.get(name, 139)}
            args = {'world_id': folder.name, 'name': f'draft-{name}' if mode == 'draft' else name,
                    'view': view, 'sun': sun, 'width': 760 if mode == 'draft' else 1500,
                    'height': 520 if mode == 'draft' else 940}
            if shot:
                args['camera'] = {'eye': xyz(*shot[:3]), 'target': xyz(*shot[3:6]), 'fov': shot[6]}
            if bounds:
                args['bounds'] = bounds
            if mode == 'chunky':
                args.update(quality='final', use_chunky=True, spp=24)
            report = mcp.tool('mega_render', **args)
            print(name, report['engine'], report['seconds'], report['image'], flush=True)
            if mode == 'chunky' and report['engine'] != 'chunky':
                raise RuntimeError(report['chunky'])


def finish(folder):
    r = json.loads((folder/'audit.json').read_text(encoding='utf-8'))
    require_pass(r)
    source = _Source(folder/'server'/'world')
    spawn = xyz(0,80,525)
    if source.state(*spawn) != AIR or source.state(spawn[0],spawn[1]-1,spawn[2]) == AIR:
        raise ValueError('The south gate spawn is obstructed')
    points = {xyz(0,y,z) for z,y in ROUTE}
    for rx, rz, y in BASINS:
        for a in range(0, 360, 22):
            angle = math.radians(a)
            x,z = round((rx-19)*math.cos(angle)),round((rz-19)*math.sin(angle))
            points.update((xyz(x,y,z),xyz(x,y+5,z)))
    points.update((xyz(-164,801,-19),xyz(164,801,-19),xyz(0,545,-19)))
    checks = [{'xyz': p, 'state': source.state(*p)} for p in sorted(points)]
    with client(folder/'finish-mcp.log') as mcp:
        mcp.connect()
        print(mcp.tool('mega_world_finalize', world_id=folder.name, export_name='Golden-Mountain-Capital',
                       spawn=spawn, checks=checks), flush=True)


def main():
    actions = {'assets':assets, 'accept':accept, 'terrain':terrain, 'build':build_city,
               'audit':check, 'gate':lambda f: check(f, True), 'draft':lambda f: review(f,'draft'),
               'ornament':ornament, 'infill':infill, 'polish':polish, 'software':lambda f: review(f,'software'),
               'chunky':lambda f: review(f,'chunky'), 'finish':finish}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['init', *actions])
    parser.add_argument('--id')
    parser.add_argument('--asset', choices=ASSETS, nargs='+')
    parser.add_argument('--view', nargs='+')
    args = parser.parse_args()
    if args.action == 'init':
        initialize()
    else:
        if not args.id or not (folder := AUDIT/Path(args.id).name).joinpath('site.json').is_file():
            parser.error('Supply a valid isolated run with --id')
        if args.action in ('assets', 'accept'):
            actions[args.action](folder, args.asset or ASSETS)
        elif args.action in ('draft', 'software', 'chunky'):
            review(folder, args.action, args.view or ())
        else:
            actions[args.action](folder)


if __name__ == '__main__':
    main()
