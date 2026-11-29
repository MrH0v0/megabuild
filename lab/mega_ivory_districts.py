"""Architectural programs for the Ivory Cliff street parcels."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import copy
from dataclasses import dataclass
from enum import IntEnum
import json
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from lab.mega_runtime import AUDIT
from megabuild.anvil import Palette,SparseSection,SECTION_SHAPE,UNSET
from megabuild.mcp_server import _json


class Use(IntEnum):
    HOUSES = 1
    MARKET = 2
    ACADEMY = 3
    LOGGIA = 4
    CHAPEL = 5
    ROTUNDA = 6


class Form(IntEnum):
    GABLE = 1
    SHED = 2
    TERRACE = 3
    NAVE = 4
    SPIRE = 5
    DRUM = 6
    SHOP = 7


@dataclass(frozen=True,slots=True)
class Mass:
    wall: np.ndarray
    roof: np.ndarray
    form: np.ndarray
    rib: np.ndarray
    partition: np.ndarray


def lot_masses(use,u,v,half_width,half_depth,seed):
    """Relative heights and roof forms in a parcel's tangent coordinates."""
    # Use world-size proportions to keep roofs and domes recognizable on
    # narrow or clipped parcels, without overflowing their street envelope.
    inside=(abs(u)<.995)&(abs(v)<.995)
    units=max(2,min(7,round(2*half_width/10)))
    row=(u+1)*.5*units
    bay=np.floor(row).astype(int)
    house_cross=2*(row-bay)-1
    pitched=np.maximum(0,1-abs(house_cross))
    split=.10*np.sin((bay+seed)*1.67)
    side=(v>split).astype(int)
    front=abs(v-split)
    setback=((bay*3+side+seed)%5==0)&(abs(v)>.87)
    passage=(front<.043)&((bay+seed)%5!=0)
    houses=inside&~setback&~passage
    house_top=13+((bay*7+side*3+seed)%5)*4
    hip=(bay+2*side+seed)%4==1
    cross_ridge=np.maximum(0,1-abs(front-.24)*3.5)
    rise=np.select([hip,(bay+side+seed)%5==2],
                   [np.minimum(pitched,np.maximum(0,1.9*(1-abs(v)))),
                    np.minimum(cross_ridge,1.8*pitched)],default=pitched)
    house_roof=np.floor(rise*(6+(bay+seed)%5)).astype(int)

    if use==Use.HOUSES:
        return Mass(np.where(houses,house_top,0),house_roof,
                    np.full(u.shape,Form.GABLE),abs(house_cross)<.13,
                    (abs(house_cross)>.89)&(front>.13))

    if use==Use.MARKET:
        hall=(abs(v)<.34)&(abs(u)<.98)
        booths=(abs(v)>.367)&(abs(v)<.985)&(abs(u)<.99)
        courts=(abs(u)>.88)&(abs(v)<.36)
        filled=(hall|booths)&inside&~courts
        wall=np.where(filled,np.where(hall,22,11+((bay+seed)%3)*2),0)
        roof=np.where(hall,12*np.maximum(0,1-abs(v)/.34),6*pitched)
        return Mass(wall,roof,np.where(hall,Form.SHED,Form.SHOP),np.where(hall,abs(v)<.065,abs(house_cross)<.14),
                    booths&(abs(house_cross)>.88))

    if use==Use.ACADEMY:
        # One high lecture wing, two loggia wings and a short entrance range.
        sign=-1 if seed%2 else 1
        rear=v*sign<-.27
        side=abs(u)>.46
        entrance=((v*sign>.55)&(-.46<u)&(u<-.03))|((v*sign>.48)&(.23<u)&(u<.49))
        filled=(rear|side|entrance)&inside
        central=rear&(abs(u)<.70)
        wall=np.where(filled,np.where(central,27,np.where(side,17+(u>0)*4,13)),0)
        roof=np.where(central,np.maximum(0,8-abs(v*sign+.65)*25),1+(side&(abs(u)>.86))*3)
        return Mass(wall,roof,np.where(central,Form.GABLE,Form.TERRACE),
                    np.where(central,abs(v*sign+.65)<.06,abs(u)>.87),np.zeros_like(inside))

    if use==Use.LOGGIA:
        # The arcs at each end are set back from a landscaped forecourt.
        curve=v-.29*u*u
        court=(u*u/.46**2+(v-.18)**2/.48**2)<1
        front_wall=(curve<.79)|(abs(u)>.35)
        filled=inside&~court&front_wall
        wall=np.where(filled,np.where(curve<-.47,30,np.where(curve<.02,23,14)),0)
        return Mass(wall,np.zeros(u.shape),np.full(u.shape,Form.TERRACE),
                    (abs(curve+.47)<.065)|(abs(curve-.02)<.065),np.zeros_like(inside))

    if use==Use.CHAPEL:
        nave=(abs(u)<.33)&(v>-.93)&(v<.61)
        apse=(u/.33)**2+((v-.6)/.33)**2<1
        transept=(abs(u)<.67)&(abs(v-.06)<.16)
        aisles=(abs(u)<.57)&(v>-.71)&(v<.63)
        tower_radius=np.maximum(abs(abs(u)-.35)/.145,abs(v+.67)/.16)
        towers=(tower_radius<1)&(abs(u)<.59)
        precinct=((abs(u)>.58)&(abs(v)>.11)&houses)|((abs(u)>.29)&(v>.73))
        filled=(nave|apse|transept|aisles|towers|precinct)&inside
        tall=nave|apse|transept
        wall=np.where(filled,np.where(towers,34,np.where(tall,29,np.where(aisles,17,house_top))),0)
        slate=np.where(nave|apse,np.maximum(0,14-abs(u)*38),np.maximum(0,8-abs(v-.06)*40))
        roof=np.where(towers,19*np.maximum(0,1-tower_radius),np.where(tall,slate,np.where(aisles,2,house_roof)))
        return Mass(wall,roof,np.where(towers,Form.SPIRE,np.where(tall|aisles,Form.NAVE,Form.GABLE)),
                    (abs(u)<.08)|((abs(v-.06)<.04)&transept),np.zeros_like(inside))

    # A round arcaded drum with a lower prostyle entrance and side wings.
    x,z=u*half_width,(v+.08)*half_depth
    radius=min(half_width*.84,half_depth*.84)
    distance=np.hypot(x,z)
    drum=distance<=radius
    porch=(abs(u)<.44)&(v>.29)&(v<.95)
    wings=((abs(u)>.56)&(abs(v)<.90))|((abs(u)>.25)&(v<-.64))
    wall=np.where(inside&(drum|porch|wings),np.where(drum,26+2*(seed%4),np.where(porch,13,17)),0)
    roof=np.where(drum,.77*np.sqrt(np.maximum(0,radius*radius-distance*distance)),0)
    angle=np.arctan2(z,x)
    return Mass(wall,roof,np.where(drum,Form.DRUM,Form.TERRACE),
                abs(np.sin(4*angle))*distance<1.35,np.zeros_like(inside))


