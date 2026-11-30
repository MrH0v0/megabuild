"""Repair graded street joins and keep the old masonry clear of the new quarters."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
import sys
import zlib

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.mega_runtime import AUDIT
from megabuild.anvil import Palette, SECTION_SHAPE, SparseSection, UNSET
from megabuild.geometry import VoxelPatch


ROUTES = '62_walkable_street_junctions'
RIM = 498.5
SIDES = {(1, 0): 'east', (-1, 0): 'west', (0, 1): 'south', (0, -1): 'north'}


def cardinal_path(samples):
    """Rasterize a densely sampled curve into a four-neighbor walk."""
    points = []
    for x, z in samples:
        goal = (round(x), round(z))
        if not points:
            points.append(goal)
            continue
        px, pz = points[-1]
        while (px, pz) != goal:
            if abs(goal[0] - px) >= abs(goal[1] - pz):
                px += 1 if goal[0] > px else -1
            else:
                pz += 1 if goal[1] > pz else -1
            points.append((px, pz))
    return points


def grade_walk(desired, landings):
    """Fit each run to its two landings while keeping every rise at one block."""
    grades = list(map(int, desired))
    for (start, high), (end, low) in zip(landings, landings[1:]):
        if end <= start or abs(high - low) > end - start:
            raise ValueError(f'Landings {start}:{high} and {end}:{low} need a longer stair run')
        grades[start] = previous = high
        for i in range(start + 1, end):
            remaining = end - i
            lower, upper = max(previous - 1, low - remaining), min(previous + 1, low + remaining)
            if high >= low:
                upper, lower = min(upper, previous), max(lower, low)
            else:
                lower, upper = max(lower, previous), min(upper, low)
            grades[i] = previous = min(upper, max(lower, grades[i]))
        grades[end] = low
    return grades


def grade_stations(points, desired, landings, advance):
    """Share one tread level across each transverse grid row."""
    dx, dz = advance
    first = dx*points[0][0] + dz*points[0][1]
    stations = [dx*x+dz*z-first for x,z in points]
    if any(b-a not in (0,1) for a,b in zip(stations,stations[1:])):
        raise ValueError('A stair centerline must advance monotonically along its grid rows')
    profile = [0]*(stations[-1]+1)
    for i,height in zip(stations,desired,strict=True):
        profile[i] = height
    anchors = [(stations[i],height) for i,height in landings]
    return first,grade_walk(profile,anchors)


def _walk_features(land, patch):
    from lab.mega_ivory_urban import C, PLAN, RINGS

    g = land.grid
    ox, oz = land.origin

    def ground(x, z):
        return int(land.height[x-ox, z-oz])

    def radial(x, z):
        u, v = x-ox, z-oz
        return bool(g.radial[u, v] and not land.locked[u, v])

    features = []
    for index, bearing in enumerate(PLAN.radials):
        if index == 2:
            continue  # The historical south stairs have their own full-width records.
        samples = ((C+x, C+z) for x, z in (PLAN.point(r, bearing) for r in np.linspace(230, RIM, 1800)))
        points = cardinal_path(samples)
        start = next(i for i, point in enumerate(points) if radial(*point))
        points = points[start:]
        if not all(radial(*point) for point in points):
            raise ValueError(f'Radial {index} leaves its road corridor')
        levels = [ground(*point) for point in points]
        landings = {0: levels[0], len(points)-1: 81}
        for ring, height in zip(RINGS[1:-1], (238, 179, 131, 81), strict=True):
            x, z = PLAN.point(ring, bearing)
            pos = min(range(len(points)), key=lambda j: (points[j][0]-C-x)**2 + (points[j][1]-C-z)**2)
            landings[pos] = height
        dx = 1 if points[-1][0] > points[0][0] else -1
        dz = 1 if points[-1][1] > points[0][1] else -1
        horizontal = abs(math.cos(bearing)) >= abs(math.sin(bearing))
        if PLAN.radial_widths[index] >= 18:
            dx,dz = (dx,0) if horizontal else (0,dz)
        first,grades = grade_stations(points,levels,sorted(landings.items()),(dx,dz))
        xx,zz = land.x+C,land.z+C
        station = dx*xx + dz*zz - first
        delta = g.bearing-bearing
        corridor = (g.radial & ~land.locked & (np.cos(delta)>0)
                    & (abs(g.radius*np.sin(delta))<=PLAN.radial_widths[index]/2-1)
                    & (station>=0) & (station<len(grades)))
        lane = [(x,grades[dx*x+dz*z-first],z) for x,z in points]
        centers = {(x,z): i for i,(x,_,z) in enumerate(lane)}
        treads,clearance = [], []
        for u,v in np.argwhere(corridor):
            x,z = int(u+ox),int(v+oz)
            i = dx*x+dz*z-first
            y = grades[i]
            original = ground(x,z)
            patch.paint((x,min(original-2,y-2),z,x,y-1,z),'quartz_bricks')
            facing = SIDES[-dx,0] if horizontal and dx else SIDES[0,-dz]
            if (path_index := centers.get((x,z))) is not None and path_index:
                px,py,pz = lane[path_index-1]
                if py == y+1:
                    facing = SIDES[px-x,pz-z]
            stair = i>0 and grades[i-1] == y+1
            patch.put(x,y,z,f'sandstone_stairs[facing={facing},half=bottom]' if stair else 'smooth_sandstone')
            high = max(y+4,original+2)
            patch.paint((x,y+1,z,x,high,z),'air')
            treads.append((x,y,z))
            clearance.append(((x,y+1,z),(x,high,z)))
        if any(not corridor[x-ox,z-oz] for x,_,z in lane):
            raise ValueError(f'Radial {index} centerline leaves its paved cross-section')
        features.append({'name':f'radial-{index+1}', 'kind':'stairs', 'cells':lane,
                         'treads':[(p,p) for p in lane], 'landings':treads,
                         'clearance_spans':clearance})

    # The former outer ring crossed the towers' footprints. Give it a
    # continuous deck immediately inside their inward projection.
    ring = ((abs(g.radius-RIM) <= 3.0) & ~land.locked)
    for u,v in np.argwhere(ring):
        x, z = int(u+ox), int(v+oz)
        y = ground(x,z)
        patch.paint((x, min(y-2,79), z, x, 80, z), 'quartz_bricks')
        patch.put(x,81,z,'smooth_sandstone')
        patch.paint((x,82,z,x,max(85,y+2),z),'air')
    ring_points = cardinal_path((C+x,C+z) for x,z in
                                (PLAN.point(RIM,a) for a in np.linspace(0, math.tau, 14000)))
    if any(not ring[x-ox,z-oz] for x,z in ring_points):
        raise ValueError('The new outer ring touches the preserved ceremonial axis')
    cells = [(x,81,z) for x,z in ring_points]
    features.append({'name':'inner-fortification-walk','kind':'stairs','cells':cells,
                     'treads':[(cell,cell) for cell in cells],'landings':[cells[0]]})
    return features


def _quarters_with_masonry_clearance(folder, land):
    """Make the building layer yield around the physical royal and gate masonry."""
    path = folder/'layers.sqlite3'
    ox,oz = land.origin
    keepout = (land.grid.radius >= RIM-3.8) & ~land.locked
    overlaps = np.zeros_like(keepout)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
        layers = dict(db.execute('SELECT name,version FROM layers'))
        current = layers['58_functional_buildings']
        for other in ('40_royal_citadel','53_water_and_fortification'):
            for cx,sy,cz,earlier,newer in db.execute(
                'SELECT a.cx,a.sy,a.cz,a.blocks,b.blocks FROM patches a JOIN patches b '
                'ON (a.cx,a.cz,a.sy)=(b.cx,b.cz,b.sy) WHERE a.version=? AND b.version=?',
                (layers[other],current),
            ):
                a,b = (np.frombuffer(zlib.decompress(raw),'<u2').reshape(SECTION_SHAPE)
                       for raw in (earlier,newer))
                x,z = np.arange(cx*16-ox,cx*16-ox+16),np.arange(cz*16-oz,cz*16-oz+16)
                x = np.clip(x,0,land.height.shape[0]-1)
                z = np.clip(z,0,land.height.shape[1]-1)
                high = np.arange(sy*16,sy*16+16)[None,:,None] >= land.height[np.ix_(x,z)][:,None,:]+3
                contacts = ((a!=0)&(a!=UNSET)&(b!=UNSET)&high).any(axis=1)
                overlaps[np.ix_(x,z)] |= contacts
        keepout |= overlaps
        for du,dv in ((-1,0),(0,-1),(1,0),(0,1),(-2,0),(0,-2),(2,0),(0,2)):
            keepout |= np.roll(overlaps,(du,dv),axis=(0,1))
        palette = Palette(state for state, in db.execute('SELECT state FROM palette ORDER BY id'))
        # Snapshot the compressed records before opening the writer. A
        # streaming read transaction on the same rollback-journal database
        # would prevent the writer from promoting its lock.
        stored = db.execute('SELECT cx,sy,cz,blocks FROM patches WHERE version=?',(current,)).fetchall()
    def sections():
        for cx,sy,cz,packed in stored:
            ids = np.frombuffer(zlib.decompress(packed),'<u2').reshape(SECTION_SHAPE)
            xx,zz = np.arange(cx*16-ox,cx*16-ox+16),np.arange(cz*16-oz,cz*16-oz+16)
            x,z = np.clip(xx,0,keepout.shape[0]-1),np.clip(zz,0,keepout.shape[1]-1)
            filtered = np.where(keepout[np.ix_(x,z)][:,None,:],UNSET,ids)
            if (filtered!=UNSET).any():
                yield SparseSection(cx,sy,cz,filtered)
    return sections(),palette,int(overlaps.sum())


def repair(folder):
    from lab.mega_ivory_urban import RingTerrain
    from megabuild.mcp_server import _json, _store

    land = RingTerrain()
    patch = VoxelPatch()
    features = _walk_features(land,patch)
    store = _store(folder)
    site = folder/'site.json'
    sections,palette,contacts = _quarters_with_masonry_clearance(folder,land)
    print('separated old masonry at',contacts,'columns',flush=True)
    print(store.commit_site(site,_json,name='58_functional_buildings',sections=sections,palette=palette,
                            terrain=None,features=None,rollback=None),flush=True)
    print(store.commit_site(site,_json,name=ROUTES,sections=patch,palette=patch.palette,
                            terrain=None,features=features,rollback=None),flush=True)
    _json(folder/'access-repairs.json', {'separated_columns':contacts,
                                       'routes':[{'name':f['name'],'cells':len(f['cells']),
                                                  'landings':f['landings']} for f in features]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('world_id')
    args = parser.parse_args()
    repair(AUDIT/Path(args.world_id).name)


if __name__ == '__main__':
    main()
