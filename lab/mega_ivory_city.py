"""Isolated ivory citadel. All construction is an offline Megabuild layer."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import replace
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
from megabuild.anvil import AIR, AnvilWorld, Palette, SparseSection
from megabuild.audit import _Source
from megabuild.geometry import VoxelPatch
from megabuild.mcp_server import _json
from megabuild.prefab import Assembler, Prefab, voxel_recipe
from megabuild.terrain import cut_stair_clearance, fbm
from megabuild.world_store import LayerStore

C = 8192
SITE = (C - 686, 0, C - 558, C + 685, 844, C + 557)
TIERS = ((-18, 1, 638, 524, 81), (-48, 8, 551, 453, 131),
         (18, -14, 474, 378, 179), (-29, -20, 394, 318, 238),
         (25, -42, 327, 257, 303), (4, -57, 262, 204, 376))
VALLEYS = (.18, 2.38, -2.71, -.90)
BRIDGES = ((454,60,1,134),(-347,279,0,112),(-474,-189,1,142),(273,-334,0,124))
ROUTE = [(530, 82), (489, 82), (431, 132), (365, 132), (317, 180), (273, 180),
         (214, 239), (185, 239), (119, 304), (100, 304), (27, 377), (-87, 377)]
IVORY = replace(g.WHITE, body='smooth_quartz', rib='quartz_bricks', trim='bone_block',
                roof='polished_diorite', roof_stairs='polished_diorite_stairs',
                roof_slab='polished_diorite_slab', glass='blue_stained_glass_pane')
SILVER = replace(IVORY, roof='andesite', roof_stairs='andesite_stairs', roof_slab='andesite_slab')
SUN = dict(azimuth=131, elevation=37, fog_distance=4400, fog_height=290)


def xyz(x, y, z):
    return C + x, y, C + z


def box(x, y, z, xx, yy, zz):
    return (*xyz(x, y, z), *xyz(xx, yy, zz))


def shell(x, z, tier):
    ox, oz, rx, rz, _ = TIERS[tier]
    u, v = (x-ox)/rx, (z-oz)/rz
    theta = np.arctan2(v, u)
    rim = (1 + .093*np.sin(3*theta+.70*tier) + .062*np.cos(5*theta-1.2+.27*tier)
           + .022*np.sin(11*theta+.38*tier) + .012*np.cos(23*theta))
    return (rim - np.hypot(u, v)) * min(rx, rz), theta


class Ridge:
    """Precomputed cut-and-fill heights and carved arcades for an asymmetric mountain."""
    def __init__(self, bounds=SITE):
        self.bounds = bounds
        x0, _, z0, x1, _, z1 = bounds
        self.origin = x0, z0
        self.x = np.arange(x0-C, x1-C+1)[:, None]
        self.z = np.arange(z0-C, z1-C+1)[None, :]
        x, z = self.x, self.z
        self.radius = radius = np.hypot(x/657, z/545)
        self.heading = theta = np.arctan2(z/545, x/657)
        gully = np.maximum.reduce([np.exp(-(np.angle(np.exp(1j*(theta-a)))/.16)**2) for a in VALLEYS])
        self.rock = (gully > .36) & (radius > .43)
        ridge = np.clip(1-radius, 0, 1)
        shape = (30 + 364*ridge**.83
                 + (12 + 41*gully)*fbm(x/87, z/85, seed=2493, octaves=4)
                 + 17*np.cos(11*theta+1.0)*ridge - 103*gully*ridge**.55
                 + 8*fbm(x/19,z/21,seed=4841,octaves=3))
        apron = radius < (1.008 + .044*fbm(x/91,z/62,seed=725,octaves=3))
        shape = np.where(apron, np.maximum(3, shape), -1)
        self.level = np.full(shape.shape, -1, np.int8)
        self.inset = []
        deep_rock = self.rock & (radius > .51)
        for tier, (_,_,_,_,y) in enumerate(TIERS):
            inset, _ = shell(x,z,tier)
            self.inset.append(inset.astype(np.float32))
            region = (inset >= 0) & ~deep_rock
            if tier == len(TIERS)-1:
                region |= (abs(x) <= 199) & (z >= -185) & (z <= 73)
            if tier == 0:
                region |= (abs(x) <= 37) & (z >= 478) & (z <= 535)
            self.level[region] = tier
            shape[region] = y
        for tier, (start,end,half_width) in enumerate(((480,535,43),(363,432,77),(270,321,79),
                                                      (181,221,90),(95,126,56))):
            terrace = (abs(x)<=half_width)&(z>=start)&(z<=end)
            shape[terrace] = TIERS[tier][4]
            self.level[terrace] = tier
        for (s,y),(e,b) in zip(ROUTE,ROUTE[1:]):
            active = (z>=e)&(z<=s)&(abs(x)<=np.where((z>165)&(z<231),44,24))
            ramp = y + (b-y)*(s-z)/(s-e) - 1
            shape = np.where(active, np.minimum(shape,ramp), shape)
        self.height = np.maximum(-1, np.floor(shape)).astype(np.int16)
        self.height.flags.writeable = False

    def ground_at(self, x, z):
        x, z = x-self.origin[0], z-self.origin[1]
        if not 0 <= x < self.height.shape[0] or not 0 <= z < self.height.shape[1]:
            return None
        y = int(self.height[x,z])
        return y if y >= 0 else None

    def sections(self, palette):
        basalt, tuff, andesite, stone, gravel, moss, grass, white, lintel, pale = map(palette.id, (
            'basalt[axis=y]', 'tuff', 'andesite', 'stone', 'gravel', 'moss_block', 'grass_block',
            'smooth_quartz', 'polished_diorite', 'quartz_bricks'))
        uniform = np.full((16,16,16), stone, np.uint16)
        x0, _, z0, x1, _, z1 = self.bounds
        for cx in range(x0>>4, (x1>>4)+1):
            for cz in range(z0>>4, (z1>>4)+1):
                ax, az = cx*16, cz*16
                px, pz = max(ax,x0), max(az,z0)
                xx, zz = min(ax+15,x1), min(az+15,z1)
                local = np.s_[px-ax:xx-ax+1, :, pz-az:zz-az+1]
                grid = np.s_[px-x0:xx-x0+1,pz-z0:zz-z0+1]
                height = self.height[grid][:,None,:]
                if height.max() < 0:
                    continue
                stage = self.level[grid][:,None,:]
                x = np.arange(px-C, xx-C+1)[:,None,None]
                z = np.arange(pz-C, zz-C+1)[None,None,:]
                hash2d = (x*23 ^ z*41) % 111
                grade_change = np.abs(self.height[np.minimum(np.arange(px-x0,xx-x0+1)+1,x1-x0)][:,pz-z0:zz-z0+1]-height[:,0,:])[:,None,:]
                terraces = []
                for i,(bx,bz,rx,rz,y) in enumerate(TIERS):
                    edge = self.inset[i][grid][:,None,:]
                    band = (edge >= 0) & (edge <= 16) & (stage==i)
                    if not band.any():
                        continue
                    theta = np.arctan2((z-bz)/rz,(x-bx)/rx)
                    bays = round(math.tau*math.sqrt(rx*rz)/(23+(i%3)*4))
                    phase = (theta*bays/math.tau) % 1
                    width = min(62, 47+i*3)
                    terraces.append((band, edge, phase, width, y))
                lower = int(height.min())
                for sy in range(int(height.max())//16+1):
                    y = np.arange(sy*16,sy*16+16)[None,:,None]
                    if sy*16+15 < lower-66 and xx-px == 15 and zz-pz == 15:
                        yield SparseSection(cx,sy,cz,uniform)
                        continue
                    actual = y <= height
                    vein = (x//3*17 ^ z//4*27 ^ (y + x//13)//4*13) % 89
                    rock = np.where(vein < 15, basalt, np.where(vein < 35,tuff,np.where(vein < 60,andesite,stone)))
                    top = (y==height) & (stage<0) & (grade_change<4)
                    rock = np.where(top, np.where(hash2d < 29,grass,np.where(hash2d < 43,moss,rock)),rock)
                    rock = np.where(top & (hash2d > 102),gravel,rock)
                    ids = np.where(actual, rock, 65535).astype(np.uint16)
                    for band, edge, phase, size, top_y in terraces:
                        if sy*16 > top_y or sy*16+15 < top_y-size:
                            continue
                        local_y = (y-(top_y-size))*2/size
                        rel = local_y % 1
                        rim = (local_y>=0)&(y<=top_y)&band&actual
                        arch = .49 + .38*np.sqrt(np.maximum(0,1-((phase-.5)/.33)**2))
                        opening = ((abs(phase-.5)<.33)&(rel<arch))|((edge>3)&(rel<.83))
                        hole = rim & (rel>.12) & opening & (edge<13)
                        color = np.where((rel>.89)|(rel<.13),lintel,np.where(abs(rel-arch)<.055,pale,white))
                        ids[rim] = np.broadcast_to(color,ids.shape)[rim]
                        ids[hole] = 0
                    out = np.full((16,16,16),65535,np.uint16)
                    out[local] = ids
                    yield SparseSection(cx,sy,cz,out)


def init():
    with client(AUDIT/f'ivory-init-{time_ns()}.log') as mcp:
        mcp.connect()
        print(mcp.tool('mega_world_init',name='ivory-cliff-citadel',bounds=SITE)['world_id'],flush=True)


def store(folder):
    return LayerStore(AnvilWorld(folder/'server'/'world'),folder/'layers.sqlite3')


def stage(folder, name, sections, palette, *, bounds=None):
    site = json.loads((folder/'site.json').read_text(encoding='utf-8'))['bounds']
    if bounds and not all(site[i] <= bounds[i] <= bounds[i+3] <= site[i+3] for i in range(3)):
        raise ValueError(f'{name} has invalid site extent {bounds}')
    started = perf_counter()
    engine = store(folder)
    version = engine.replace_layer(name, sections, palette)
    report = engine.commit()
    report.update(layer=name, version=version, write_seconds=round(perf_counter()-started,3),
                  peak_mib=round(peak_mib(),2), bounds=bounds)
    _json(folder/f'{name}-write.json',report)
    print(report,flush=True)


def patch_layer(folder,name,p):
    if p.sections:
        stage(folder,name,p,p.palette,bounds=p.bounds())


def terrain(folder):
    land = Ridge()
    palette = Palette()
    stage(folder,'00_ridges_and_terraces',land.sections(palette),palette)


def tower(width,height,stages=4):
    p=g.spire_tower(width,height,stages=stages,materials=SILVER)
    pale=p.palette.id('bone_block')
    mid=p.palette.id('polished_diorite')
    for part in p:
        y=np.arange(part.sy*16,part.sy*16+16)[None,:,None]
        band=(y>7)&(y<height*.74)&(y%13<3)
        solid=(part.ids!=65535)&(part.ids!=0)
        use=solid&band
        part.ids[use]=np.broadcast_to(np.where(y%13==1,mid,pale),part.ids.shape)[use]
    return p


def portal(span,rise,spring,depth,*,major=False):
    rings, thickness=(6,5) if major else (4,3)
    p=g.arch_vault(span,rise,spring,depth,rings=rings,ring_width=thickness,materials=IVORY)
    radius=(span-1)//2
    edge=radius+rings*thickness
    front,back=-(depth//2),(depth-1)//2
    top=spring+rise+rings*thickness+5
    for (_,sy,_), ids in p.sections.items():
        if sy==0:
            plane=ids[:,0,:]
            plane[plane==0]=65535
    p.paint((-edge,spring,front+1,edge,top,back-1),'smooth_quartz',
            lambda x,y,z: ~g._arch(x,y,radius+2*thickness,spring,rise+2*thickness))
    pitch=13 if major else 10
    for outer, sign in ((front,-1),(back,1)):
        low,high=sorted((outer+sign*2,outer-sign*3))
        p.paint((-edge,spring+3,low,edge,top,high),'quartz_bricks',
                lambda x,y,z: ~g._arch(x,y,radius+2*thickness,spring,rise+2*thickness))
        for x in range(-edge+5,edge-3,pitch):
            baseline=max(spring+7, g._arch_height(x,radius+2*thickness,spring,rise+2*thickness)+8
                           if abs(x)<=radius+2*thickness else spring+7)
            for foot in range(baseline,top-15,24):
                h=min(22,top-foot-1)
                if h<13:
                    continue
                inside=outer-sign
                p.paint((x-2,foot+1,min(outer+2*sign,inside),x+2,foot+h,max(outer+2*sign,inside)),AIR,
                        lambda u,y,z: g._arch(u-x,y-foot,2,7,h-8,True))
                p.paint((x-1,foot+2,inside,x+1,foot+h-3,inside),'blue_stained_glass_pane')
                for dx in (-4,4):
                    p.paint((x+dx,foot,low,x+dx,foot+h,high),'bone_block')
                p.paint((x-4,foot,low,x+4,foot,high),'polished_diorite')
        p.paint((-edge,top-1,low,edge,top+1,high),'bone_block')

    # Carve niches into the jambs, outside the registered port width. Pattern the
    # soffit along both the longitudinal and transverse axes.
    for sign in (-1,1):
        face=sign*(radius+1)
        inner=face+sign*3
        left,right=sorted((face,inner))
        for z in range(front+6,back-4,12):
            p.paint((face,0,z-4,face,spring,z-4),'bone_block')
            for y in range(13,spring-12,21):
                p.paint((left,y,z-3,right,y+12,z+3),AIR,
                        lambda x,h,v: g._arch(v-z,h-y,3,6,6,True))
                p.paint((inner,y+1,z-2,inner,y+8,z+2),'blue_stained_glass_pane')
                p.paint((left,y-1,z-4,right,y-1,z+4),'polished_diorite')
    for z in range(front+3,back-2):
        for x in range(-radius,radius+1):
            y=g._arch_height(x,radius,spring,rise)+1
            material=('bone_block' if (z-front)%10<2 else
                      'quartz_bricks' if (x+radius)%12<2 else
                      'polished_diorite' if (z-front)%10 in (5,6) else 'smooth_quartz')
            p.put(x,y,z,material)
    p.paint((-edge,top,front,edge,top+3,back),'quartz_bricks')
    if major:
        bays=(2*edge-9)//17
        for z in (front+3,back-3):
            _merge(p,g.columned_portico(bays,17,15,7,stories=2,materials=IVORY),
                   (-bays*17//2,top+3,z))
        p.paint((-edge,top+32,front,edge,top+33,back),'bone_block')
        crest=top+34
    else:
        crest=top+4
    for z in (front,back):
        p.paint((-edge,crest-1,z,edge,crest-1,z),'polished_diorite')
        p.paint((-edge,crest,z,edge,crest,z),'diorite_wall')
        for x in range(-edge+4,edge-2,17 if major else 11):
            p.paint((x-1,crest-1,z-1,x+1,crest+4,z+1),'quartz_bricks')
            p.put(x,crest+5,z,'bone_block')
            p.put(x,crest+6,z,'gold_block')
    return p


def windowed_hall(w,d,levels,*,bay=8,portico=True,bands=True):
    p=VoxelPatch()
    rx,rz=w//2,d//2
    top=levels*9+1
    p.paint((-rx,0,-rz,rx,1,rz),'quartz_bricks')
    p.paint((-rx,2,-rz,rx,top,rz),'smooth_quartz',
            lambda x,y,z:(abs(x)>=rx-2)|(abs(z)>=rz-2)|(y%9==0)|(y>=top-1))
    if bands:
        for y in range(9,top+1,9):
            p.paint((-rx-1,y,-rz-1,rx+1,y,rz+1),'polished_diorite',
                    lambda x,_,z:(abs(x)>=rx)|(abs(z)>=rz))
    for axis in (0,2):
        half,depth=(rx,rz) if axis==0 else (rz,rx)
        if depth<5:
            continue
        for sign in (-1,1):
            outside=depth*sign
            inside=(depth-2)*sign
            a,b=sorted((outside,inside))
            for x in range(-half+5,half-4,bay):
                for y in range(2,top-4,9):
                    ysize=6 if y==2 and portico else 5
                    if axis==0:
                        p.paint((x-2,y,a,x+2,y+ysize,b),AIR,
                                lambda u,h,v:g._arch(u-x,h-y,2,2,ysize-2,True))
                        p.paint((x-2,y-1,outside,x+2,y-1,outside),'polished_diorite')
                        p.paint((x,y+ysize,outside,x,y+ysize,outside),'bone_block')
                        if y>2 or not portico:
                            p.paint((x-1,y,inside,x+1,y+ysize-2,inside),'blue_stained_glass_pane')
                        else:
                            p.put(x,y+ysize-1,inside,'lantern[hanging=true]')
                    else:
                        p.paint((a,y,x-2,b,y+ysize,x+2),AIR,
                                lambda u,h,v:g._arch(v-x,h-y,2,2,ysize-2,True))
                        p.paint((outside,y-1,x-2,outside,y-1,x+2),'polished_diorite')
                        p.put(outside,y+ysize,x,'bone_block')
                        if y>2 or not portico:
                            p.paint((inside,y,x-1,inside,y+ysize-2,x+1),'blue_stained_glass_pane')
                        else:
                            p.put(inside,y+ysize-1,x,'lantern[hanging=true]')
    p.paint((-2,2,rz-2,2,7,rz),AIR,
            lambda x,y,z:g._arch(x,y-1,2,2,4,True))
    return p


def ward(w,d,floors,style):
    p=windowed_hall(w,d,floors,bay=7 if w<25 else 8)
    roof=floors*9+1
    if style in ('silver','ivory'):
        mat=SILVER if style=='silver' else IVORY
        _merge(p,g.pitched_roof(w,d,hipped=style=='ivory',materials=mat),(-w//2+1,roof+1,-d//2+1))
    elif style=='dome':
        _merge(p,g.royal_dome(min(w,d)//2-2,12+floors,columns=12,materials=IVORY),(0,roof+1,0))
    elif style in ('l','u'):
        wing=windowed_hall(max(11,w//2),max(13,d//2),max(2,floors-1),bay=7)
        _merge(p,wing,(-w//2+6,0,d//2+d//5))
        if style=='u':
            _merge(p,wing,(w//2-6,0,d//2+d//5))
        _merge(p,g.gothic_parapet(w,pitch=9,materials=IVORY),(-w//2+1,roof, -d//2))
    elif style=='porch':
        n=max(1,w//10)
        _merge(p,g.columned_portico(n,9,9,5,stories=2,materials=IVORY),(-n*9//2,0,d//2+3))
        _merge(p,g.bracket_balcony(max(9,w-10),4,materials=IVORY),(-w//2+5,roof-8,d//2))
    elif style=='tower':
        _merge(p,tower(max(13,min(w,d)-4),floors*13+28,3),(0,roof-1,0))
    else:
        _merge(p,g.bracket_balcony(max(9,w-10),5,materials=IVORY),(-w//2+5,roof-8,d//2))
        _merge(p,g.gothic_parapet(w,pitch=9,materials=IVORY),(-w//2+1,roof,d//2-2))
    return p


def palace_wing():
    p=windowed_hall(73,93,6,bay=9)
    for z in (-25,23):
        _merge(p,windowed_hall(55,41,7,bay=9),(0,54,z))
        _merge(p,g.columned_portico(4,12,15,7,stories=3,materials=IVORY),(-24,55,z+20))
        _merge(p,g.bracket_balcony(43,7,materials=IVORY),(21,93,z-16),turns=2)
    _merge(p,windowed_hall(41,53,6,bay=9),(0,115,-6))
    _merge(p,g.gothic_parapet(43,materials=IVORY),(-21,170,14))
    return p


def rotunda():
    p=g.royal_dome(37,105,columns=24,dome_rise=31,materials=IVORY)
    p.paint((-36,-5,-36,36,-1,36),'quartz_bricks',lambda x,y,z:x*x+z*z<36**2)
    for index in range(24):
        a=math.tau*index/24
        x,z=round(35*math.cos(a)),round(35*math.sin(a))
        p.paint((x-1,0,z-1,x+1,41,z+1),'bone_block')
        p.paint((x-2,39,z-2,x+2,42,z+2),'polished_diorite')
    p.paint((-37,42,-37,37,45,37),'quartz_bricks',
            lambda x,y,z:(x*x+z*z <= 38**2)&(x*x+z*z >= 31**2))
    return p


def street_block():
    p=windowed_hall(39,48,5,bay=9)
    _merge(p,g.columned_portico(4,10,16,9,stories=2,materials=IVORY),(-23,0,-20),turns=1)
    for z in (-15,-2,11,17):
        p.paint((-23,20,z-2,-23,34,z+2),'blue_concrete')
        p.paint((-24,23,z,-24,29,z),'gold_block')
        p.paint((-24,26,z-2,-24,26,z+2),'gold_block')
        p.paint((-23,35,z-3,-23,35,z+3),'quartz_bricks')
        p.put(-26,13,z,'lantern[hanging=true]')
        p.paint((-26,14,z,-17,14,z),'diorite_wall')
    _merge(p,g.gothic_parapet(47,pitch=10,materials=IVORY),(-19,46,-23),turns=1)
    return p


HOUSES={
 'lane-silver':(17,19,3,'silver'), 'lane-ivory':(21,17,2,'ivory'),
 'residence-oriel':(23,21,4,'balcony'), 'court-l':(27,19,3,'l'),
 'court-u':(29,21,4,'u'), 'trade-loggia':(29,25,3,'porch'),
 'chapel-blue':(29,29,3,'dome'), 'parish-spire':(23,25,3,'tower'),
 'guild-porch':(37,31,5,'porch'), 'academy-court':(45,27,5,'u'),
 'observatory':(39,37,4,'dome'), 'archive':(37,29,5,'silver'),
}
ASSETS={name:(lambda dims=dims:ward(*dims)) for name,dims in HOUSES.items()}
ASSETS.update({
 'great-portal':lambda:portal(237,151,136,85,major=True),
 'terrace-portal':lambda:portal(89,48,48,23),
 'river-gate':lambda:portal(49,30,28,17),
 'palace-wing':palace_wing, 'blue-rotunda':rotunda, 'trade-street':street_block,
})
for index,(width,height) in enumerate(((83,438),(71,417),(61,348),(53,323),(45,287),(39,238),(31,171))):
    ASSETS[f'spire-{index+1}']=lambda w=width,h=height:tower(w,h,5 if h>300 else 4)


def assets(folder,names=()):
    with client(folder/'asset-mcp.log') as mcp:
        mcp.connect()
        for name in names or ASSETS:
            if not Prefab.paths(folder/'prefabs',name)[0].exists():
                mcp.tool('mega_prefab_save',world_id=folder.name,name=name,recipe=voxel_recipe(ASSETS[name]()))
            result=mcp.tool('mega_prefab_inspect',world_id=folder.name,name=name,size=210)
            _json(folder/'prefab-renders'/f'{name}.json',result['audit'])
            print(name,result['audit']['passed'],[(e['kind'],e['bbox']) for e in result['audit']['errors'][:5]],flush=True)


def accept(folder,names=()):
    with client(folder/'asset-accept-mcp.log') as mcp:
        mcp.connect()
        for name in names or ASSETS:
            mcp.tool('mega_prefab_inspect',world_id=folder.name,name=name,accept=True)
        _json(folder/'assets-accepted.json',mcp.tool('mega_prefab_list',world_id=folder.name))



def viaduct(span=83):
    spring,rise,depth,rings=17,44,15,3
    p=g.arch_vault(span,rise,spring,depth,rings=rings,ring_width=3,materials=IVORY)
    radius=(span-1)//2
    edge=radius+10
    deck=spring+rise+11
    p.paint((-edge,spring,-7,edge,deck,7),'smooth_quartz',
            lambda x,y,z:~g._arch(x,y,radius+5,spring,rise+5))
    p.paint((-edge,deck-1,-9,edge,deck+1,9),'quartz_bricks')
    p.paint((-edge,deck+1,-7,edge,deck+1,7),'polished_diorite')
    for z in (-8,8):
        p.paint((-edge,deck+2,z,edge,deck+2,z),'diorite_wall')
        for x in range(-edge+3,edge-2,13):
            p.paint((x,deck+2,z,x,deck+4,z),'bone_block')
    return p


def merged_patch(assembly):
    foundation=assembly.foundations
    for part in assembly.patch:
        foundation.write((part.cx*16,part.sy*16,part.cz*16),part.ids,'carve_air')
    return foundation


def load_library(folder):
    @lru_cache(maxsize=90)
    def load(name,turn=0):
        asset=Prefab.load(folder/'prefabs',name)
        if not asset.verified:
            raise ValueError(f'{name} has not passed asset review')
        return asset.transformed(turn) if turn else asset
    return load


def paving(land, *, weathered=False):
    patch=VoxelPatch()
    x0,_,z0,x1,_,z1=SITE
    for i,(ox,oz,rx,rz,top) in enumerate(TIERS):
        def pattern(x,z):
            xx,zz=x-x0,z-z0
            active=(land.level[xx[:,0,:],zz[:,0,:]]==i)&(land.height[xx[:,0,:],zz[:,0,:]]==top)
            edge,angle=shell(x-C,z-C,i)
            path=np.sin((x-C)/39+np.sin((z-C)/55)+i*.7)+.30*np.cos((z-C)/31+i)
            curved=(abs(path)<.16)|(abs(edge-8)<2.4)|(abs(edge-32-8*np.sin(9*angle))<1.8)
            return active[:,None,:], curved
        base = 'polished_andesite' if weathered else 'calcite'
        area=(x0,top,z0,x1,top,z1)
        patch.paint(area,base,lambda x,y,z:pattern(x,z)[0])
        patch.paint(area,'polished_diorite',lambda x,y,z:pattern(x,z)[0]&pattern(x,z)[1])
        if weathered:
            patch.paint(area,'smooth_sandstone',lambda x,y,z:pattern(x,z)[0]&pattern(x,z)[1]&
                        (((x+z//3)//5) % 17 == 0))
    return patch


def roads(folder,land):
    a=Assembler(land)
    for (s,y),(e,b) in zip(ROUTE,ROUTE[1:]):
        a.cut_stairway(xyz(0,y,s),xyz(0,b,e),35,headroom=6,shoulder=2,materials=IVORY)
    for flight in a.patch.features:
        for i, ((x0,y,z),(x1,_,_)) in enumerate(flight['treads']):
            if i%9 not in (0,1):
                continue
            for x in range(min(x0,x1),max(x0,x1)+1):
                state=a.patch.state(x,y,z)
                if state and 'quartz_' in state:
                    a.patch.put(x,y,z,state.replace('smooth_quartz','polished_diorite'))
    patch_layer(folder,'15_processional_route',a.patch)
    return a.patch.features


def districts(folder,land,load):
    x0,z0=land.origin
    ox,oz=x0-C,z0-C
    x,z=land.x,land.z
    reserve=((abs(x)<29)&(z>-100))|((abs(x)<88)&(z>349)&(z<451))|((abs(x)<83)&(z>260)&(z<325))
    reserve|=((abs(x)<102)&(z>175)&(z<227))|((abs(x)<67)&(z>89)&(z<139))|((abs(x)<45)&(z>475))
    for xx,zz,turn,_ in BRIDGES:
        reserve|=((abs(x-xx)<(18 if turn else 65))&(abs(z-zz)<(65 if turn else 18)))
    rng=random.Random(53319)
    buildings=[]
    for tier,(_,_,rx,rz,level) in enumerate(TIERS[:-1]):
        active=(land.level==tier)&(land.height==level)&~reserve&(land.inset[tier]>=3)
        limits=np.argwhere(active)
        if not len(limits):
            continue
        low,high=limits.min(axis=0),limits.max(axis=0)
        a=Assembler()
        names=list(HOUSES)
        big=names[8:]
        small=names[:4]
        points=[(u+rng.randrange(-5,6),v+rng.randrange(-5,6))
                for stride in (30,21) for u in range(int(low[0])+10,int(high[0])-5,stride)
                for v in range(int(low[1])+10,int(high[1])-5,stride)]
        rng.shuffle(points)
        for u,v in points:
            if not (0<=u<active.shape[0] and 0<=v<active.shape[1] and active[u,v]):
                continue
            xx,zz=u+ox,v+oz
            turn=(round((math.atan2(zz,xx)+math.pi/2)/(math.pi/2)) + rng.randrange(2))%4
            menu=rng.sample(big,2)+rng.sample(names,6)+rng.sample(small,len(small))
            for name in menu:
                asset=load(name,turn)
                bx,y,bz,ex,h,ez=asset.patch.bounds(solid=True)
                ax,_,az=asset.anchor
                lo_u,hi_u=u+bx-ax-2,u+ex-ax+3
                lo_v,hi_v=v+bz-az-2,v+ez-az+3
                if (min(lo_u,lo_v)<0 or hi_u>active.shape[0] or hi_v>active.shape[1]
                        or not active[lo_u:hi_u,lo_v:hi_v].all()):
                    continue
                a.place(asset,xyz(xx,level+1,zz),grounded=False,strategy='carve_air')
                active[lo_u:hi_u,lo_v:hi_v]=False
                buildings.append((name,xx,level+1,zz,turn))
                break
        patch_layer(folder,f'2{tier}_quarters',a.patch)
    _json(folder/'quarters.json',{'counts':Counter(p[0] for p in buildings),'placements':buildings})
    print('District assets',len(buildings),dict(Counter(p[0] for p in buildings)),flush=True)


def plaza_details(a):
    p=a.patch
    for y,z,size in ((180,295,16),(377,47,12),(377,-109,14)):
        for x in (-43,43):
            p.paint(box(x-size,y-1,z-size,x+size,y-1,z+size),'quartz_bricks',
                    lambda u,_,v:(u-C-x)**2+(v-C-z)**2<=size**2)
            p.paint(box(x-size,y,z-size,x+size,y+1,z+size),'bone_block',
                    lambda u,_,v: ((u-C-x)**2+(v-C-z)**2<=size**2)&((u-C-x)**2+(v-C-z)**2>=(size-2)**2))
            p.paint(box(x-size+2,y,z-size+2,x+size-2,y,z+size-2),'water[level=0]',
                    lambda u,_,v: (u-C-x)**2+(v-C-z)**2<(size-2)**2)
            p.paint(box(x-2,y,z-2,x+2,y+3,z+2),'quartz_bricks')
            p.paint(box(x-1,y+4,z-1,x+1,y+7,z+1),'chiseled_quartz_block')
            p.put(*xyz(x,y+8,z),'gold_block')
            for i in (-size-4,size+4):
                p.paint(box(x+i-1,y-1,z-size,x+i+1,y-1,z+size),'moss_block')
                for j in range(-size+1,size,5):
                    p.put(*xyz(x+i,y,z+j),'azure_bluet')
    for sign in (-1,1):
        for z in (375,388,403,418):
            x=sign*23
            p.paint(box(x,132,z,x,139,z),'quartz_pillar[axis=y]')
            p.put(*xyz(x,140,z),'bone_block')
            p.put(*xyz(x+sign,139,z),'lantern[hanging=true]')
            p.put(*xyz(x+sign,140,z),'quartz_bricks')
    return a


def city(folder):
    land=Ridge()
    load=load_library(folder)
    groups={}
    patch_layer(folder,'10_curved_promenades',paving(land))
    groups['15_processional_route']=roads(folder,land)
    districts(folder,land,load)
    middle=Assembler(land)
    for side in (-1,1):
        middle.place(load('trade-street',2 if side<0 else 0),xyz(side*57,132,398),strategy='overwrite')
        for z in (280,312):
            middle.place(load('trade-loggia',1 if side>0 else 3),xyz(side*65,180,z),strategy='overwrite')
        middle.place(load('guild-porch',1 if side>0 else 3),xyz(side*76,239,200),strategy='overwrite')
        middle.place(load('spire-7'),xyz(side*76,239,200),strategy='overwrite')
    middle.place(load('river-gate'),xyz(0,82,510),strategy='carve_air')
    middle.place(load('terrace-portal'),xyz(0,239,200),strategy='carve_air')
    groups['30_hubs']=middle.patch.features
    patch_layer(folder,'30_hubs',merged_patch(middle))
    del middle

    bridges_patch = Assembler(land)
    for index,(x,z,turn,y) in enumerate(BRIDGES):
        p=viaduct(83 if index%2==0 else 75)
        # A bridge is an exposed stone load path. Its foundations start at
        # the actual pier material rather than spanning the ravine opening.
        bridges_patch.place(Prefab(p),xyz(x,y,z),turns=turn,strategy='carve_air',
                            base_materials=('andesite','tuff','stone_bricks'))
    groups['35_ravine_bridges']=bridges_patch.patch.features
    patch_layer(folder,'35_ravine_bridges',merged_patch(bridges_patch))
    del bridges_patch

    royal=Assembler(land)
    for x,z,turn in ((-166,-99,2),(166,-96,2),(165,63,0),(-110,-160,1),(115,-161,3),(0,-154,2)):
        royal.place(load('palace-wing',turn),xyz(x,377,z),strategy='overwrite')
    royal.place(load('blue-rotunda'),xyz(-162,377,74),strategy='overwrite')
    royal.place(load('blue-rotunda'),xyz(74,377,-152),strategy='overwrite')
    towers=[
        ('spire-1',-173,-23),('spire-2',174,-22),
        ('spire-3',-192,-91),('spire-4',188,-96),('spire-5',-208,44),
        ('spire-4',175,62),('spire-6',-113,94),('spire-6',126,107),('spire-5',206,97),
        ('spire-5',-132,-160),('spire-5',136,-163),
        ('spire-3',8,-187),('spire-4',-45,-171),('spire-4',44,-190),
        ('spire-6',-83,-195),('spire-7',87,-206),
    ]
    for name,x,z in towers:
        royal.place(load(name),xyz(x,377,z),strategy='overwrite',
                    base_materials=('andesite','tuff','stone_bricks'))
    for x in (-151,151):
        for z in (-80,30):
            connection=g.columned_portico(3,16,15,9,stories=3,materials=IVORY)
            royal.place(Prefab(connection),xyz(x,430,z),turns=1 if z<0 else 3,
                        grounded=True,strategy='overwrite')
    royal.place(load('great-portal'),xyz(0,377,-24),strategy='carve_air')
    groups['40_royal_citadel']=royal.patch.features
    patch_layer(folder,'40_royal_citadel',merged_patch(royal))
    del royal
    p=plaza_details(Assembler()).patch
    patch_layer(folder,'45_plazas_and_lanterns',p)
    _json(folder/'features.json',groups)
    _json(folder/'palace-plan.json',{'spire_placements':towers,'ravine_bridges':BRIDGES})


def quays(patch,land):
    """Seat the eastern lower galleries into the rock, below the skyline."""
    ox,oz=land.origin
    for start,end,deck in ((-318,-232,69),(-220,-120,74),(-108,-13,62)):
        shore=[]
        for z in range(start-4,end+5):
            grade=land.height[:,z+C-oz]
            shore.append(int(np.flatnonzero(grade>=26)[-1])+ox-C)
        previous=int(np.median(shore[:9]))
        for z in range(start,end+1):
            offset=z-start
            x=int(np.clip(np.median(shore[offset:offset+9]),previous-1,previous+1))
            previous=x
            patch.paint(box(x-14,8,z,x-7,deck+6,z),'quartz_bricks')
            patch.paint(box(x-14,deck+1,z,x+9,deck+3,z),'polished_diorite')
            patch.paint(box(x-9,deck+4,z,x+8,deck+4,z),'calcite')
            patch.put(*xyz(x+8,deck+5,z),'diorite_wall')
            if offset%13 in (0,1) or z==end:
                patch.paint(box(x+8,deck+5,z,x+8,deck+7,z),'bone_block')
            patch.paint(box(x-8,8,z,x+3,12,z),'polished_andesite')
            for base,top in ((13,34),(37,deck)):
                bay=offset%17-8
                arch=top-4+round(5*math.sqrt(max(0,1-(bay/6)**2)))
                narrow=abs(bay)<=5 and 5<offset<end-start-5
                patch.paint(box(x-6,base,z,x+3,top,z),'smooth_quartz')
                if narrow:
                    patch.paint(box(x-6,base+2,z,x+3,min(arch-2,top-2),z),'air')
                    patch.put(*xyz(x+3,min(arch-1,top-1),z),'bone_block')
                if bay in (-6,6):
                    patch.paint(box(x+4,base,z,x+5,top,z),'calcite')
                for course in range(base+5,top,8):
                    if not narrow or course >= arch-2:
                        patch.paint(box(x+2,course,z,x+4,course,z),'quartz_bricks')
                    if bay in (-6,6):
                        patch.put(*xyz(x+5,course,z),'polished_diorite')
                patch.paint(box(x-7,top,z,x+6,top+1,z),'polished_diorite')


def bridge_approaches(patch,land):
    """Carry each viaduct all the way to a usable terrace or rock landing."""
    routes=(
        (((454,180,-20),), ((454,180,140),)),
        (((-508,132,279),), ((-245,180,279),)),
        (((-474,158,-311),(-431,132,-311)), ((-474,132,-54),)),
        (((207,180,-334),), ((363,167,-334),(363,82,-235))),
    )
    corner_pad=13
    flights=[]
    corners=[]
    for index,((x,z,turn,y),exits) in enumerate(zip(BRIDGES,routes,strict=True)):
        edge=(51 if index%2==0 else 47)
        for side,ends in zip((-1,1),exits,strict=True):
            start=(x + side*edge*(not turn),y+73,z + side*edge*turn)
            legs=[]
            for i,end in enumerate(ends):
                axis=0 if start[0]!=end[0] else 2
                sign=1 if end[axis]>start[axis] else -1
                ramp_start,ramp_end=list(start),list(end)
                if i:
                    ramp_start[axis]+=sign*corner_pad
                    legs.append((start,tuple(ramp_start)))
                if i+1<len(ends):
                    ramp_end[axis]-=sign*corner_pad
                legs.append((tuple(ramp_start),tuple(ramp_end)))
                if i+1<len(ends):
                    legs.append((tuple(ramp_end),end))
                start=end
            for start,end in legs:
                flight=g.grounded_stairway(xyz(*start),xyz(*end),19,materials=IVORY,palette=patch.palette)
                for step,(xx,yy,zz) in enumerate(flight.features[0]['cells']):
                    along_x=int(start[0]!=end[0])
                    along_z=1-along_x
                    side_distance=abs(step%26-13)
                    shoulder=5+round(15*math.sqrt(max(0,1-(side_distance/12)**2)))
                    for across in range(-7,8):
                        px,pz=xx+along_z*across,zz+along_x*across
                        grade=land.ground_at(px,pz)
                        top=yy-2
                        bottom=max((grade or 0)-2,top-(25-shoulder))
                        if side_distance>=11:
                            bottom=min(bottom,max((grade or 0)-2,0))
                        if bottom<=top:
                            patch.paint((px,bottom,pz,px,top,pz),
                                        'quartz_bricks' if abs(across)>5 else 'smooth_quartz')
                cut_stair_clearance(flight,land,flight.features[0],headroom=5,
                                    retaining='polished_diorite')
                flights.append(flight)
            corners.extend(ends[:-1])
    for flight in flights:
        for part in flight:
            patch.write((part.cx*16,part.sy*16,part.cz*16),part.ids,'carve_air')
        patch.features.extend(flight.features)
    for x,y,z in corners:
        radius=corner_pad-1
        patch.paint(box(x-radius,y-2,z-radius,x+radius,y,z+radius),'polished_diorite')
        patch.paint(box(x-radius,y+1,z-radius,x+radius,y+5,z+radius),'air')


def portal_reveals(patch):
    """Dress the summit end walls and open the read of the stair behind the terrace portal."""
    for side in (-1,1):
        def facing(inner,outer,base,top,start,end,state):
            a,b=sorted((side*inner,side*outer))
            patch.paint(box(a,base,start,b,top,end),state)

        # Cut only the aperture-side shoulders. The upper terrace and its
        # foundations are retained behind the carved rock and stone loggias.
        for z in range(168,182):
            flare=41+(z-168)//4
            facing(flare,45,248,300,z,z,'air')
            facing(flare+1,48,241,247,z,z,'polished_andesite')
            facing(flare+1,48,248,299,z,z,'quartz_bricks')
            facing(flare,49,300,303,z,z,'polished_diorite')
            for floor,top in ((250,271),(275,296)):
                u=z-174
                soffit=top-4+round(4*math.sqrt(max(0,1-(u/5)**2)))
                if abs(u)<=4:
                    facing(flare+1,flare+3,floor+1,soffit,z,z,'air')
                    facing(flare+4,flare+4,floor+3,soffit-2,z,z,'blue_stained_glass')
                    facing(flare,flare+3,floor,floor,z,z,'polished_diorite')
                    facing(flare,flare+3,soffit+1,soffit+1,z,z,'bone_block')
                if abs(u)==5:
                    facing(flare,flare+2,floor,top,z,z,'quartz_pillar[axis=y]')
                facing(flare,48,top+1,top+2,z,z,'calcite')

        # Both end walls of the giant arch have attached lancet panels. The
        # shallow carving stays entirely outside its registered arch volume.
        for z in (-59,-45,-31,-17,-3,11):
            for y in (557,584,611,638,665):
                facing(148,150,y,y+2,z-5,z+5,'polished_diorite')
                facing(148,150,y+3,y+19,z-4,z+4,'quartz_bricks')
                for offset in range(-3,4):
                    top=y+19-abs(offset)*2
                    facing(148,150,y+3,top,z+offset,z+offset,'air')
                    facing(147,147,y+4,top-1,z+offset,z+offset,'blue_stained_glass')
                    facing(148,151,top+1,top+1,z+offset,z+offset,'bone_block')
                for offset in (-5,5):
                    facing(148,151,y,y+20,z+offset,z+offset,'quartz_pillar[axis=y]')
            for y in (553,579,606,633,660,688):
                facing(148,152,y,y+1,z-6,z+6,'polished_diorite')


def polish(folder, *, shoreline=quays):
    land=Ridge()
    source=_Source(folder/'server'/'world')
    patch=VoxelPatch()
    prior_audit=folder/'draft-audit.json'
    if not prior_audit.exists():
        (folder/'audit.json').replace(prior_audit)
    draft=json.loads(prior_audit.read_text(encoding='utf-8'))
    # These two narrow cut remnants are from the stairs, beside the lightwell.
    for item in draft['errors']:
        if item['kind']!='floating_component':
            continue
        x,y,z,a,b,c=item['bbox']
        if not (C-28<=x<=a<=C-24 and 263<=y<=b<=308 and C+230<=z<=c<=C+232):
            raise ValueError(f'Unexpected draft stone remnant {item}')
        for i in range(x,a+1):
            for j in range(y,b+1):
                for k in range(z,c+1):
                    if source.state(i,j,k).split('[')[0] in {AIR,
                            'minecraft:quartz_bricks','minecraft:calcite',
                            'minecraft:smooth_quartz','minecraft:polished_diorite'}:
                        patch.put(i,j,k,'air')
    shoreline(patch,land)
    bridge_approaches(patch,land)
    portal_reveals(patch)
    groups=json.loads((folder/'features.json').read_text(encoding='utf-8'))
    groups['47_reviewed_stonework']=patch.features
    previous=folder/'47_reviewed_stonework-write.json'
    if previous.exists():
        previous.replace(folder/'draft-stonework-write.json')
    patch_layer(folder,'47_reviewed_stonework',patch)
    _json(folder/'features.json',groups)



def landscape(folder, land=None):
    name='50_water_and_groves'
    previous=folder/f'{name}-write.json'
    if previous.exists():
        previous.replace(folder/'draft-landscape-write.json')
        stage(folder,name,iter(()),Palette())
    land=Ridge() if land is None else land
    source=_Source(folder/'server'/'world')
    p=VoxelPatch()
    rng=random.Random(45811)
    x0,z0=land.origin
    known_rock={'minecraft:basalt','minecraft:andesite','minecraft:stone','minecraft:tuff',
                'minecraft:moss_block','minecraft:gravel','minecraft:grass_block'}
    protected=defaultdict(list)
    groups=json.loads((folder/'features.json').read_text(encoding='utf-8'))
    for entries in groups.values():
        for entry in entries:
            for (x,low,z),(_,high,_) in entry.get('clearance_spans',()):
                protected[x,z].append((low,high))

    def clear(x,y,z):
        return not any(low<=y<=high for low,high in protected.get((x,z),()))

    def water_space(x,y,z):
        return clear(x,y,z) and source.state(x,y,z)==AIR

    incidents=[]
    for index,heading in enumerate(VALLEYS):
        direction=np.angle(np.exp(1j*(land.heading-heading)))
        zone=(abs(direction)<.28) & (land.radius>.49) & (land.radius<.97)
        candidates=[]
        for dx,dz in ((1,0),(-1,0),(0,1),(0,-1)):
            rear=np.roll(np.roll(land.height,-dx,0),-dz,1)
            difference=rear-land.height
            marks=np.argwhere(zone & land.rock & (land.height>28) & (difference>34)&(difference<190))
            for x,z in marks:
                candidates.append((int(x),int(z),dx,dz))
        if not candidates:
            continue
        selected=[]
        for wanted in (.66,.83):
            choices=[cell for cell in candidates if all(abs(cell[0]-s[0])+abs(cell[1]-s[1])>65 for s in selected)]
            def weight(cell):
                x,z,dx,dz=cell
                gradient=int(land.height[x+dx,z+dz]-land.height[x,z])
                favorable=int(land.level[x+dx,z+dz] in (2,3,4))
                return abs(wanted-float(land.radius[x,z]))*270 - gradient*.16 - favorable*7
            if not choices:
                continue
            x,z,dx,dz=min(choices,key=weight)
            selected.append((x,z,dx,dz))
            cap=int(land.height[x+dx,z+dz])
            lowest=cap
            placed=0
            for step in range(-3,4):
                i,j=x-dz*step,z+dx*step
                bottom=int(land.height[i,j])
                if not 10 < bottom < cap-17:
                    continue
                highest=cap-abs(step)//2
                for y in range(bottom+1,highest+1):
                    point=(i+x0,y,j+z0)
                    if water_space(*point):
                        p.put(*point,'water[level=0]' if y==highest else 'water[level=8]')
                        placed+=1
                lowest=min(lowest,bottom)
                for n in range(1,5):
                    xx,zz=i-dx*n,j-dz*n
                    if land.height[xx,zz] <= bottom and water_space(xx+x0,bottom+1,zz+z0):
                        p.put(xx+x0,bottom+1,zz+z0,'water[level=0]')
            incidents.append({'valley':index+1,'from':(x+x0,cap,z+z0),'to_y':lowest,'water_blocks':placed})

    groves=[]
    for u in range(28,land.height.shape[0]-28,32):
        for v in range(28,land.height.shape[1]-28,28):
            x,z=u+rng.randint(-11,11),v+rng.randint(-10,10)
            y=int(land.height[x,z])
            if y<17 or y>375 or (abs(x+x0-C)<105 and z+z0-C>170):
                continue
            if not land.rock[x,z] and rng.random()>.45:
                continue
            trees=[]
            for _ in range(rng.randint(2,6)):
                xx,zz=x+rng.randint(-11,11),z+rng.randint(-11,11)
                y=int(land.height[xx,zz])
                if y<17:
                    continue
                a,b=xx+x0,zz+z0
                foundation=source.state(a,y,b)
                if (source.state(a,y+1,b)!=AIR or p.state(a,y+1,b) is not None
                        or foundation==AIR or 'water' in foundation):
                    continue
                height=rng.randint(7,19)
                if any(not water_space(a,y+h,b) for h in range(1,height+3)):
                    continue
                tree=g.foliage_cluster(rng.randrange(200_000),1,radius=0,height=height)
                for part in tree:
                    for i,j,k in np.argwhere(part.ids<len(tree.palette)):
                        state=tree.palette[int(part.ids[i,j,k])]
                        target=(a+part.cx*16+int(i),y+1+part.sy*16+int(j),b+part.cz*16+int(k))
                        if water_space(*target) and ('spruce_log' in state or p.state(*target) is None):
                            p.put(*target,state)
                for i,j in ((0,1),(0,-1),(1,0),(-1,0)):
                    if clear(a+i,y,b+j) and source.state(a+i,y+1,b+j)==AIR and source.state(a+i,y,b+j)!=AIR:
                        p.put(a+i,y,b+j,'moss_block')
                if foundation in known_rock:
                    front_x,front_z=a,b+2
                    for drop in range(0,rng.randint(2,9)):
                        if (water_space(front_x,y-drop,front_z)
                                and source.state(front_x,y-drop,front_z-1)!=AIR):
                            p.put(front_x,y-drop,front_z,'vine[north=true]')
                trees.append((a,y,b))
            if trees:
                groves.append(trees)
    _json(folder/'landscape.json',{'waterfalls':incidents,'groves':len(groves),
                                    'trees':sum(len(group) for group in groves)})
    patch_layer(folder,name,p)


def check(folder,gate=False):
    with client(folder/'audit-mcp.log') as mcp:
        mcp.connect()
        groups=json.loads((folder/'features.json').read_text(encoding='utf-8'))
        for layer,entries in groups.items():
            mcp.tool('mega_layer_commit',world_id=folder.name,layer=layer,features=entries)
        r=mcp.tool('mega_audit',world_id=folder.name)
    warning=Counter(x['kind'] for x in r['warnings'])
    coverage={k:tuple(round(v[key]*100,2) for key in ('building_share','bare_terrain_share'))
              for k,v in r['coverage'].items()}
    print(r['stats'],coverage,warning,r['seconds'],flush=True)
    print([(x['kind'],x['bbox'],x['voxel_count'],x.get('block_counts')) for x in r['errors'][:22]],flush=True)
    if gate:
        require_pass(r)


def require_pass(report):
    coverage=report['coverage']
    share=[entry['building_share'] for entry in coverage.values()]
    if (not report['passed'] or set(coverage)!={'top','south','north','east','west'}
            or any(not .65<=v<=.78 for v in share)
            or sum(x['kind']=='barcode_facade' for x in report['warnings'])>10):
        raise ValueError('The final city has not passed its geometry, five-view coverage and facade gates')


def review(folder,mode,selected=(), *, final_light=False, extra_views=None, view_light=None):
    views={name:(name,None,None) for name in ('south','north','east','west')}
    views['plan']=('top',None,None)
    views.update({
      'path-traced':('perspective',(878,684,1680, 0,284,-41,54),None),
      'street-hero':('perspective',(0,134,419, 0,343,70,94),None),
      'royal-arch-south':('perspective',(359,686,496, 0,570,-41,53),box(-320,290,-301,320,833,164)),
      'royal-arch-north':('perspective',(-361,709,-524, 0,590,-29,53),box(-317,287,-302,319,841,164)),
      'palace-east':('perspective',(668,669,253, 3,551,-55,54),box(-321,299,-308,320,843,175)),
      'terrace-arch':('perspective',(57,357,348, 0,300,194,61),box(-160,170,122,170,577,333)),
      'district':('perspective',(590,367,489, 326,215,267,56),box(109,75,51,630,468,409)),
      'processional-way':('perspective',(139,284,586, 0,196,363,57),box(-143,73,197,143,452,556)),
      'ravine-west':('perspective',(-660,377,561, -357,137,257,56),box(-640,18,105,-106 if final_light else -154,470,473)),
    })
    views.update(extra_views or {})
    dawn={'north':318,'west':233,'royal-arch-north':319,'street-hero':147,'ravine-west':202}
    with client(folder/f'render-{mode}-mcp.log') as mcp:
        mcp.connect()
        for name,(view,shot,bounds) in views.items():
            if selected and name not in selected:
                continue
            if mode=='software' and name in ('path-traced','street-hero'):
                continue
            if mode=='chunky' and name not in ('path-traced','street-hero'):
                continue
            if mode=='draft' and not selected and name not in ('south','plan','street-hero','royal-arch-south','terrace-arch','ravine-west'):
                continue
            sun={**SUN,'azimuth':dawn.get(name,131)}
            if final_light and name in ('path-traced','street-hero'):
                sun.update(elevation=24 if name=='street-hero' else 27,
                           azimuth=103 if name=='street-hero' else 123)
            sun.update((view_light or {}).get(name,{}))
            kwargs=dict(world_id=folder.name,name=f'draft-{name}' if mode=='draft' else name,view=view,sun=sun,
                        width=810 if mode=='draft' else 1550,height=570 if mode=='draft' else 1000)
            if shot:
                kwargs['camera']={'eye':xyz(*shot[:3]),'target':xyz(*shot[3:6]),'fov':shot[6]}
            if bounds is not None:
                kwargs['bounds']=bounds
            if mode=='chunky':
                kwargs.update(quality='final',use_chunky=True,spp=24)
                if final_light:
                    kwargs['exposure']=.75
            result=mcp.tool('mega_render',**kwargs)
            print(name,result['engine'],result['seconds'],result['image'],flush=True)
            if mode=='chunky' and result['engine']!='chunky':
                raise RuntimeError(result['chunky'])


def finish(folder, *, extra_points=()):
    report=json.loads((folder/'audit.json').read_text(encoding='utf-8'))
    require_pass(report)
    land=Ridge()
    source=_Source(folder/'server'/'world')
    spawn=xyz(0,83,528)
    if source.state(*spawn)!=AIR or source.state(spawn[0],82,spawn[2])==AIR:
        raise ValueError('Starting deck is invalid')
    points={xyz(0,y,z) for z,y in ROUTE} | set(extra_points)
    for i,(ox,oz,rx,rz,_) in enumerate(TIERS):
        for bearing in range(0,360,22):
            angle=math.radians(bearing)
            x,z=round(ox+.9*rx*math.cos(angle)),round(oz+.9*rz*math.sin(angle))
            surface=land.ground_at(C+x,C+z)
            if surface is not None:
                points.update((xyz(x,surface,z),xyz(x,surface+8,z)))
    points.update((xyz(-173,814,-23),xyz(174,793,-22),xyz(0,641,-24)))
    groups=json.loads((folder/'features.json').read_text(encoding='utf-8'))
    for layer in ('35_ravine_bridges','47_reviewed_stonework'):
        for entry in groups[layer]:
            treads=entry.get('cells')
            if treads:
                for x,y,z in (treads[0],treads[len(treads)//2],treads[-1]):
                    points.update(((x,y,z),(x,y+2,z)))
            else:
                spans=entry['clearance_spans']
                x,y,z=spans[len(spans)//2][0]
                points.add((x,y,z))
    samples=[{'xyz':p,'state':source.state(*p)} for p in sorted(points)]
    with client(folder/'finalize-mcp.log') as mcp:
        mcp.connect()
        print(mcp.tool('mega_world_finalize',world_id=folder.name,export_name='Ivory-Cliff-Citadel',
                       spawn=spawn,checks=samples),flush=True)



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['init','terrain','assets','accept','city','landscape','audit','gate','draft','polish',
                                         'software','chunky','finish'])
    parser.add_argument('--id')
    parser.add_argument('--asset',nargs='+',choices=ASSETS)
    parser.add_argument('--view',nargs='+')
    args = parser.parse_args()
    if args.action=='init':
        init()
    elif args.id and (folder:=AUDIT/Path(args.id).name).joinpath('site.json').is_file():
        if args.action=='terrain':
            terrain(folder)
        elif args.action=='city':
            city(folder)
        elif args.action in ('assets','accept'):
            {'assets':assets,'accept':accept}[args.action](folder,args.asset or ())
        elif args.action in ('draft','software','chunky'):
            review(folder,args.action,args.view or ())
        elif args.action in ('audit','gate'):
            check(folder,args.action=='gate')
        else:
            {'landscape':landscape,'polish':polish,'finish':finish}[args.action](folder)
    else:
        parser.error('Provide the new isolated world ID')


if __name__=='__main__':
    main()