# Placement hierarchy follows each district's public space and movement. The
# layout uses dominant uses and mixes in the other types at different scales.
PRIMARY = ((Use.LOGGIA,Use.HOUSES,Use.LOGGIA,Use.ACADEMY,Use.HOUSES),
           (Use.HOUSES,Use.MARKET,Use.HOUSES,Use.MARKET,Use.HOUSES),
           (Use.ACADEMY,Use.HOUSES,Use.LOGGIA,Use.ACADEMY,Use.HOUSES),
           (Use.HOUSES,Use.HOUSES,Use.ACADEMY,Use.HOUSES,Use.MARKET))


@dataclass(slots=True)
class District:
    wall: np.ndarray
    top: np.ndarray
    form: np.ndarray
    ribs: np.ndarray
    partition: np.ndarray
    family: np.ndarray
    along: np.ndarray
    tone: np.ndarray
    buildings: np.ndarray
    gardens: np.ndarray
    counts: Counter


def assign_sites(centers):
    """Assign a small civic and parish hierarchy before placing everyday lots."""
    assigned={}
    for public,anchors in (
        (Use.ROTUNDA,((315,.62),(371,.49),(424,1.08),(322,2.38),(377,4.04),(437,5.21),(319,5.86),(414,6.15))),
        (Use.CHAPEL,((321,.96),(437,2.20),(375,2.83),(321,3.53),(426,4.21),(377,5.58),(461,6.05))),
    ):
        for radius,angle in anchors:
            candidates=[(idx,(r-radius)**2+(radius*math.remainder(a-angle,math.tau))**2)
                        for idx,(r,a,_,size) in centers.items() if idx not in assigned and size>1100]
            if candidates:
                pid,d=min(candidates,key=lambda pair:pair[1])
                if d<63**2:
                    assigned[pid]=public
    for pid,(_,_,ward,size) in centers.items():
        if pid in assigned:
            continue
        variant=((pid*2654435761)&0xffffff)%len(PRIMARY[ward])
        assigned[pid]=PRIMARY[ward][variant] if size>150 else Use.HOUSES
    return assigned


