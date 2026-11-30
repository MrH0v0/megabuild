"""Recompose the outer city around an unchanged architectural core."""
from __future__ import annotations

import argparse
from collections import deque
from dataclasses import replace
import json
import math
from pathlib import Path
import sqlite3
import sys
import zlib

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import mega_ivory_city as city
from megabuild import grammar as grammar
from megabuild.anvil import AIR, SECTION_SHAPE, UNSET, Palette, SparseSection
from megabuild.audit import DECORATIONS, _AIR, _Source, _base
from megabuild.geometry import VoxelPatch
from megabuild.mcp_server import _json
from megabuild.urban import PolarPlan, RoundPlaza

C = city.C
SITE = (city.SITE[0],0,C-599,city.SITE[3],city.SITE[4],C+596)
RINGS = (226, 284, 343, 399, 454, 508)
RADIALS = (0, .82, math.pi/2, 2.31, math.pi, 3.82, 3*math.pi/2, 5.65)
CIRCLES = (RoundPlaza(0,481,43),RoundPlaza(0,294,73))
NETWORK = PolarPlan((0,-8), RINGS, RADIALS, scale=(1.085,1.11), taper=.215, shoulder=.125,sweep=.145,
                    ring_width=8.5, radial_widths=(28,11,32,12,26,11,18,12),
                    sector_frontages=(63,58,42,44,56,57,42,48), parcel_frontage=49)
FORUMS = tuple(RoundPlaza(*NETWORK.point(r,a),width)
               for r,a,width in ((428,.54,27),(372,2.04,23),(315,3.99,23),(426,5.17,25)))
PLAN = replace(NETWORK,plazas=CIRCLES+FORUMS)
GRADES = np.array((303,238,179,131,81),dtype=np.int16)


def historic_core(x,z):
    width = np.select(((z>=468), (z>=350), (z>=249), (z>=151), (z>=84)),
                      (29,84,68,112,40), default=24)
    axis = (abs(x)<=width) & (z>=73) & (z<=540)
    palace = (abs(x)<=229) & (z>=-233) & (z<=86)
    return axis | palace


