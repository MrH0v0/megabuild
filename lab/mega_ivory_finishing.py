"""Stonework and landscape finishing layers for the accepted ivory city layout."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np
from scipy.ndimage import distance_transform_edt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import mega_ivory_city as city
from megabuild import grammar as g
from megabuild.anvil import AIR, Palette
from megabuild.audit import _Source, _base, _clearance
from megabuild.geometry import VoxelPatch

C, SITE = city.C, city.SITE
box, xyz = city.box, city.xyz
ASHLAR = {'smooth_quartz', 'quartz_bricks', 'calcite', 'white_concrete'}


def clearance(folder):
    """Earliest reserved clearance in each XZ column of the finished build."""
    ceiling = np.full((SITE[3]-SITE[0]+1, SITE[5]-SITE[2]+1), SITE[4]+1, dtype=np.int16)
    for entries in json.loads((folder/'features.json').read_text(encoding='utf-8')).values():
        for entry in entries:
            for (x, y, z), _ in entry.get('clearance_spans', ()):
                u, v = x-SITE[0], z-SITE[2]
                ceiling[u,v] = min(ceiling[u,v], y)
    return ceiling


def ravines(folder, land):
    """Extend sinuous banks into the straight cuts with irregular talus and low terraces."""
    patch = VoxelPatch()
    distance, nearest = distance_transform_edt(land.level < 0, return_indices=True)
    bank = land.height[tuple(nearest)]
    bank_level = land.level[tuple(nearest)]
    grade = land.height.copy()
    ceiling = clearance(folder)
    theta, radius = land.heading, land.radius
    ravine = np.zeros(grade.shape, bool)
    shelf = np.zeros(grade.shape, bool)
    for i, heading in enumerate(city.VALLEYS):
        angle = np.angle(np.exp(1j*(theta-heading)))
        offset = (8 + 25*np.sin(24*radius + i*1.7)
                  + 8*np.cos(13*radius-i))*np.sign(angle)
        reach = 43 + offset + 8*np.sin(44*radius + 2*i)
        mask = ((abs(angle) < .22) & (radius > .51) & (radius < .98)
                & land.rock & (land.level < 0) & (grade >= 7)
                & (distance <= reach) & (bank > grade+5))
        # Widen the lower shoulders, leaving an open thalweg. The inner head
        # becomes a cascade of erosion benches instead of a vertical wall.
        pad = np.maximum(0, (reach-distance)/reach)
        roll = bank - 4 - .55*distance - .015*distance**2
        sloped = grade + np.maximum(0, roll-grade)*np.minimum(1, 2.7*pad)
        step = 4 + i % 2
        top = np.minimum((sloped//step)*step, ceiling-2).astype(np.int16)
        # Short, variable-width shelves curve the urban edge in plan.
        lip = max(3, 7+i)
        bench = (mask & (distance < np.clip(reach*.49-7, lip, 25))
                 & (ceiling > bank+4) & (bank_level >= 0)
                 & (np.sin(18*radius + i*.86 + np.sign(angle)) > -.38))
        top = np.where(bench, bank, top)
        grade[mask] = np.maximum(grade[mask], top[mask])
        ravine |= mask
        shelf |= bench
    for u,v in np.argwhere(grade > land.height):
        x,z = int(u+SITE[0]),int(v+SITE[2])
        low,high = int(land.height[u,v]),int(grade[u,v])
        for y in range(high, low-1, -4):
            state = ('basalt[axis=y]', 'andesite', 'tuff', 'stone', 'stone')[
                (x//5*17 ^ z//7*23 ^ y//5*13) % 5]
            patch.paint((x,max(low,y-3),z,x,y,z),state)
        if shelf[u,v]:
            patch.put(x,high,z,'polished_andesite' if (u+3*v)%11 > 1 else 'polished_diorite')
        elif (u//3*17 ^ v//3*29)%17<4:
            patch.put(x,high,z,'moss_block')
    # Solid caps follow the actual intersections of each arcade and valley.
    from_cut = distance_transform_edt(land.level >= 0)
    for i, (_,_,_,_,y) in enumerate(city.TIERS):
        corners = ((land.level == i) & (land.height == y) & (land.inset[i] >= 0)
                   & (land.inset[i] < 18) & (from_cut < 8) & (radius > .52)
                   & (np.minimum.reduce([abs(np.angle(np.exp(1j*(theta-a)))) for a in city.VALLEYS]) < .21))
        for u,v in np.argwhere(corners):
            x,z = int(u+SITE[0]),int(v+SITE[2])
            if ceiling[u,v] <= y+6:
                continue
            foot = max(0, y-min(62,47+i*3)-2)
            patch.paint((x,foot,z,x,y,z),'quartz_bricks')
            for lift in (foot+3,y-28,y-3,y):
                patch.put(x,lift,z,'polished_diorite')
            if land.inset[i][u,v] <= 4 and from_cut[u,v] > 2:
                patch.paint((x,y+1,z,x,y+3,z),'bone_block')
    city.patch_layer(folder,'48_eroded_valleys',patch)
    land.height = grade
    land.rock = land.rock | ravine
    land.level[shelf] = bank_level[shelf]


def shoreline(patch, land):
    """Low, stepped cliff loggias retaining the natural headlands between bays."""
    for start,end in ((-320,-278),(-273,-236),(-223,-181),(-175,-130),(-117,-75),(-67,-13)):
        previous = None
        for z in range(start,end+1):
            grade = land.height[:,z+C-land.origin[1]]
            bank = int(np.flatnonzero(grade>=37)[-1])+land.origin[0]-C
            x = bank if previous is None else int(np.clip(bank, previous-1, previous+1))
            previous = x
            foot = 4
            step = min(z-start,end-z)
            height = 42 + min(5,step//3)*4 + (start%5-2)*2
            # The outward face steps back with each storey into the next rock shelf.
            for floor,top,outside in ((foot,23,x+14),(24,44,x+10),(45,height,x+5)):
                if floor>top:
                    continue
                for y in range(floor,top+1):
                    projection = outside - (y-floor)//8
                    patch.paint(box(x-16,y,z,projection,y,z),
                                'stone_bricks' if y<12 else 'quartz_bricks')
                bay=(z-start)%19-9
                if abs(bay)<7 and step>4:
                    crown=top-3+int(3*math.sqrt(max(0,1-(bay/7)**2)))
                    for y in range(floor+3,crown):
                        face=outside-(y-floor)//8
                        patch.paint(box(face-6,y,z,face,y,z),'air')
                    patch.put(*xyz(outside-(crown-floor)//8,crown,z),'bone_block')
                patch.paint(box(x-15,top,z,outside-(top-floor)//8,top,z),'polished_diorite')
            if step<4:
                patch.paint(box(x-12,38,z,x+8,height,z),'quartz_bricks')


def cheeks(folder, land, patch):
    """Retain the two sides of each ascent with seat walls and recessed masonry bays."""
    reserved = clearance(folder)
    for (start, start_y),(end,end_y) in zip(city.ROUTE,city.ROUTE[1:]):
        for z in range(end,start):
            deck = start_y + round((end_y-start_y)*(start-z)/(start-end))
            for side in (-1,1):
                jamb = 47 if 184<=z<=215 else 25
                # The face parallels the stair with wing returns at the portals.
                profile = range(jamb, jamb+30)
                candidates = [x for x in profile if (land.ground_at(C+side*x,C+z) or 0) >= deck+7]
                if not candidates:
                    continue
                x = candidates[0]
                inside = max(jamb-2,x-3)
                outside = x+5
                start_x,end_x = sorted((side*inside,side*outside))
                u = C+np.arange(start_x, end_x+1)-SITE[0]
                clearance_y = int(reserved[u,C+z-SITE[2]].min())
                slope = land.ground_at(C+side*x,C+z)
                # Ascending retaining tiers break up high embankments.
                top = min(slope,clearance_y-2,deck+110)
                if top<deck+4:
                    continue
                patch.paint(box(start_x,deck-2,z,end_x,top,z),'quartz_bricks')
                phase = (z+(side<0)*2)%15-7
                for y0 in range(deck-1, top-3, 16):
                    upper=min(top, y0+15)
                    h = upper-y0
                    a,b=sorted((side*inside,side*(inside+2)))
                    if h>=9 and abs(phase)<5:
                        crown = y0+max(5, h-3-abs(phase)//2)
                        patch.paint(box(a,y0+3,z,b,crown,z),'andesite')
                        patch.put(*xyz(side*(inside+1),crown+1,z),'bone_block')
                    if abs(phase)==5:
                        patch.paint(box(a,y0+1,z,b,upper,z),'quartz_pillar[axis=y]')
                    patch.paint(box(start_x,y0,z,end_x,y0,z),'polished_diorite')
                patch.paint(box(start_x,top,z,end_x,top,z),'polished_diorite')
                if top+1<clearance_y:
                    patch.put(*xyz(side*inside,top+1,z),
                              'bone_block' if z%15 in (0,1,14) else 'diorite_wall')
                if z%21==7:
                    tip=side*(inside-1)
                    if reserved[C+tip-SITE[0],C+z-SITE[2]]>deck+8:
                        patch.paint(box(min(tip,side*inside),deck+8,z,max(tip,side*inside),deck+8,z),
                                    'quartz_bricks')
                        patch.put(*xyz(tip,deck+7,z),'lantern[hanging=true]')
                if z%23 in range(7,13):
                    yy=deck+1
                    tip=side*(inside-1)
                    if reserved[C+tip-SITE[0],C+z-SITE[2]]>yy+4:
                        patch.put(*xyz(tip,yy-1,z),'quartz_bricks')
                        patch.put(*xyz(tip,yy,z),'moss_block')
                        if z%23==9:
                            patch.put(*xyz(tip,yy+1,z),'fern')
    # Square dressed end piers at the foreground side galleries of the middle portal.
    source=_Source(folder/'server'/'world')
    for side in (-1,1):
        for z in range(225,281):
            for x in range(28,86):
                point=xyz(side*x,238,z)
                if _base(source.state(*point)) not in ASHLAR|{'polished_diorite','polished_andesite'}:
                    continue
                seen=[source.state(*xyz(side*(x+d),232,z)) for d in (0,1,2)]
                if any(_base(value) in ASHLAR for value in seen):
                    continue
                if not any(_base(source.state(*xyz(side*x,y,z))) in ASHLAR for y in (213,221,229)):
                    continue
                # Fill the jamb only when it is a cut-ended bay near the road.
                if x<=39:
                    low=max(181,(land.ground_at(C+side*x,C+z) or 178)-2)
                    a,b=sorted((side*(x-1),side*(x+2)))
                    patch.paint(box(a,low,z,b,238,z),'quartz_bricks')


def portal_crown(patch):
    edge, south, north = 148, 18, -66
    patch.paint(box(-edge,731,north,edge,740,south),'air')
    for setback, low, high, material in (
        (0,730,733,'quartz_bricks'),(2,734,735,'polished_diorite'),
        (4,736,737,'bone_block'),(7,738,739,'quartz_bricks')):
        patch.paint(box(-153+setback,low,north-5+setback,153-setback,high,south+5-setback),material)
    for x in (-148,148):
        patch.paint(box(x-3,700,north,x+3,733,south),'quartz_bricks')
        for z in range(north+4,south-2,13):
            patch.paint(box(x-4,710,z-2,x+4,728,z+2),'bone_block')
            patch.paint(box(x-4,710,z-1,x+4,724,z+1),'polished_diorite')
    end = 144
    for z in (north+4,south-4):
        for x in range(-end,end+1):
            phase = (x+end)%16-8
            y = 741 + max(0,7-abs(phase))
            patch.paint(box(x,739,z-2,x,y,z+2),'quartz_bricks')
            if phase in (-8,0):
                patch.paint(box(x-1,742,z-1,x+1,y+1,z+1),'bone_block')
                patch.put(*xyz(x,y+2,z),'chiseled_quartz_block')
    # Replace the scattered tiny shoulder apertures with slender full-height blind bays.
    for face,sign in ((north,-1),(south,1)):
        for x in range(-139,140,14):
            if abs(x)<37:
                continue
            spring = 377 + g._arch_height(x,128,136,161) + 5 if abs(x)<=128 else 526
            lo = max(531,spring)
            if lo+18>=698:
                continue
            zz0,zz1=sorted((face-sign*3,face+sign*2))
            for dx in range(-4,5):
                sx=x+dx
                if abs(sx)<129:
                    base=max(lo,382+g._arch_height(sx,128,136,161))
                else:
                    base=lo
                if base>=698:
                    continue
                patch.paint(box(sx,base,zz0,sx,698,zz1),'quartz_bricks')
                h=696-abs(dx)*3
                if abs(dx)<4 and h>base+3:
                    patch.paint(box(sx,base+3,face,sx,h,face),'polished_diorite')
                    patch.put(*xyz(sx,h+1,face+sign),'bone_block')
                if abs(dx)==4:
                    patch.paint(box(sx,base,zz0,sx,697,zz1),'quartz_pillar[axis=y]')
            patch.paint(box(x-4,698,zz0,x+4,700,zz1),'bone_block')


def district_details(folder, patch):
    source = _Source(folder/'server'/'world')
    placements = json.loads((folder/'quarters.json').read_text(encoding='utf-8'))['placements']
    for index,(asset,x,y,z,turn) in enumerate(placements):
        w,d,levels,kind=city.HOUSES[asset]
        if turn%2:
            w,d=d,w
        roof=y+levels*9+1
        for u in range(x-w//2,x+w//2+1):
            for v in range(z-d//2,z+d//2+1):
                point=xyz(u,roof,v)
                if _base(source.state(*point)) in ASHLAR and source.state(*xyz(u,roof+1,v))==AIR:
                    lane=(u+v//7)%9 in (0,1) or (v+u//11)%13 in (0,1)
                    state='polished_diorite' if lane else 'polished_andesite'
                    if lane and (u+v)%11==2:
                        state='smooth_sandstone'
                    patch.put(*point,state)
        if index%3:
            continue
        axis=0 if abs(x)>abs(z) else 2
        sign=1 if (x if axis==0 else z)>0 else -1
        def at(depth,height,tangent=0):
            return xyz(x+sign*depth,y+height,z+tangent) if axis==0 else xyz(x+tangent,y+height,z+sign*depth)
        half=(w if axis==0 else d)//2
        tangent=(index*7)%7-3
        for depth in range(half+4,max(4,half-4),-1):
            if _base(source.state(*at(depth,15,tangent))) not in ASHLAR:
                continue
            if any(source.state(*at(depth+1,h,tangent))!=AIR for h in range(8,17)):
                continue
            patch.put(*at(depth+1,16,tangent),'quartz_bricks')
            for h in range(9,16):
                patch.put(*at(depth+1,h,tangent),'gold_block' if h in (9,13) else 'blue_concrete')
            if _base(source.state(*at(depth,16,tangent+3))) in ASHLAR:
                patch.put(*at(depth+1,16,tangent+3),'quartz_bricks')
                patch.put(*at(depth+1,15,tangent+3),'lantern[hanging=true]')
            break
        attachment={(0,1):'west',(0,-1):'east',(2,1):'north',(2,-1):'south'}[axis,sign]
        for tangent in (-6,5):
            for h in range(5,13):
                rear,front=at(half,h,tangent),at(half+1,h,tangent)
                if _base(source.state(*rear)) in ASHLAR and source.state(*front)==AIR and patch.state(*front) is None:
                    patch.put(*front,f'vine[{attachment}=true]')
        for tangent in range(-half+5,half-4):
            panes=[depth for depth in range(half,half-4,-1)
                   if _base(source.state(*at(depth,13,tangent)))=='blue_stained_glass_pane']
            if panes:
                patch.put(*at(panes[0]-1,13,tangent),'ochre_froglight')
                break


def remove_copper_tips(folder, patch):
    source = _Source(folder/'server'/'world')
    for origin, ids, palette in source.sections(SITE):
        copper = [n for n, value in enumerate(palette) if _base(value)=='waxed_cut_copper']
        for index in copper:
            for cell in np.argwhere(ids==index):
                x,y,z=map(int,cell+origin)
                if (_base(source.state(x,y-1,z))=='bone_block'
                    and all(source.state(*p)==AIR for p in ((x,y+1,z),(x+1,y,z),(x-1,y,z),(x,y,z+1),(x,y,z-1)))):
                    if patch.state(x,y,z) is None:
                        patch.put(x,y,z,'chiseled_quartz_block')


def lower_cliff_arcades(patch, land):
    """Attach short vaulted buttresses to the existing low rock shelves."""
    for start,end in ((-362,-327),(-323,-277),(-268,-217),(-205,-158),(-143,-92),(-76,-17),
                      (9,42),(51,83),(93,144),(157,209),(222,267),(274,315)):
        previous = None
        for z in range(start,end+1):
            coast=land.height[:,z+C-land.origin[1]]
            bank=int(np.flatnonzero(coast>=8)[-1])+land.origin[0]-C
            x=min(677,bank) if previous is None else int(np.clip(bank,previous-1,previous+1))
            x=min(x,677)
            previous=x
            along=min(z-start,end-z)
            phase=(z-start)%16-8
            height=21+min(6,along//2)*5+3*round(math.sin((z-start)/15))
            patch.paint(box(x-20,2,z,x,7,z),'polished_andesite')
            for y in range(8,height+1):
                face=x-(y//9)
                arch=15+round(13*math.sqrt(max(0,1-(phase/6)**2)))
                patch.paint(box(x-20,y,z,face,y,z),'quartz_bricks')
                if abs(phase)<6 and 4<along and 11<=y<arch<height-2:
                    patch.paint(box(face-7,y,z,face,y,z),'air')
                if (y==arch and abs(phase)<=6) or (abs(phase)==6 and 10<=y<=height-3):
                    patch.put(*xyz(face+1,y,z),'bone_block')
                if y in (10,17,26,32,height):
                    patch.paint(box(face-3,y,z,face,y,z),'polished_diorite')
            patch.paint(box(x-16,height+1,z,x-height//9,height+1,z),'polished_andesite')


def west_headwall(folder, patch, land):
    """Break the exposed ravine headwall into staggered, rounded rock ribs."""
    ox,oz=land.origin
    source=_Source(folder/'server'/'world')
    rock={'air','stone','andesite','tuff','basalt','moss_block','gravel','grass_block'}
    safe=clearance(folder)
    for x in range(-318,-209):
        for z in range(187,272):
            u,v=C+x-ox,C+z-oz
            foot=int(land.height[u,v])
            if land.level[u,v]>=0 or foot<18:
                continue
            noses=((x+243+(z-220)*.22)**2/53**2 + (z-220)**2/30**2,
                   (x+250-(z-248)*.24)**2/54**2 + (z-248)**2/32**2,
                   (x+280)**2/34**2 + (z-237)**2/20**2)
            shape=max(227-135*noses[0],217-130*noses[1],205-128*noses[2])
            crown=min(int(safe[u,v])-2,4*math.floor((shape+5*math.sin(x*.16+z*.21))/4))
            if crown<=foot+2:
                continue
            for y in range(foot+1,crown+1):
                point=xyz(x,y,z)
                state=_base(source.state(*point))
                if state not in rock and not state.endswith('_leaves'):
                    continue
                slab=('andesite','basalt[axis=y]','tuff','stone')
                material=slab[(x//7*17 ^ z//5*13 ^ y//5*19)%len(slab)]
                if y==crown and (x//3*13 ^ z//3*17)%11<3:
                    material='moss_block'
                patch.put(*point,material)


def processional_returns(folder, patch):
    """Wrap the exposed forward returns of the tall fountain landing."""
    source=_Source(folder/'server'/'world')
    for side in (-1,1):
        for x in range(27,79):
            u=side*x
            phase=(x-27)%16-8
            face=271 + int(x<38 or x%16 in (0,1))
            patch.paint(box(u,177,266,u,237,face),'quartz_bricks')
            for base,top in ((180,205),(209,233)):
                crown=top-2-abs(phase)//2
                if abs(phase)<6:
                    patch.paint(box(u,base+3,face-2,u,crown,face),'air')
                    patch.put(*xyz(u,crown+1,face),'bone_block')
                    patch.paint(box(u,base+3,face-3,u,crown-1,face-3),'smooth_sandstone')
                    if phase==0:
                        patch.put(*xyz(u,crown-1,face-1),'lantern[hanging=true]')
                if abs(phase)==6 or x in (27,78):
                    patch.paint(box(u,base,face,u,top,face+1),'quartz_pillar[axis=y]')
                patch.paint(box(u,base,266,u,base,face),'polished_diorite')
            patch.paint(box(u,235,266,u,237,face),'polished_diorite')
            patch.put(*xyz(u,238,face),'bone_block' if x%16 in (0,1) else 'diorite_wall')
        for x in range(39,76):
            for z in range(377,421):
                u=side*x
                for y in (177,178,179,186,187):
                    point=xyz(u,y,z)
                    if (_base(source.state(*point)) in ASHLAR and source.state(*xyz(u,y+1,z))==AIR
                            and _base(source.state(*xyz(u,y-1,z))) in ASHLAR):
                        row=(x+z//2)%11
                        patch.put(*point,'polished_andesite' if row>2 else 'polished_diorite')


def close_details(folder):
    if (folder/'51_final_returns-write.json').is_file():
        city.stage(folder,'51_final_returns',iter(()),Palette())
    patch=VoxelPatch()
    land=city.Ridge()
    lower_cliff_arcades(patch,land)
    west_headwall(folder,patch,land)
    processional_returns(folder,patch)
    # Extend the crown courses through the end piers. The return moulding
    # carries the same rhythm across the two shorter elevations.
    for x in (-151,151):
        for y in (704,710,717,724,729):
            a,b=sorted((x,x+int(math.copysign(2,x))))
            patch.paint(box(a,y,-66,b,y,18),'polished_diorite')
    # Remove the first-pass float ribbons and any vine that crosses a
    # registered opening. Every other obstruction remains an audit error.
    for z in (-68,20):
        patch.paint(box(-143,740,z,143,741,z),AIR)
    source=_Source(folder/'server'/'world')
    groups=json.loads((folder/'features.json').read_text(encoding='utf-8'))
    for entries in groups.values():
        for entry in entries:
            spans=entry.get('clearance_spans',())
            for x,y,z in _clearance(source,spans):
                if _base(source.state(x,y,z))=='vine':
                    patch.put(x,y,z,AIR)
    city.patch_layer(folder,'51_final_returns',patch)


def refine(folder):
    land=city.Ridge()
    if (folder/'49_gothic_finishing-write.json').is_file():
        city.stage(folder,'49_gothic_finishing',iter(()),Palette())
    city.stage(folder,'50_water_and_groves',iter(()),Palette())
    city.patch_layer(folder,'10_curved_promenades',city.paving(land,weathered=True))
    city.polish(folder,shoreline=shoreline)
    ravines(folder,land)
    patch=VoxelPatch()
    cheeks(folder,land,patch)
    portal_crown(patch)
    district_details(folder,patch)
    remove_copper_tips(folder,patch)
    city.patch_layer(folder,'49_gothic_finishing',patch)
    city.landscape(folder,land)
    close_details(folder)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('refine','close','gate','draft','software','chunky','finish'))
    parser.add_argument('--id',required=True)
    parser.add_argument('--view',nargs='+')
    options=parser.parse_args()
    folder=city.AUDIT/Path(options.id).name
    if not (folder/'site.json').is_file():
        parser.error('Provide an existing isolated worksite')
    if options.action in ('draft','software','chunky'):
        city.review(folder,options.action,options.view or (),final_light=True)
    else:
        {'refine':refine,'close':close_details,'gate':lambda p:city.check(p,True),'finish':city.finish}[options.action](folder)


if __name__=='__main__':
    main()