def design(land, *, public_reserve=None):
    grid=land.grid
    available=(grid.parcel>=0)&~land.locked&(grid.radius>230)&(land.height>=1)
    shape=grid.radius.shape
    wall=np.zeros(shape,np.int16)
    top=np.zeros_like(wall)
    form=np.zeros(shape,np.uint8)
    family=np.zeros_like(form)
    tone=np.zeros_like(form)
    ribs=np.zeros(shape,bool)
    partition=np.zeros_like(ribs)
    along=np.zeros(shape,np.int16)
    # Group sparse coordinates once, and use the parcel's circular mean for
    # the tangent. No world-axis bounding box is used as a building outline.
    points=np.argwhere(available)
    ids=grid.parcel[tuple(points.T)]
    order=np.argsort(ids,kind='stable')
    ordered=points[order]
    seq=ids[order]
    unique,starts=np.unique(seq,return_index=True)
    parcels=dict(zip(unique,np.split(ordered,starts[1:]),strict=True))
    centers={}
    for pid,cells in parcels.items():
        uv=tuple(cells.T)
        radius=float(grid.radius[uv].mean())
        v=grid.bearing[uv]
        angle=math.atan2(np.sin(v).mean(),np.cos(v).mean())%math.tau
        centers[pid]=(radius,angle,int(angle//(math.pi/2)),len(cells))
    programs=assign_sites(centers)
    counts=Counter()
    for pid,cells in parcels.items():
        i,j=cells.T
        radius,angle,_,_=centers[pid]
        along_arc=radius*np.angle(np.exp(1j*(grid.bearing[i,j]-angle)))
        along_r=grid.radius[i,j]-radius
        half_w=max(4,(along_arc.max()-along_arc.min()+1)*.5)
        half_d=max(4,(along_r.max()-along_r.min()+1)*.5)
        if len(i)<16:
            continue
        u=(along_arc-(along_arc.min()+along_arc.max())*.5)/half_w
        v=(along_r-(along_r.min()+along_r.max())*.5)/half_d
        program=programs[pid]
        seed=int(pid%643)
        m=lot_masses(program,u,v,half_w,half_d,seed)
        wall[i,j]=m.wall
        top[i,j]=m.wall+np.floor(m.roof).astype(np.int16)
        form[i,j]=m.form
        family[i,j]=program
        tone[i,j]=(seed+np.floor((u+1)*half_w/9).astype(int))%7
        ribs[i,j]=m.rib
        partition[i,j]=m.partition
        # Phase openings along the actual tangent on ring faces and along
        # the radius on spoke and court sides.
        along[i,j]=np.floor(np.where(grid.depth[i,j]<grid.frontage[i,j],along_arc,along_r)).astype(int)+seed
        if np.any(m.wall):
            counts[program.name.lower()]+=1
    buildings=wall>0
    if public_reserve is not None:
        buildings &= ~public_reserve
    # Omit isolated raster tips before meshing; every kept cell has a shared
    # party wall or roof edge with at least one structurally adjacent cell.
    neighbors=sum(np.roll(buildings,shift,axis).astype(np.uint8) for axis in (0,1) for shift in (-1,1))
    buildings &= neighbors>0
    gardens=available&~buildings&~grid.pavement
    if public_reserve is not None:
        # Only courtyards allocated in a surviving building lot retain the
        # small historic planting treatment. Public land uses its own design.
        enclosed = np.unique(grid.parcel[buildings])
        gardens &= ~public_reserve & (wall==0) & np.isin(grid.parcel,enclosed)
        counts = Counter(Use(int(family[tuple(parcels[pid][0])])).name.lower() for pid in enclosed)
    return District(wall,top,form,ribs,partition,family,along,tone,buildings,gardens,counts)


def masonry_sections(land,model,palette):
    ox,oz=land.origin
    x0,_,z0,x1,_,z1=land.bounds
    pale,gray,cream,ivory,dark,slate,glass,cyan,blue,lapis,gold,stone,red,lamp = map(palette.id,(
        'calcite','polished_diorite','smooth_sandstone','smooth_quartz','andesite','stone_bricks',
        'blue_stained_glass','light_blue_stained_glass','blue_concrete','lapis_block','gold_block',
        'quartz_bricks','terracotta','lantern[hanging=true]'))
    wall=np.where(model.buildings,model.wall,0)
    edge=sum(np.roll(model.buildings,shift,axis).astype(np.uint8) for axis in (0,1) for shift in (-1,1))<4
    inset=sum(np.roll(edge,shift,axis).astype(np.uint8) for axis in (0,1) for shift in (-1,1))>0
    # Guard the real terrain datum: different levels produce grade steps in a
    # few lots crossing incomplete historical boundaries.
    least=np.minimum.reduce([np.roll(np.where(model.buildings,wall+land.height,0),s,axis)
                             for axis in (0,1) for s in (-1,1)])
    for cx in range(x0//16,x1//16+1):
        for cz in range(z0//16,z1//16+1):
            lx,lz=max(cx*16,x0),max(cz*16,z0)
            hx,hz=min(cx*16+16,x1+1),min(cz*16+16,z1+1)
            a=np.s_[lx-ox:hx-ox,lz-oz:hz-oz]
            if not model.buildings[a].any():
                continue
            local=np.s_[lx%16:lx%16+hx-lx,:,lz%16:lz%16+hz-lz]
            base=land.height[a][:,None,:]
            h=wall[a][:,None,:]
            roof=model.top[a][:,None,:]
            exists=model.buildings[a][:,None,:]
            rib=model.ribs[a][:,None,:]
            kind=model.form[a][:,None,:]
            tone=model.tone[a][:,None,:]
            family=model.family[a][:,None,:]
            phase=model.along[a][:,None,:]
            face=edge[a][:,None,:]
            inset_face=inset[a][:,None,:]
            inner=least[a][:,None,:]
            partition=model.partition[a][:,None,:]
            public=(family!=Use.HOUSES)
            church=(kind==Form.NAVE)|(kind==Form.SPIRE)
            round_hall=kind==Form.DRUM
            commerce=(kind==Form.SHED)|(kind==Form.SHOP)
            open_hall=(kind==Form.SHED)|((kind==Form.NAVE)&(h>=28))|round_hall
            interval=np.where((family==Use.ACADEMY)|church,8,np.where(public,10,7))
            mid=interval//2
            slot=phase%interval
            bay=abs(slot-mid)
            spring=np.where(round_hall|commerce,7,np.where(public,6,4))
            arch_rise=np.sqrt(np.maximum(0,1-(bay/np.maximum(2,mid-1))**2))*np.where(church,5,4)
            for sy in range(int(base[exists].min())//16,(int((base+roof)[exists].max())+1)//16+1):
                global_y=np.arange(sy*16,sy*16+16)[None,:,None]
                y=global_y-base
                volume=exists&(y>=0)&(y<=roof)
                arr=np.full(volume.shape,UNSET,np.uint16)
                arr[volume]=0
                visible=face|(global_y>inner)
                height_floor=np.where(public,9,7)
                # Tie the lower arch heads into a solid course; at rasterized
                # corners a lintel with no bearing cell would otherwise float.
                arcade_top=np.where(open_hall|commerce,12,np.where(public,11,9))
                floor=(y<=1)|(y==arcade_top)|((~open_hall)&(y%height_floor==0)&(y<h-1)&(y>arcade_top))
                body=volume&(y<=h)
                wall_cells=body&(visible|inset_face|partition|floor)
                cornice=(y==h)|(y==h-1)|((y%height_floor==0)&~open_hall)|(y<=2)
                jamb=(slot==0)|(slot==1)
                plaster=np.where((family==Use.MARKET)|(tone%3==1),cream,ivory)
                walls=np.where(y<=2,np.where(round_hall|church,gray,stone),
                               np.where(cornice|jamb,np.where(tone%4==2,pale,stone),plaster))
                arr[wall_cells]=np.broadcast_to(walls,arr.shape)[wall_cells]
                low_open=body&(visible|inset_face)&(y>=2)&(y<arcade_top)&(y<=spring+arch_rise)&(bay<=mid-2)
                low_open &= ~partition & np.where(public,True,(bay<=1)&(slot%2==0))
                arr[low_open]=0
                upper_arch=np.where(church,4+np.maximum(0,5-bay*2),5+np.maximum(0,2-bay))
                band_y=np.where(church|open_hall,y-12,y%height_floor)
                opening=body&(visible|inset_face)&~partition&~floor&(y>=11)&(y<h-2)&(bay<=2)&(band_y>=2)&(band_y<=upper_arch)
                arr[opening & visible]=0
                glazing=np.where((slot==mid)&(band_y<5),stone,np.where(tone%3==0,cyan,glass))
                back=opening&~visible
                arr[back]=np.broadcast_to(glazing,arr.shape)[back]
                # A recessed stall mantel and narrow textile/copper accents.
                awning=body&visible&commerce&~low_open&(y==spring+2)&(bay<=2)
                arr[awning]=np.broadcast_to(np.where((slot+y)%3==0,pale,np.where(tone%3==0,red,blue)),arr.shape)[awning]
                light=body&~visible&inset_face&commerce&(y==spring+2)&(bay==0)&~partition
                arr[light]=lamp
                roof_skin=volume&(y>=np.maximum(h,roof-2))
                pitched=(kind==Form.GABLE)|(kind==Form.SHOP)|(kind==Form.SHED)
                crest=(y==roof)&rib
                roofstone=np.where(church,np.where(crest,pale,slate),
                            np.where(round_hall,np.where(rib,gold,np.where((y+tone)%5==0,blue,lapis)),
                            np.where(pitched,np.where(crest,gray,np.where(tone%3==0,gray,np.where(tone%3==1,cream,pale))),
                                     np.where(crest,stone,np.where(tone%3==0,gray,pale)))))
                # Seat the stepped roofs on the gables, and give low terraces
                # deliberate balustrades rather than defensive parapets.
                gable=volume&(y>h)&(visible|rib)&~round_hall
                arr[gable]=np.broadcast_to(np.where(church,stone,plaster),arr.shape)[gable]
                arr[roof_skin]=np.broadcast_to(roofstone,arr.shape)[roof_skin]
                # On a high-to-low wall transition this section is an exposed
                # clerestory (not the low wing's roof). Connect the upper
                # skin from below on the ridge, drum or exterior where needed.
                roof_support=volume&(y>h)&(y<roof-2)&(rib|(round_hall&visible))
                arr[roof_support]=stone
                railing=exists&visible&(kind==Form.TERRACE)&(slot%3!=1)&(y==roof+1)
                arr[railing]=pale
                result=np.full(SECTION_SHAPE,UNSET,np.uint16)
                result[local]=arr
                yield SparseSection(cx,sy,cz,result)


def build(folder, *, public_realm=False):
    from lab import mega_ivory_urban as urban
    from lab.mega_ivory_city import stage, store

    land=urban.RingTerrain()
    realm = designed_public_realm(land) if public_realm else None
    model=design(land,public_reserve=realm.reserved if realm is not None else None)
    engine=store(folder)
    # Keep the recorded historic core and detailed fortifications. The old
    # detached-trim marks refer to the retired uniform buildings.
    for name in ('55_detached_trims','58_functional_buildings','59_detached_facade_trims',
                 '60_gardens_water_and_thresholds','61_public_realm_trims'):
        engine.replace_layer(name,iter(()),Palette())
    background=copy(land)
    background.building=np.zeros_like(land.building)
    background.garden=model.gardens
    palette=Palette()
    stage(folder,'52_radial_quarters',urban.quarter_sections(background,palette),palette)
    # Recompose only the civic layers to retire the roof-mounted generic
    # cupolas and seed the new courts, preserving streets and gate geometry.
    urban.build(folder,masonry_only=True,custom_gardens=model.gardens,include_cupolas=False)
    palette=Palette()
    stage(folder,'58_functional_buildings',masonry_sections(land,model,palette),palette)
    if realm is not None:
        from lab.mega_ivory_city import patch_layer
        from lab.mega_ivory_public_realm import ground_report, landscape_patch

        patch_layer(folder,'60_gardens_water_and_thresholds',landscape_patch(land,realm))
        ground = ground_report(realm,model.buildings,model.gardens)
        ground.update({
            'pools': [[int(land.origin[0] + x), int(land.height[x,z]), int(land.origin[1] + z)]
                      for x,z in realm.pools],
            'pergolas': len(realm.shelters),
        })
        _json(folder/'functional-coverage.json',ground)
        print(ground,flush=True)
    eligible=(land.grid.radius>=226)&(land.grid.radius<=508)&~land.locked
    breakdown={use.name.lower():int((model.buildings&(model.family==use)).sum()) for use in Use}
    report={'building_programs':dict(model.counts),'roof_by_program':breakdown,
            'roof_columns':int(model.buildings.sum()),'eligible_urban_columns':int(eligible.sum()),
            'roof_share':float(model.buildings.sum()/eligible.sum())}
    _json(folder/'building-programs.json',report)
    update_layout_report(folder, report, int(model.gardens.sum()))
    print(report,flush=True)


def update_layout_report(folder, report, courtyard_columns):
    path=folder/'urban-layout.json'
    layout=json.loads(path.read_text(encoding='utf8'))
    layout.update(roof_columns=report['roof_columns'],
                  eligible_urban_columns=report['eligible_urban_columns'],
                  courtyard_columns=courtyard_columns,
                  new_parcels=sum(report['building_programs'].values()))
    _json(path,layout)


PROGRAM_VIEWS = {
    Use.HOUSES:('houses',(-485,225,447,-391,149,346,43),(-510,80,230,-271,294,474)),
    Use.MARKET:('market',(-295,217,570,-197,150,439,43),(-351,81,312,-95,272,574)),
    Use.ACADEMY:('academy',(-371,346,-294,-312,182,-248,43),(-452,80,-359,-218,305,-157)),
    Use.LOGGIA:('civic-loggias',(548,240,409,434,150,294,43),(328,80,177,555,310,421)),
    Use.CHAPEL:('parish',(441,284,-369,311,204,-260,44),(200,128,-403,467,335,-151)),
    Use.ROTUNDA:('rotunda',(414,359,365,294,263,224,45),(176,129,117,449,384,387)),
}


def designed_public_realm(land):
    from lab.mega_ivory_public_realm import reserve_public_realm
    from lab.mega_ivory_urban import PLAN

    return reserve_public_realm(land,PLAN.radials,PLAN.radial_widths)


PUBLIC_VIEWS = {
    'water-gardens': ((569,192,248,543,85,224,51),(435,63,110,644,240,363)),
    'district-transition': ((-650,344,209,-470,130,33,56),(-675,75,-145,-325,335,224)),
    'garden-pergolas': ((298,239,-526,174,134,-449,50),(60,75,-569,339,340,-309)),
}


def native_checks(*, public_realm=False):
    from lab.mega_ivory_urban import C, RingTerrain

    land=RingTerrain()
    realm = designed_public_realm(land) if public_realm else None
    model=design(land,public_reserve=realm.reserved if realm is not None else None)
    if realm is not None:
        for x,z in realm.pools:
            y = int(land.height[x,z])
            yield x+land.origin[0],y,z+land.origin[1]+4
            yield x+land.origin[0],y+4,z+land.origin[1]
    for use,(_,shot,_) in PROGRAM_VIEWS.items():
        x,z=shot[3]+C,shot[5]+C
        cells=np.argwhere(model.buildings&(model.family==use))
        world=cells+land.origin
        order=np.argsort(np.square(world[:,0]-x)+np.square(world[:,1]-z))
        for index in order[:18:3]:
            a,b=cells[index]
            i,k=world[index]
            y=land.height[a,b]
            yield int(i),int(y+model.top[a,b]),int(k)
            yield int(i),int(y+5),int(k)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('build','audit','trim','gate','draft','software','chunky','finish'))
    parser.add_argument('--id',required=True)
    parser.add_argument('--view',nargs='+')
    parser.add_argument('--public-realm', action='store_true', help='Build the garden and water court plan')
    args=parser.parse_args()
    folder=AUDIT/Path(args.id).name
    if not (folder/'site.json').is_file():
        parser.error('Provide an existing isolated worksite')
    from lab import mega_ivory_urban as urban
    from lab.mega_ivory_city import box, check, finish

    if args.action=='build':
        build(folder,public_realm=args.public_realm)
    elif args.action in ('audit','gate'):
        check(folder,args.action=='gate')
    elif args.action=='trim':
        trim_layer='61_public_realm_trims' if args.public_realm else '59_detached_facade_trims'
        urban.trim(folder,layer_name=trim_layer)
    elif args.action=='finish':
        finish(folder,extra_points=(*urban.native_checks(folder),*native_checks(public_realm=args.public_realm)))
    else:
        views={name:('perspective',shot,box(*bounds)) for name,shot,bounds in PROGRAM_VIEWS.values()}
        views['plan-oblique']=('perspective',(54,1670,1140,0,215,75,59),None)
        if args.public_realm:
            views.update({name:('perspective',shot,box(*bounds)) for name,(shot,bounds) in PUBLIC_VIEWS.items()})
        light={}
        for name,(_,shot,_) in views.items():
            if name=='plan-oblique':
                continue
            azimuth=math.degrees(math.atan2(shot[0]-shot[3],shot[5]-shot[2]))
            light[name]={'elevation':44,'azimuth':(azimuth-21)%360}
        urban.review(folder,args.action,args.view or (),extra_views=views,extra_light=light)


if __name__=='__main__':
    main()
