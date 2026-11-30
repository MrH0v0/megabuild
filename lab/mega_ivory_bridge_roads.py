"""Connect the two old viaducts to graded paths on rocky outer spurs."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from heapq import heapify, heappop, heappush
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.mega_ivory_access import RIM, SIDES, cardinal_path, grade_walk
from lab.mega_runtime import AUDIT
from megabuild.anvil import AIR
from megabuild.audit import DECORATIONS, _AIR, _Source, _base, _obstacle_palette
from megabuild.geometry import VoxelPatch
from megabuild.terrain import fbm
from mcp_minecraft.mc import split_state


LAYER = '64_exterior_bridge_roads'
DECK_Y = 82
STEPS = ((1, 0), (-1, 0), (0, 1), (0, -1))
STONE = frozenset(('andesite', 'tuff', 'stone', 'gravel', 'grass_block', 'moss_block', 'coarse_dirt'))
NON_FLOOR = _AIR | {state for state in DECORATIONS if not state.startswith('*')}


@dataclass(frozen=True)
class Bridge:
    name: str
    bearing: float
    trail: tuple
    ridges: tuple


BRIDGES = (
    Bridge('southwest', 2.31,
           ((7617, 8601), (7613, 8612), (7611, 8623), (7616, 8637),
            (7628, 8651), (7645, 8660), (7661, 8671), (7667, 8686), (7667, 8703)),
           ((7614, 8616, 27, 37, 84), (7638, 8642, 48, 54, 108),
            (7673, 8674, 49, 55, 110), (7681, 8714, 35, 39, 80))),
    Bridge('northeast', 5.65,
           ((8701, 7880), (8704, 7870), (8714, 7859), (8728, 7847),
            (8735, 7834), (8731, 7820), (8721, 7808), (8726, 7795), (8743, 7787)),
           ((8709, 7868, 33, 32, 83), (8735, 7838, 46, 49, 105),
            (8751, 7808, 48, 51, 113), (8757, 7779, 37, 39, 93))),
)


def _envelope(area, seeds):
    """Minimum prescribed height plus walking distance on a ribbon."""
    distance = dict(seeds)
    queue = [(y, p) for p, y in seeds.items()]
    heapify(queue)
    while queue:
        y, point = heappop(queue)
        if distance[point] != y:
            continue
        x, z = point
        for dx, dz in STEPS:
            neighbor = x+dx, z+dz
            if neighbor in area and y+1 < distance.get(neighbor, math.inf):
                distance[neighbor] = y+1
                heappush(queue, (y+1, neighbor))
    return distance


def grade_ribbon(preferred, anchors):
    """Fit every side of a turn, with no two adjacent treads over one apart."""
    upper = _envelope(preferred, anchors)
    negative_lower = _envelope(preferred, {p: -h for p, h in anchors.items()})
    if len(upper) != len(preferred) or any(upper[p] < -negative_lower[p] for p in preferred):
        raise ValueError('The road cannot reach all its landings at one-block grade')
    low = _envelope(preferred, {p: -h for p, h in preferred.items()})
    high = _envelope(preferred, preferred)
    return {p: max(-negative_lower[p], min(upper[p], (high[p]-low[p])//2)) for p in preferred}


def _curve(points):
    """Use the old bridge tangent at the first turn, then round the trail bends."""
    extended = np.array((points[0], *points, points[-1]), dtype=float)
    for a, b, c, d in zip(extended, extended[1:], extended[2:], extended[3:]):
        for t in np.linspace(0, 1, 40, endpoint=False):
            yield .5*((2*b)+(-a+c)*t+(2*a-5*b+4*c-d)*t*t+(-a+3*b-3*c+d)*t*t*t)
    yield points[-1]


def _terrain(spec, land):
    x0 = min(x-rx for x,z,rx,rz,h in spec.ridges)-4
    x1 = max(x+rx for x,z,rx,rz,h in spec.ridges)+4
    z0 = min(z-rz for x,z,rx,rz,h in spec.ridges)-4
    z1 = max(z+rz for x,z,rx,rz,h in spec.ridges)+4
    x,z = np.ogrid[x0:x1+1, z0:z1+1]
    raw = np.zeros((x.size, z.size))
    for cx,cz,rx,rz,peak in spec.ridges:
        # Unequal ridges overlap at their toes and keep the short valley below.
        q = ((x-cx)/rx)**2 + ((z-cz)/rz)**2
        raw = np.maximum(raw, peak*np.maximum(0, 1-q)**.78)
    u,v = x-land.origin[0], z-land.origin[1]
    if not (u.min() >= 0 and v.min() >= 0 and u.max() < land.height.shape[0]
            and v.max() < land.height.shape[1]):
        raise ValueError(f'{spec.name} spur leaves the declared site')
    radius = land.grid.radius[u,v]
    raw += 10*fbm(x/17, z/19, seed=224, octaves=3)*np.minimum(1, raw/14)
    # Blend with the existing bank beyond the last live arch, without filling
    # the ravine or hiding the older stone wing walls.
    raw *= np.clip((radius-544)/9, 0, 1)
    height = np.floor(raw).astype(int)
    return {(int(a+x0),int(b+z0)):int(height[a,b]) for a,b in np.argwhere(height>=2)}


def _floor(source, x, z):
    for y in (DECK_Y, DECK_Y-1):
        if walk_issues(source, (x,y,z)) == ():
            return y
    raise ValueError(f'Existing bridge deck is blocked at {x}, {z}')


def blend_shoulders(natural, floors, protected, radius_at):
    """Batter the uphill cut and support the downhill edge with graded rock."""
    closest = {}
    for (x,z),y in floors.items():
        for dx in range(-9,10):
            for dz in range(-9,10):
                distance = dx*dx+dz*dz
                p = x+dx,z+dz
                if distance>81 or p in protected or p in floors:
                    continue
                prior = closest.get(p)
                if prior is None or distance<prior[0]:
                    closest[p] = distance,y
    for (x,z),(distance,y) in closest.items():
        if radius_at(x,z)<549:
            continue
        reach = math.sqrt(distance)
        lower = y-1-round(2*reach**1.2)
        upper = y+1+round(1.8*reach)
        top = max(lower, min(upper, natural.get((x,z),0)))
        if top>=2:
            natural[x,z] = top


def walk_issues(source, point):
    """Check an actual standing surface, its support, and four blocks of headroom."""
    x,y,z = point
    issues = []
    floor = (_base(source.state(x,k,z)) for k in (y,y-1))
    if any(b in NON_FLOOR or b.endswith(('_wall','_fence','_leaves','_pane')) for b in floor):
        issues.append('floor_or_support')
    if any(_obstacle_palette(tuple(source.state(x,k,z) for k in range(y+1,y+5)))):
        issues.append('headroom')
    return tuple(issues)


def stair_directions(path):
    """The high step needs the low face toward the approaching player."""
    result = {}
    for a,b in zip(path,path[1:]):
        if a[1] == b[1]:
            continue
        high,low = (a,b) if a[1]>b[1] else (b,a)
        point = high[0],high[2]
        facing = SIDES[high[0]-low[0],high[2]-low[2]]
        if point in result and result[point]!=facing:
            raise ValueError(f'One raised tread at {point} cannot face two lower approaches')
        result[point] = facing
    return result


def _route(spec, land, source, patch):
    from lab.mega_ivory_urban import C, PLAN, place_tree
    from megabuild.grammar import foliage_cluster

    def bridge_point(radius):
        return tuple(C+v for v in PLAN.point(radius, spec.bearing+.026*math.sin((radius-511)/18)))

    # Include the already-built city-side landing and span in the audit.
    native = cardinal_path(bridge_point(r) for r in np.linspace(RIM, 552, 400))
    walk = {(x+a,z+b) for x,z in native for a in range(-2,3) for b in range(-2,3) if a*a+b*b<=4}
    old_floors = {(x,z):_floor(source,x,z) for x,z in sorted(walk)}
    deck_edge = next(x for x,z in native if old_floors[x,z]==DECK_Y)
    travel = 1 if native[-1][0]>native[0][0] else -1
    native_floors = {
        (x,z):DECK_Y if ((x-deck_edge)*travel>=0
                        and land.grid.radius[x-land.origin[0],z-land.origin[1]]>=517) else y
        for (x,z),y in old_floors.items()
    }
    approach = [(x,native_floors[x,z],z) for x,z in native]
    trail = cardinal_path(_curve((native[-1], *spec.trail)))
    natural = _terrain(spec, land)
    native_height = lambda x,z: int(land.height[x-land.origin[0],z-land.origin[1]])
    ground = lambda x,z: max(natural.get((x,z), -1), native_height(x,z))
    end = trail[-1]
    end_height = ground(*end)
    if end_height < 20:
        raise ValueError(f'{spec.name} road does not finish on the mountain')

    flat = next(i for i, p in enumerate(trail) if p == spec.trail[0])
    desired = [ground(x,z) for x,z in trail]
    desired = grade_walk(desired, [(0, DECK_Y), (flat+3, DECK_Y),
                                  (len(trail)-1, end_height)])
    preferred = {}
    distances = {}
    for i,(x,z) in enumerate(trail):
        width = 2 if i<flat-1 else 5 if i<=flat+7 else 3
        for a in range(-width,width+1):
            for b in range(-width,width+1):
                if a*a+b*b>width*width:
                    continue
                p = x+a,z+b
                if a*a+b*b < distances.get(p, math.inf):
                    preferred[p], distances[p] = desired[i], a*a+b*b
    for p in trail[:flat+1]:
        preferred[p] = DECK_Y
    fixed = {p:y for p,y in native_floors.items() if p in preferred}
    fixed.update({p: DECK_Y for p in trail[:flat+1]})
    fixed[end] = end_height
    floors = grade_ribbon(preferred, fixed)
    path = approach[:-1] + [(x,floors[x,z],z) for x,z in trail]
    center_stairs = stair_directions(path)
    blend_shoulders(natural,floors,native_floors,
                    lambda x,z: land.grid.radius[x-land.origin[0],z-land.origin[1]])

    # The old abutment remains below its deck. Clamp the new rock only where
    # the cut and its breathing room actually need to meet the travelled tread.
    for (x,z),top in natural.items():
        y = floors.get((x,z), native_floors.get((x,z)))
        if y is not None:
            top = min(top, y-1)
        old = native_height(x,z)
        if top<=old:
            continue
        first = max(0, old+1)
        material = ('andesite','tuff','stone')[(x//5*13 ^ z//7*17)%3]
        patch.paint((x,first,z,x,top,z), material)
        if y is None and (x//3*17^z//3*7)%31<11:
            patch.put(x,top,z,'moss_block' if (x//3+z//3)%4 else 'coarse_dirt')
    for (x,z),y in native_floors.items():
        if (x,z) in floors:
            continue
        # Tie the bridge visibly to the gate approach. Put the transition
        # stair on the high tread so the player meets its low half first.
        if y==DECK_Y-1:
            state = 'smooth_sandstone'
        else:
            adjoin = [(dx,dz) for dx,dz in STEPS if native_floors.get((x-dx,z-dz))==y-1]
            facing = center_stairs.get((x,z),SIDES[adjoin[0]] if adjoin else None)
            radius = land.grid.radius[x-land.origin[0],z-land.origin[1]]
            stone = 'polished_diorite' if radius>=548 else 'smooth_sandstone'
            state = f'sandstone_stairs[facing={facing},half=bottom]' if facing else stone
        patch.put(x,y,z,state)
    spans = []
    for (x,z), y in floors.items():
        old = native_height(x,z)
        bottom = min(y-2, max(0, min(old, ground(x,z))-1))
        patch.paint((x,bottom,z,x,y-1,z),'tuff')
        rises = [(dx,dz) for dx,dz in STEPS if floors.get((x-dx,z-dz))==y-1]
        facing = center_stairs.get((x,z),SIDES[rises[0]] if rises else None)
        if facing:
            surface = f'andesite_stairs[facing={facing},half=bottom]'
        elif distances.get((x,z),0)>3 and (x+z)%5==0:
            surface = 'gravel'
        else:
            surface = 'polished_andesite' if (x//4+z//5)%4 else 'andesite'
        patch.put(x,y,z,surface)
        high = max(y+4, old+2)
        patch.paint((x,y+1,z,x,high,z),AIR)
        spans.append(((x,y+1,z),(x,high,z)))

    # Follow untouched columns on the new rocky shoulder beyond the paved end.
    exit_cells = _mountain_exit(trail, floors, ground)
    path.extend(exit_cells)
    guard = set(floors)|set(native_floors)|{(x,z) for x,_,z in exit_cells}
    planted = {(x+a,z+b) for x,z in guard for a in range(-7,8) for b in range(-7,8)}
    for (x,z),top in natural.items():
        if x%12!=0 or z%11!=0 or (x,z) in planted or top<18 or top<=native_height(x,z):
            continue
        if max(abs(top-ground(x+a,z+b)) for a,b in STEPS)<=2:
            tree = foliage_cluster(x*17+z,1,radius=0,height=5+(x+z)%4,species='cypress',palette=patch.palette)
            place_tree(patch,tree,(x,top+1,z))
    all_floors = native_floors|floors
    feature = {'kind':'stairs','name':f'{spec.name}-bridge-to-mountain','cells':path,
               'treads':[(p,p) for p in path], 'landings':[(x,y,z) for (x,z),y in all_floors.items()],
               'clearance_spans':spans+[((x,y+1,z),(x,y+4,z)) for (x,z),y in native_floors.items()
                                        if (x,z) not in floors]}
    tail = (spec.trail[0][0],DECK_Y,spec.trail[0][1])
    report = {'route':spec.name,'city_head':approach[0],'deck_start':next(p for p in approach if p[1]==82),
              'bridge_tail':tail,'road_landing':path[-len(exit_cells)-1],
              'mountain_road_exit':path[-1], 'approach_cells':len(approach),
              'bridge_lane_columns':len(native_floors),'slope_columns':len(floors),
              'natural_exit_cells':len(exit_cells), 'centerline_cells':len(path)}
    report['centerline_steps'] = len(center_stairs)
    return feature, report


def _mountain_exit(trail, floors, ground):
    # Continue generally outward, with a small latitude for rough rock.
    x,z = trail[-1]
    former = trail[-12]
    ahead = (x-former[0],z-former[1])
    queue = [(x,z)]
    parents = {(x,z):None}
    for point in queue:
        u,v = point
        if math.hypot(u-x,v-z)>=15:
            path=[]
            while parents[point] is not None:
                a,b = point
                path.append((a, floors.get(point,ground(a,b)), b))
                point = parents[point]
            return path[::-1]
        y = floors.get(point,ground(u,v))
        for dx,dz in STEPS:
            p = u+dx,v+dz
            xx,zz = p
            if p not in parents and (xx-x)*ahead[0]+(zz-z)*ahead[1]>0 and abs(
                    floors.get(p,ground(xx,zz))-y)<=1:
                parents[p] = point
                queue.append(p)
    raise ValueError('The last paved tread does not reach a walkable mountain shoulder')


def check_routes(source, features):
    result = []
    for f in features:
        path = [tuple(p) for p in f['cells']]
        floors = {(x,z):y for x,y,z in f['landings']}
        if any(abs(a[0]-b[0])+abs(a[2]-b[2])!=1 or abs(a[1]-b[1])>1 for a,b in zip(path,path[1:])):
            raise ValueError(f'{f["name"]} has a broken centerline')
        for (x,z),y in floors.items():
            if any(abs(y-floors[q])>1 for q in ((x+1,z),(x,z+1)) if q in floors):
                raise ValueError(f'{f["name"]} has a cross-slope drop at {(x,y,z)}')
        checked = set(path)|{(x,y,z) for (x,z),y in floors.items()}
        for p in sorted(checked):
            if issues := walk_issues(source,p):
                raise ValueError(f'{f["name"]} {p}: {issues}')
        unpaved = next(i for i,(x,_,z) in enumerate(path) if (x,z) not in floors)
        for (x,z),facing in stair_directions(path[:unpaved]).items():
            state = source.state(x,floors[x,z],z)
            _,props = split_state(state)
            # In 26.3 the saved palette can omit the default stair properties.
            if (not _base(state).endswith('_stairs') or props.get('facing','north')!=facing
                    or props.get('half','bottom')!='bottom'):
                raise ValueError(f'{f["name"]} has an incorrect transition stair at {x}, {z}')
        if _base(source.state(*path[-1])) not in STONE:
            raise ValueError(f'{f["name"]} ends before the natural shoulder')
        result.append({'name':f['name'],'checked':len(checked),'endpoint':path[-1]})
    return result


def build(folder):
    import json
    from lab.mega_ivory_access import ROUTES
    from lab.mega_ivory_urban import RingTerrain
    from megabuild.mcp_server import _json, _store

    land = RingTerrain()
    source = _Source(folder/'server/world')
    patch = VoxelPatch()
    features, reports = zip(*(_route(spec,land,source,patch) for spec in BRIDGES))
    store = _store(folder)
    site_path = folder/'site.json'
    site = json.loads(site_path.read_text(encoding='utf-8'))
    ring = next(f for f in site['features'][ROUTES] if f['name']=='inner-fortification-walk')
    entrances = set(map(tuple,ring['cells']))
    if any(r['city_head'] not in entrances for r in reports):
        raise ValueError('A bridge head does not join the walk inside the city wall')
    result = store.commit_site(site_path,_json,name=LAYER,sections=patch,palette=patch.palette,
                               terrain=None,features=list(features),rollback=None)
    checks = check_routes(_Source(folder/'server/world'),features)
    _json(folder/'bridge-walks.json',{'build':list(reports),'route_checks':checks})
    return result, checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('world_id')
    args = parser.parse_args()
    print(build(AUDIT/Path(args.world_id).name))


if __name__ == '__main__':
    main()