class RingTerrain(city.Ridge):
    def __init__(self):
        super().__init__(SITE)
        x,z=self.x,self.z
        self.grid = grid = PLAN.raster(x,z)
        radius, angle = grid.radius,grid.bearing
        self.locked = historic_core(x,z) | (self.level==5) | (radius < RINGS[0]+2)
        protected = self.locked
        foundation = np.searchsorted(np.array(RINGS[1:-1])-4.9,radius)
        height = GRADES[foundation]
        edge = (radius <= RINGS[-1]+14) & ~protected
        old = self.height
        self.height = np.where(edge,height,old).astype(np.int16)
        top_band = (4-foundation).astype(np.int8)
        self.level = np.where(edge,top_band,self.level)
        # Rings lie on the lower bank. The radial stairs cut a single corridor
        # through each escarpment and meet the ring walkway at its own level.
        spline = np.interp(radius,(220,280,340,397,452,523),(303,238,179,131,81,81))
        ramp = grid.radial & edge
        # Continuous gradient in the direction of travel, with broad landings.
        for bound,ground in zip(RINGS[1:],(238,179,131,81,81)):
            spline=np.where(abs(radius-bound)<=4,ground,spline)
        self.height[ramp]=np.rint(spline[ramp]).astype(np.int16)
        for node,grade in zip(CIRCLES+FORUMS,(81,179,131,179,238,131),strict=True):
            inside=((x-node.x)**2+(z-node.z)**2<=node.radius**2)&~protected
            self.height[inside]=grade
        # Two meanders are outside the fortified plateau.
        rim=546+8*city.fbm(x/73,z/69,seed=476,octaves=3)
        direction=(z-PLAN.center[1])/PLAN.scale[1]/np.maximum(radius,.01)
        end=np.where(direction>0,SITE[5]-C-PLAN.center[1],PLAN.center[1]-(SITE[2]-C))
        limit=(end-7)/PLAN.scale[1]
        rim=np.minimum(rim,limit/np.maximum(.001,abs(direction)))
        fall=np.clip((rim-radius)/np.maximum(rim-521,1),0,1)
        rock_height=5+75*fall**.85+7*city.fbm(x/27,z/32,seed=332,octaves=3)
        outside=(radius>522)&~protected
        self.height[outside]=np.where(radius<=rim,np.maximum(4,rock_height),-1)[outside]
        for bearing in (2.31,5.65):
            course=bearing + .032*np.sin((radius-513)/12)
            cross=radius*np.angle(np.exp(1j*(angle-course)))
            cut=(radius>519)&(radius<552)&(abs(cross)<32)&(self.height>=0)&~protected
            depth=np.maximum(5,24+.035*cross**2+5*np.sin(radius*.55))
            self.height[cut]=np.minimum(self.height[cut],depth[cut])
            landing=(radius>=547)&(radius<=555)&(abs(cross)<14)&~protected
            self.height[landing]=np.maximum(self.height[landing],40)
        self.rock=(self.level < 0) | (radius>521)
        for i,r in enumerate(reversed(RINGS[1:])):
            self.inset[i] = np.where(edge, r-5-radius, self.inset[i]).astype(np.float32)
        self.inset[0] = np.where(edge, RINGS[-1]+14-radius, self.inset[0]).astype(np.float32)
        # Allow a tier arcade only under its original, level bench. On a
        # ramp the same arc would hollow out the support below the tread.
        for i,(*_,y) in enumerate(city.TIERS):
            self.inset[i][edge&(self.height!=y)]=-1
        # No original freestanding frontage is allowed outside its surviving tier.
        self.level = np.where((radius>RINGS[-1]+14)&~protected,-1,self.level)
        self.building, self.garden = grid.courtyard(16)
        self.building &= ~protected & (radius>230)
        self.garden &= ~protected
        self.ward=(grid.bearing//(math.pi/2)).astype(np.int8)

    def roof(self):
        profile=self.grid.perimeter_wings(16,stories=(3,4,5),floor_height=6,ridge_height=5)
        taller_wings=(self.grid.parcel%5==1)&(self.grid.depth<7)
        wings=np.where(self.grid.depth<self.grid.frontage,1,0)
        tops=profile.height + taller_wings*4 + np.where(self.ward==1,wings*4,
                       np.where(self.ward==2,-wings*2,np.where(self.ward==3,(1-wings)*3,2)))
        return profile,tops


def clear_old_layers(folder):
    engine=city.store(folder)
    keep=('10_curved_promenades','30_hubs','47_reviewed_stonework','49_gothic_finishing',
          '51_final_returns','50_water_and_groves')
    empty=[*(f'2{i}_quarters' for i in range(5)),'35_ravine_bridges','48_eroded_valleys',
           '52_radial_quarters','53_water_and_fortification','54_gardens','55_detached_trims',
           '56_boulevard_gardens','57_processional_mosaic']
    for name in empty:
        engine.replace_layer(name,iter(()),Palette())
    baseline=json.loads((folder/'core-layer-versions.json').read_text(encoding='utf8')) if (
        folder/'core-layer-versions.json').exists() else {}
    with sqlite3.connect(folder/'layers.sqlite3') as db:
        if not baseline:
            baseline=dict(db.execute('SELECT name,version FROM layers'))
            _json(folder/'core-layer-versions.json',baseline)
        palette=Palette(state for state, in db.execute('SELECT state FROM palette ORDER BY id'))
        for name in keep:
            rows=db.execute('SELECT cx,cz,sy,blocks FROM patches WHERE version=?',(baseline[name],)).fetchall()
            def retained():
                for cx,cz,sy,packed in rows:
                    x,y,z=np.ogrid[cx*16-C:cx*16-C+16,sy*16:sy*16+16,cz*16-C:cz*16-C+16]
                    mask=historic_core(x,z)
                    middle_loggias=(abs(x)>=44)&(z>=251)&(z<=335)&(y>=180)&(y<=240)
                    if name=='30_hubs':
                        mask=~middle_loggias
                    if name=='49_gothic_finishing':
                        mask=mask & ~middle_loggias
                    if name=='50_water_and_groves':
                        mask=mask & (y>=375)
                    if not mask.any():
                        continue
                    ids=np.frombuffer(zlib.decompress(packed),dtype='<u2').reshape(SECTION_SHAPE)
                    values=np.where(mask,ids,UNSET).astype(np.uint16)
                    if (values!=UNSET).any():
                        yield SparseSection(cx,sy,cz,values)
            engine.replace_layer(name,retained(),palette)
    print('Cleared former quarters and four bridge layers',engine.commit(),flush=True)


def quarter_sections(land,palette):
    ox,oz=land.origin
    grid=land.grid
    plot=np.where(land.building,grid.parcel,0)
    plan_x,plan_z=np.broadcast_arrays(land.x,land.z)
    profile,roof_rel=land.roof()
    # Roofs follow the parcel's tangent all the way around the garden. Each wing
    # gets its own height and a short ridged section, its windows share the floors.
    wall_edge=profile.facade
    face_phase=profile.along_face + np.where(grid.depth<grid.frontage,0,(grid.parcel%5)*6)
    bay=np.floor(face_phase).astype(int)%9
    road=grid.pavement&(grid.radius>=226)&(grid.radius<=512)&~land.locked
    verge=(grid.radius>512)&(grid.radius<522)&~land.locked
    median=grid.ring&~grid.radial&~grid.plaza&(grid.depth>-1.6)&(grid.radius>231)&~land.locked
    greenspace=land.garden|verge|median
    road &= ~median
    arterial=np.full(grid.radius.shape,np.inf)
    for bearing,width in zip(PLAN.radials,PLAN.radial_widths):
        delta=grid.bearing-bearing
        distance=np.where(np.cos(delta)>0,abs(grid.radius*np.sin(delta)),np.inf)
        arterial=np.minimum(arterial,abs(distance-(width/2-1)))
    edge=np.select((grid.ring,grid.radial,grid.lane),
                   (abs(grid.depth+4-3),arterial,grid.frontage+1.9),default=4)
    white, shell, pale, trim, tile, glass, garden = map(palette.id,(
        'smooth_quartz','quartz_bricks','calcite','polished_diorite','smooth_sandstone',
        'blue_stained_glass','moss_block'))
    for cx in range(SITE[0]//16,SITE[3]//16+1):
        for cz in range(SITE[2]//16,SITE[5]//16+1):
            x0,z0=max(ox,cx*16),max(oz,cz*16)
            xe,ze=min(SITE[3]+1,cx*16+16),min(SITE[5]+1,cz*16+16)
            a=np.s_[x0-ox:xe-ox,z0-oz:ze-oz]
            local=np.s_[x0%16:x0%16+xe-x0,:,z0%16:z0%16+ze-z0]
            built=land.building[a][:,None,:]
            green=greenspace[a][:,None,:]
            paved=road[a][:,None,:]
            if not (built|green|paved).any():
                continue
            base=land.height[a][:,None,:]
            upper=roof_rel[a][:,None,:]
            exposed=wall_edge[a][:,None,:]
            windows=bay[a][:,None,:]
            ward=land.ward[a][:,None,:]
            for sy in range(int(base.min())//16,(int((base+upper).max())+2)//16+1):
                y=np.arange(sy*16,sy*16+16)[None,:,None]-base
                ids=np.full(np.broadcast_shapes(y.shape,built.shape),UNSET,np.uint16)
                soil=(y==0)&green
                ids[soil]=garden
                at_grade=(y==0)&paved
                road_trim=(edge[a][:,None,:]<.80)|((plan_x[a][:,None,:]//4+plan_z[a][:,None,:]//4)%13==0)
                ids[at_grade]=np.broadcast_to(np.where(road_trim,trim,tile),ids.shape)[at_grade]
                footprint=built&(y>=0)&(y<=upper)
                if footprint.any():
                    ids[footprint]=0
                    courses=(y%8==0)|(y<2)|(y>=upper-2)
                    veneer=exposed | courses
                    body=footprint & veneer
                    colors=np.where(y>=upper-2,np.where((plot[a][:,None,:]%9==1)&(ward>=2),trim,
                                        np.where((y+plot[a][:,None,:])%(5-ward%2)==0,tile,
                                                 np.where(ward==0,white,pale))),
                                    np.where((y%8==0)|(windows==0),shell,white))
                    ids[body]=np.broadcast_to(colors,ids.shape)[body]
                    apertures=footprint&exposed&(y>2)&(y<upper-3)&(windows>=2)&(windows<=6)
                    pier_arch=(y<8)&(y<=7-abs(windows-4))
                    ids[apertures&pier_arch]=0
                    ids[apertures&(y>=9)&(y%8>=3)&(y%8<=6)&(abs(windows-4)<=1)]=glass
                if (ids!=UNSET).any():
                    result=np.full(SECTION_SHAPE,UNSET,np.uint16)
                    result[local]=ids
                    yield SparseSection(cx,sy,cz,result)


def radial_stairs(land,patch):
    grid=land.grid
    # Use oriented stair caps wherever the radial grade rises one step. The
    # central sequence from the baseline remains a separate protected layer.
    position=(grid.radial & ~land.locked & (grid.radius>231)&(grid.radius<503))
    for dx,dz,uphill in ((1,0,'west'),(-1,0,'east'),(0,1,'north'),(0,-1,'south')):
        angle=grid.bearing
        dominant=(abs(np.cos(angle))>=abs(np.sin(angle))) if dx else (abs(np.cos(angle))<abs(np.sin(angle)))
        bearing=(np.cos(angle)*dx+np.sin(angle)*dz)>0
        neighbor=np.roll(np.roll(land.height,-dx,0),-dz,1)
        active=position&dominant&bearing&(land.height==neighbor+1)
        for u,v in np.argwhere(active):
            x,z=int(u+land.origin[0]),int(v+land.origin[1])
            patch.put(x,int(land.height[u,v]),z,f'sandstone_stairs[facing={uphill},half=bottom]')


def plaza(p,land,node,grade):
    x,z=int(node.x),int(node.z)
    r=node.radius-4
    for u in range(x-int(r),x+int(r)+1):
        for v in range(z-int(r),z+int(r)+1):
            d=math.hypot(u-x,v-z)
            if d>r or abs(u-x)<20:
                continue
            facing_axis=(v-z)
            if abs(d-r+3)<1.8 or abs(d-r+8)<1.3:
                state='polished_diorite'
            elif r-9<d<r-2:
                state='bone_block'
            elif (u+v)//3%11==0:
                state='quartz_bricks'
            else:
                state='smooth_sandstone'
            a,b=u+C-land.origin[0],v+C-land.origin[1]
            y=int(land.height[a,b])
            if y>grade+1:
                continue
            p.put(*city.xyz(u,y,v),state)
            # Colonnade ends at the radial entrances to the paved circle.
            if r-3<=d<=r-1 and abs(facing_axis)>7 and (v<501 or abs(u)>30):
                bearing=(math.atan2(v-z,u-x)*r)%13
                if bearing<=2:
                    p.paint(city.box(u,y+1,v,u,y+10,v),'quartz_pillar[axis=y]')
                p.paint(city.box(u,y+10,v,u,y+11,v),'bone_block')
    if node.radius>50:
        return  # Original matched fountains survive within the middle plaza.
    for sign in (-1,1):
        x=sign*28
        for u in range(x-8,x+9):
            for v in range(z-8,z+9):
                d=math.hypot(u-x,v-z)
                if d>8:
                    continue
                p.put(*city.xyz(u,82,v),'quartz_bricks')
                p.put(*city.xyz(u,83,v),'polished_diorite' if d>=7 else 'water[level=0]')
        p.paint(city.box(x,83,z,x,88,z),'chiseled_quartz_block')
        p.put(*city.xyz(x,89,z),'gold_block')


def fortifications(land,p):
    grid=land.grid
    wall=(abs(grid.radius-RINGS[-1]-5)<3.5)&~((abs(land.x)<47)&(land.z>470))
    _, angles=grid.radius,grid.bearing
    openings=np.full(grid.radius.shape,100.0)
    for bearing,width in zip(RADIALS,PLAN.radial_widths):
        delta=np.angle(np.exp(1j*(angles-bearing)))
        openings=np.minimum(openings,abs(delta)*RINGS[-1]*18/max(18,width))
    spans=[]
    for u,v in np.argwhere(wall):
        x,z=int(u+land.origin[0]),int(v+land.origin[1])
        baseline=land.ground_at(x,z) or 0
        chamfer=float(openings[u,v])
        low=max(0,min(81,baseline)-4)
        vault=103-round(.18*chamfer**2) if chamfer<9 else low-1
        deck=118
        if vault>=87:
            spans.append(((x,82,z),(x,vault,z)))
            low=vault+1
        p.paint((x,low,z,x,deck,z),'quartz_bricks')
        for y in (95,106,115,118):
            if y>=low:
                p.put(x,y,z,'polished_diorite')
        if (int(angles[u,v]*522)//3)%3!=1:
            p.paint((x,deck+1,z,x,deck+3,z),'bone_block')
    for i in range(24):
        angle=(i+.5)*math.tau/24
        x,z=map(round,PLAN.point(513,angle))
        if (abs(x)<51 and z>469) or any(abs(math.remainder(angle-a,math.tau))<(.023+w/1016)
                                       for a,w in zip(RADIALS,PLAN.radial_widths)):
            continue
        for a in range(x-10,x+11):
            for b in range(z-10,z+11):
                r=math.hypot(a-x,b-z)
                if r>10:
                    continue
                wx,wz=a+C,b+C
                base=land.ground_at(wx,wz) or 0
                top=128+(i%3)*4
                p.paint((wx,max(0,base-2),wz,wx,top,wz),'quartz_bricks')
                for y in range(91,top-1,9):
                    if r>=7.5:
                        p.put(wx,y,wz,'polished_diorite' if (a+b)%9<6 else 'bone_block')
                if r>=8 and (a+b)%8<5:
                    p.paint((wx,top+1,wz,wx,top+3,wz),'bone_block')
        if i%4==1:
            dome=grammar.royal_dome(9,11,columns=8,dome_rise=7,materials=city.IVORY,palette=p.palette)
            city._merge(p,dome,city.xyz(x,128+(i%3)*4+1,z))
    return [{'kind':'arch','cells':[],'clearance_spans':spans}]


def gate_approach(land,p):
    # Flared returns link the new curtain directly to the original gatehouse.
    for side in (-1,1):
        for z in range(510,562):
            frac=(z-510)/51
            center=31+round(17*frac**1.6)
            for cross in range(center-2,center+3):
                x=side*cross
                u,v=x+C,z+C
                floor=land.ground_at(u,v)
                if floor is None:
                    continue
                p.paint((u,min(floor,80),v,u,117,v),'quartz_bricks')
                for y in (92,106,116):
                    p.put(u,y,v,'polished_diorite')
                if z%7 in (0,1,6):
                    p.paint((u,118,v,u,120,v),'bone_block')
    for x in range(-13,14):
        for z in range(540,581):
            u,v=x+C,z+C
            ground=land.ground_at(u,v)
            if ground is None or ground>81:
                continue
            if ground<81:
                p.paint((u,ground,v,u,80,v),'stone_bricks')
            p.put(u,81,v,'polished_diorite' if abs(x) in (10,13) else 'smooth_sandstone')


def quadrant_forums(land,patch):
    """Give each quadrant its own garden square and fountain plan."""
    for i,(node,grade) in enumerate(zip(FORUMS,(131,179,238,131),strict=True)):
        x,z=round(node.x),round(node.z)
        r=int(node.radius)-2
        basin=(11,7,10,9)[i]
        for a in range(-r,r+1):
            for b in range(-r,r+1):
                d=math.hypot(a,b)
                if d>r:
                    continue
                xz=(x+a+C,z+b+C)
                if land.ground_at(*xz)!=grade:
                    continue
                u,v=xz
                angle=math.atan2(b,a)
                pool=math.hypot(a*(1.3 if i==2 else 1),b*(1.3 if i==1 else 1))
                path=(abs(a)<3 or abs(b)<3 or d>r-5)
                material='smooth_sandstone' if path else ('moss_block' if d>basin+4 else 'calcite')
                if i==0 and not path and abs(math.sin(6*angle))<.3:
                    material='polished_diorite'
                if i==3 and abs(d-r+4)<1.1:
                    material='lapis_block'
                patch.put(u,grade,v,material)
                if pool<=basin:
                    patch.put(u,grade+1,v,'bone_block' if pool>=basin-1.6 else 'water[level=0]')
        patch.paint(city.box(x-1,grade+1,z-1,x+1,grade+5,z+1),'chiseled_quartz_block')
        patch.put(*city.xyz(x,grade+6,z),'gold_block')
        for k in range(8):
            theta=(k+.5)*math.tau/8
            a,b=round((r-8)*math.cos(theta)),round((r-8)*math.sin(theta))
            u,v=x+a+C,z+b+C
            if land.ground_at(u,v)!=grade:
                continue
            tree=grammar.foliage_cluster(13+i*11+k,1,radius=0,height=7+i%2,palette=patch.palette)
            place_tree(patch,tree,(u,grade+1,v))


def viaducts(land,p):
    spans=[]
    grid=land.grid
    radius=grid.radius
    for bearing in (2.31,5.65):
        bend=bearing+.026*np.sin((radius-511)/18)
        across=radius*np.angle(np.exp(1j*(grid.bearing-bend)))
        for u,v in np.argwhere((radius>=518)&(radius<=551)&(abs(across)<=9)):
            x,z=int(u+land.origin[0]),int(v+land.origin[1])
            r=float(radius[u,v])
            column=max(0,int(land.height[u,v]))
            ph=(r-519)%16-8
            rise=72-round(ph**2/6) if abs(ph)<6 and r<545 else column
            if rise>column+2:
                spans.append(((x,column+1,z),(x,rise,z)))
            low=max(column-1,rise+1)
            if low<=81:
                p.paint((x,low,z,x,81,z),'quartz_bricks')
            p.put(x,82,z,'smooth_sandstone')
            if abs(across[u,v])>=7.8:
                p.put(x,83,z,'diorite_wall')
        for u,v in np.argwhere((radius>=548)&(radius<=554)&(abs(across)<=11)):
            x,z=int(u+land.origin[0]),int(v+land.origin[1])
            low=max(0,int(land.height[u,v])-2)
            p.paint((x,low,z,x,81,z),'andesite')
            p.put(x,82,z,'polished_diorite')
        # Put the water beside the abutments, clear of the bridge openings.
        for u,v in np.argwhere((radius>521)&(radius<524)&(across>=18)&(across<=23)):
            x,z=int(u+land.origin[0]),int(v+land.origin[1])
            foot=max(0,int(land.height[u,v]))
            if foot>=72:
                continue
            p.paint((x,foot+1,z,x,74,z),'water[level=8]')
            if radius[u,v]<522.4:
                p.put(x,75,z,'water[level=0]')
    return [{'kind':'arch','cells':[],'clearance_spans':spans}]


def parks(land,p):
    rng=np.random.default_rng(819)
    plots=land.grid.parcel
    garden=land.garden
    for pid in np.unique(plots[garden]):
        cells=np.argwhere(garden&(plots==pid))
        if len(cells)<16:
            continue
        u,v=map(int,cells[np.argmin(np.sum((cells-cells.mean(axis=0))**2,axis=1))])
        ox,oz=land.origin
        y=int(land.height[u,v])
        p.put(ox+u,y,oz+v,'moss_block')
        for a,b in ((1,0),(0,1),(-1,0),(0,-1),(0,0)):
            if garden[u+a,v+b] and land.height[u+a,v+b]==y:
                p.put(ox+u+a,y,oz+v+b,'water[level=0]' if len(cells)>80 else 'moss_block')
        for pick in rng.choice(len(cells),size=min(4,len(cells)//12),replace=False):
            a,b=map(int,cells[pick])
            y=int(land.height[a,b])
            if (abs(a-u)<=2 and abs(b-v)<=2) or not garden[a,b]:
                continue
            tree=grammar.foliage_cluster(int(rng.integers(40000)),1,radius=0,height=int(rng.integers(5,10)),
                                         species='cypress',palette=p.palette)
            place_tree(p,tree,(a+ox,y+1,b+oz))
    # Local rocky regions outside the curtain wall retain compact natural thickets.
    outside=(land.grid.radius>527)&(land.grid.radius<553)&(land.height>=8)&~land.locked
    for u in range(12,outside.shape[0]-12,15):
        for v in range(12,outside.shape[1]-12,13):
            a,b=u+int(rng.integers(-4,5)),v+int(rng.integers(-4,5))
            if not outside[a,b]:
                continue
            if any(abs(math.remainder(float(land.grid.bearing[a,b])-direction,math.tau))<.055 for direction in (2.31,5.65)):
                continue
            y=int(land.height[a,b])
            tree=grammar.foliage_cluster(int(rng.integers(50000)),1,radius=0,height=int(rng.integers(7,16)),palette=p.palette)
            place_tree(p,tree,(a+land.origin[0],y+1,b+land.origin[1]))


def place_tree(patch, tree, origin):
    """Preserve trunks when the canopies of neighboring courtyard trees meet."""
    for section in tree:
        for i,j,k in np.argwhere(section.ids!=UNSET):
            point=(origin[0]+section.cx*16+int(i),origin[1]+section.sy*16+int(j),
                   origin[2]+section.cz*16+int(k))
            state=tree.palette[section.ids[i,j,k]]
            if 'spruce_log' in state or patch.state(*point) is None:
                patch.put(*point,state)


def cupolas(land,patch):
    grid=land.grid
    _,upper=land.roof()
    ox,oz=land.origin
    for index,angle in enumerate((.15,.75,1.15,1.89,2.63,3.28,3.88,4.28,4.85,5.22,5.94,6.18)):
        radius=(315,371,430)[index%3]
        delta=np.angle(np.exp(1j*(grid.bearing-angle)))
        score=(grid.radius-radius)**2+(radius*delta)**2
        allowed=land.building & (np.minimum(grid.depth,grid.frontage)>=7)&(np.minimum(grid.depth,grid.frontage)<=9)
        score=np.where(allowed,score,np.inf)
        u,v=map(int,np.unravel_index(int(score.argmin()),score.shape))
        if score[u,v]>45**2:
            continue
        x,z=u+ox,v+oz
        r=8+(index%4==1)
        base=int(land.height[u,v]+upper[u,v])+1
        for a in range(-r,r+1):
            for b in range(-r,r+1):
                if a*a+b*b>r*r:
                    continue
                current=int(land.height[u+a,v+b]+upper[u+a,v+b])
                if land.building[u+a,v+b] and current<base:
                    patch.paint((x+a,current,z+b,x+a,base-1,z+b),'quartz_bricks')
                else:
                    patch.put(x+a,base-1,z+b,'quartz_bricks')
        dome=grammar.royal_dome(r,12,columns=8,dome_rise=8,materials=city.IVORY,palette=patch.palette)
        city._merge(patch,dome,(x,base,z))


def protect_clearance(patch,groups):
    """Remove proposed edits from the previously registered open volumes."""
    for entries in groups.values():
        for entry in entries:
            for (x,low,z),(_,high,_) in entry.get('clearance_spans',()):
                for sy in range(low//16,high//16+1):
                    ids=patch.sections.get((x//16,sy,z//16))
                    if ids is not None:
                        ids[x%16,max(0,low-sy*16):min(16,high-sy*16+1),z%16]=UNSET


def trim(folder, *, layer_name='55_detached_trims', refresh_mosaic=True):
    """Remove detached plaster and rail fragments left at clipped lot boundaries."""
    findings=json.loads((folder/'audit.json').read_text(encoding='utf8'))['errors']
    patch=VoxelPatch()
    source=_Source(folder/'server'/'world')
    neighbors=((1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1))

    def solid(point):
        block=_base(source.state(*point))
        return block not in _AIR and not any(block.endswith(name[1:]) if name.startswith('*') else
                                             block==name for name in DECORATIONS)

    for item in findings:
        if item['kind']!='floating_component' or item['voxel_count']>200:
            raise ValueError(f'Unexpected defect outside the detached trim pass: {item}')
        x,y,z,a,b,c=item['bbox']
        if b>=375:
            raise ValueError('The summit is outside the trim work area')
        cells={(i,j,k) for i in range(x,a+1) for j in range(y,b+1) for k in range(z,c+1)
               if solid((i,j,k))}
        candidates=[]
        while cells:
            root=cells.pop()
            queue=deque((root,))
            component={root}
            outside=False
            while queue:
                q=queue.popleft()
                for offset in neighbors:
                    adjacent=tuple(v+n for v,n in zip(q,offset))
                    if adjacent in cells:
                        queue.append(adjacent)
                        cells.remove(adjacent)
                        component.add(adjacent)
                    elif not all(lo<=v<=hi for lo,hi,v in zip((x,y,z),(a,b,c),adjacent)):
                        outside |= solid(adjacent)
            if not outside and len(component)==item['voxel_count']:
                candidates.append(component)
        if len(candidates)!=1:
            raise ValueError(f'Could not identify the audited piece at {item["bbox"]}')
        for point in candidates[0]:
            patch.put(*point,AIR)
    if patch.sections:
        city.patch_layer(folder,layer_name,patch)
    if refresh_mosaic:
        processional_mosaic(folder)


def processional_mosaic(folder):
    """Mark the intermediate roundel in the original flat market landing."""
    patch=VoxelPatch()
    source=_Source(folder/'server'/'world')
    for x in range(-15,16):
        for z in range(383,414):
            d=math.hypot(x,z-398)
            if d<2 or 5.1<=d<7.1 or 11.5<=d<14.6:
                point=city.xyz(x,132,z)
                state=source.state(*point)
                block, _, props=state.partition('[')
                if block in ('minecraft:smooth_quartz_slab','minecraft:polished_diorite_slab',
                             'minecraft:sandstone_slab'):
                    pattern='polished_diorite_slab' if d>5 else 'quartz_slab'
                    patch.put(*point,pattern+(f'[{props}' if props else '[type=top]'))
                elif _base(state) in {'smooth_quartz','quartz_bricks','calcite','polished_diorite'}:
                    patch.put(*point,'polished_diorite')
    city.patch_layer(folder,'57_processional_mosaic',patch)


def civic_greens(folder,land):
    """Plant outer verges on the four primary avenues, leave crossings walkable."""
    patch=VoxelPatch()
    grid=land.grid
    cross=np.full(grid.radius.shape,np.inf)
    for index in (0,2,4,6):
        bearing,width=PLAN.radials[index],PLAN.radial_widths[index]
        delta=grid.bearing-bearing
        dist=abs(grid.radius*np.sin(delta))
        margin=width/2-dist
        cross=np.minimum(cross,np.where((np.cos(delta)>0)&(margin>=.5),margin,np.inf))
    mask=(grid.radial & ~grid.ring & ~grid.plaza & ~land.locked &
          (grid.radius>=245)&(grid.radius<=494)&(cross<5.0))
    for u,v in np.argwhere(mask):
        x,y,z=int(u+land.origin[0]),int(land.height[u,v]),int(v+land.origin[1])
        patch.put(x,y,z,'moss_block')
        if 1.8<cross[u,v]<3.0 and int(grid.radius[u,v])%19 in (5,6,7,8):
            patch.put(x,y+1,z,'azalea_leaves[persistent=true]')
    city.patch_layer(folder,'56_boulevard_gardens',patch)


def build(folder, *, masonry_only=False, quarters_only=False, terrain_only=False,
          custom_gardens=None, include_cupolas=True):
    site=json.loads((folder/'site.json').read_text(encoding='utf8'))
    if tuple(site['bounds'])!=SITE:
        site['bounds']=SITE
        _json(folder/'site.json',site)
    land=RingTerrain()
    if not masonry_only:
        if not quarters_only:
            if not terrain_only:
                clear_old_layers(folder)
            palette=Palette()
            city.stage(folder,'00_ridges_and_terraces',land.sections(palette),palette)
        palette=Palette()
        city.stage(folder,'52_radial_quarters',quarter_sections(land,palette),palette)
    patch=VoxelPatch()
    groups=json.loads((folder/'features.json').read_text(encoding='utf8'))
    groups['35_ravine_bridges']=[]
    groups['47_reviewed_stonework']=[]
    groups.pop('53_water_and_fortification',None)
    radial_stairs(land,patch)
    for node,y in zip(CIRCLES,(81,179)):
        plaza(patch,land,node,y)
    features=fortifications(land,patch)+viaducts(land,patch)
    gate_approach(land,patch)
    quadrant_forums(land,patch)
    if include_cupolas:
        cupolas(land,patch)
    protect_clearance(patch,groups)
    city.patch_layer(folder,'53_water_and_fortification',patch)
    patch=VoxelPatch()
    if custom_gardens is not None:
        land.garden=custom_gardens
    parks(land,patch)
    protect_clearance(patch,{**groups,'53_water_and_fortification':features})
    city.patch_layer(folder,'54_gardens',patch)
    groups['53_water_and_fortification']=features
    _json(folder/'features.json',groups)
    civic_greens(folder,land)
    urban=(land.grid.radius>=226)&(land.grid.radius<=508)&~land.locked
    places=np.unique(land.grid.parcel[land.building])
    _json(folder/'urban-layout.json',{'roof_columns':int(land.building.sum()),'eligible_urban_columns':int(urban.sum()),
                                     'courtyard_columns':int(land.garden.sum()),'new_parcels':len(places),
                                     'radials':len(RADIALS),'ring_streets':len(RINGS)})
    print('Layout',len(places),round(land.building.sum()/urban.sum(),4),flush=True)


def native_checks(folder):
    land=RingTerrain()
    for bearing in RADIALS:
        for radius in RINGS[1:]:
            u,v=PLAN.point(radius,bearing)
            x,z=round(u)+C,round(v)+C
            y=land.ground_at(x,z)
            if y:
                yield x,y,z
    groups=json.loads((folder/'features.json').read_text(encoding='utf8'))
    for entry in groups['53_water_and_fortification']:
        spans=entry['clearance_spans']
        for fraction in (1,2,3,4):
            (x,low,z),(_,high,_)=spans[fraction*len(spans)//5]
            yield x,(low+high)//2,z


def review(folder,mode,selected=(),*,extra_views=None,extra_light=None):
    shot=('perspective',(37,322,421,0,180,300,69),city.box(-185,128,185,185,351,430))
    oblique=('perspective',(54,1670,1140,0,225,4,59),None)
    bridge_x,bridge_z=map(round,PLAN.point(534,2.31))
    ravine=('perspective',(bridge_x-170,220,bridge_z-140,bridge_x+12,70,bridge_z-13,57),
            city.box(-686,0,260,-310,315,596))
    views={'plaza-detail':shot,'plan-oblique':oblique,'ravine-west':ravine}
    views.update(extra_views or {})
    light={'plan':{'elevation':66,'azimuth':151},
           'plan-oblique':{'elevation':48,'azimuth':151}}
    light.update(extra_light or {})
    city.review(folder,mode,selected,final_light=True,extra_views=views,
                view_light=light)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('build','terrain','quarters','masonry','audit','trim','greens','mosaic','gate',
                                          'draft','software','chunky','finish'))
    parser.add_argument('--id',required=True)
    parser.add_argument('--view',nargs='+')
    args=parser.parse_args()
    folder=city.AUDIT/Path(args.id).name
    if not (folder/'site.json').is_file():
        parser.error('Provide an existing isolated worksite')
    if args.action in ('draft','software','chunky'):
        review(folder,args.action,args.view or ())
    elif args.action in ('build','terrain','quarters','masonry'):
        build(folder,masonry_only=args.action=='masonry',quarters_only=args.action=='quarters',
              terrain_only=args.action=='terrain')
    elif args.action=='finish':
        city.finish(folder,extra_points=native_checks(folder))
    elif args.action=='trim':
        trim(folder)
    elif args.action=='greens':
        civic_greens(folder,RingTerrain())
    elif args.action=='mosaic':
        processional_mosaic(folder)
    else:
        city.check(folder,args.action=='gate')


if __name__=='__main__':
    main()
