"""Elliptical streets and perimeter/courtyard footprints for offline voxel cities."""
from __future__ import annotations

from dataclasses import dataclass, field
import math

import numpy as np


def contour_scale(relative_z, taper=0.0, shoulder=0.0):
    relative = np.clip(relative_z, -1.25, 1.25)
    curve = np.minimum(abs(relative), 1) ** 2
    return (1 + taper * relative) * (1 + 4 * shoulder * curve * (1 - curve))


@dataclass(frozen=True, slots=True)
class RoundPlaza:
    x: float
    z: float
    radius: float

    def __post_init__(self):
        if not all(map(math.isfinite, (self.x, self.z, self.radius))) or self.radius <= 0:
            raise ValueError('A plaza requires a finite center and a positive radius')


@dataclass(frozen=True, slots=True)
class WingProfile:
    """Voxel footprint, height, facade and running distance along its face."""

    building: np.ndarray
    garden: np.ndarray
    height: np.ndarray
    facade: np.ndarray
    along_face: np.ndarray


@dataclass(frozen=True, slots=True)
class PlanRaster:
    radius: np.ndarray
    bearing: np.ndarray
    band: np.ndarray
    parcel: np.ndarray
    depth: np.ndarray
    frontage: np.ndarray
    ring: np.ndarray
    radial: np.ndarray
    lane: np.ndarray
    plaza: np.ndarray
    zoning: np.ndarray | None = None

    def zone_areas(self):
        if self.zoning is None:
            return {}
        labels, counts = np.unique(self.zoning[self.parcel >= 0], return_counts=True)
        return dict(zip(labels.tolist(),counts.tolist()))

    @property
    def pavement(self):
        return self.ring | self.radial | self.lane | self.plaza

    def courtyard(self, wing_depth):
        """Return disjoint building and garden masks inside the parcels."""
        if wing_depth <= 0 or not math.isfinite(wing_depth):
            raise ValueError('Wing depth must be finite and positive')
        plot = (self.parcel >= 0) & ~self.pavement
        court = plot & (self.depth >= wing_depth) & (self.frontage >= wing_depth)
        public = np.isin(self.zoning, ('park', 'water_court', 'buffer')) if self.zoning is not None else False
        court = court | (plot & public)
        return plot & ~court, court

    def perimeter_wings(self, wing_depth, *, stories=(2, 3, 4), floor_height=8, ridge_height=4):
        """Massing for tangent-aligned wings with stepped roofs around the courtyard.

        Height is above local grade. Running distance can phase windows, arcades,
        or roof tiles along an entire street-facing or courtyard-facing wall.
        """
        if (not stories or any(type(n) is not int or n < 1 for n in (*stories, floor_height))
                or type(ridge_height) is not int or ridge_height < 0):
            raise ValueError('Stories and floor height must be positive, and roof rise nonnegative')
        building, garden = self.courtyard(wing_depth)
        near = np.minimum(self.depth,self.frontage)
        pick = np.maximum(self.parcel,0)
        levels = np.asarray(stories)[(pick*17)%len(stories)]
        ridge = np.maximum(0,ridge_height-abs(near-wing_depth/2))
        height = levels*floor_height + np.int32(np.where(pick%4,ridge,0))
        facade = building & ((near < 2) | (near > wing_depth-2))
        along_face = np.where(self.depth<self.frontage,self.bearing*self.radius,self.radius)
        return WingProfile(building,garden,np.where(building,height,0),facade,along_face)


@dataclass(frozen=True, slots=True)
class PolarPlan:
    """Streets and parcel distances in an ellipse-scaled horizontal plane.

    Bearings are radians clockwise from positive X toward positive Z. An ellipse
    with scale (1, 1) is round. Streets have full widths in normalized grid units.
    Round node plazas always use unscaled world coordinates.
    """

    center: tuple
    rings: tuple
    radials: tuple
    plazas: tuple = ()
    scale: tuple = (1.0, 1.0)
    ring_width: float = 8.0
    radial_width: float = 12.0
    lane_width: float = 3.0
    parcel_frontage: float = 42.0
    taper: float = 0.0
    shoulder: float = 0.0
    sweep: float = 0.0
    radial_widths: tuple = ()
    sector_frontages: tuple = ()
    zoning: dict = field(default_factory=dict)

    def __post_init__(self):
        rings = tuple(self.rings)
        if ((self.radial_widths and len(self.radial_widths)!=len(self.radials))
                or (self.sector_frontages and len(self.sector_frontages)!=len(self.radials))):
            raise ValueError('Each radial needs one width and one following sector frontage')
        entries=sorted(zip((angle%math.tau for angle in self.radials),
                           self.radial_widths or (self.radial_width,)*len(self.radials),
                           self.sector_frontages or (self.parcel_frontage,)*len(self.radials)))
        bearings=tuple(entry[0] for entry in entries)
        widths = (self.ring_width, self.radial_width, self.lane_width, self.parcel_frontage)
        if (len(self.center) != 2 or len(self.scale) != 2
                or not all(map(math.isfinite, (*rings, *bearings, *self.center, *self.scale, *widths)))
                or min(self.scale) <= 0 or min(widths) <= 0 or not -.65<=self.taper<=.65
                or not -.5<=self.shoulder<=.5 or not -.5<=self.sweep<=.5
                or any(not math.isfinite(n) or n<=0 for entry in entries for n in entry[1:])):
            raise ValueError('Plan parameters need finite coordinates and positive dimensions')
        if (len(rings) < 2 or rings[0] <= self.ring_width/2
                or any(b-a <= self.ring_width for a,b in zip(rings,rings[1:]))):
            raise ValueError('Rings must increase and leave room for plots')
        if len(bearings) < 2 or len(set(bearings)) != len(bearings):
            raise ValueError('Use at least two distinct radial bearings')
        if any(not isinstance(plaza, RoundPlaza) for plaza in self.plazas):
            raise ValueError('Plazas must be RoundPlaza instances')
        object.__setattr__(self,'rings',rings)
        object.__setattr__(self,'radials',bearings)
        object.__setattr__(self,'radial_widths',tuple(entry[1] for entry in entries))
        object.__setattr__(self,'sector_frontages',tuple(entry[2] for entry in entries))

    def _x_scale(self, pz):
        return self.scale[0]*contour_scale(pz/self.rings[-1], self.taper, self.shoulder)

    def point(self, radius, bearing):
        """Map a polar coordinate back to a world-space point on the contour."""
        theta=bearing+float(self._sweep(radius))*math.cos(bearing)**2
        pz = radius*math.sin(theta)
        return (self.center[0]+radius*math.cos(theta)*float(self._x_scale(pz)),
                self.center[1]+pz*self.scale[1])

    def _sweep(self,radius):
        return self.sweep*np.clip((radius-self.rings[0])/(self.rings[-1]-self.rings[0]),0,1)**1.16

    def raster(self, x, z):
        """Rasterize any broadcastable XZ grid. Negative parcel IDs mark open space."""
        pz=(np.asarray(z)-self.center[1])/self.scale[1]
        px, pz = np.broadcast_arrays((np.asarray(x)-self.center[0])/self._x_scale(pz),pz)
        radius = np.hypot(px,pz)
        apparent=np.arctan2(pz,px)
        angle=apparent
        if self.sweep:
            amount=self._sweep(radius)
            for _ in range(12):
                step=angle+amount*np.cos(angle)**2-apparent
                angle=angle-step/(1-amount*np.sin(2*angle))
        angle=angle % math.tau
        band = np.searchsorted(self.rings,radius,side='right')-1
        active = (band >= 0) & (band < len(self.rings)-1)
        safe = np.clip(band,0,len(self.rings)-2)
        levels = np.array(self.rings)
        near, far = levels[safe],levels[safe+1]
        ring_edge = np.minimum(abs(radius-near),abs(radius-far))
        ring = ring_edge <= self.ring_width/2
        in_town = (radius>=levels[0]-self.ring_width/2)&(radius<=levels[-1]+self.ring_width/2)
        radial = np.zeros(radius.shape,dtype=bool)
        for bearing,width in zip(self.radials,self.radial_widths):
            delta = angle-bearing
            radial |= in_town & (np.cos(delta)>0) & (abs(radius*np.sin(delta))<=width/2)
        road_guides = np.array((*self.radials,self.radials[0]+math.tau))
        unwrapped = np.where(angle<road_guides[0],angle+math.tau,angle)
        sector = np.minimum(np.searchsorted(road_guides,unwrapped,side='right')-1,len(self.radials)-1)
        low, span = road_guides[sector], np.diff(road_guides)[sector]
        counts = np.maximum(1,np.rint(((near+far)*.5)*span/np.asarray(self.sector_frontages)[sector])).astype(int)
        fraction = (unwrapped-low)/span*counts
        slot = np.minimum(fraction.astype(int),counts-1)
        step = span/counts
        away = (fraction-slot)*step*radius
        width=np.asarray(self.radial_widths)
        left = away - np.where(slot==0,width[sector]/2,self.lane_width/2)
        right = step*radius-away - np.where(slot==counts-1,width[(sector+1)%len(self.radials)]/2,self.lane_width/2)
        frontage = np.minimum(left,right)
        depth = ring_edge-self.ring_width/2
        lane = active & (frontage < 0) & ~radial
        plaza = np.zeros(radius.shape,dtype=bool)
        for node in self.plazas:
            plaza |= ((np.asarray(x)-node.x)**2+(np.asarray(z)-node.z)**2 <= node.radius**2)
        stride = math.ceil(self.rings[-1]*math.tau/min(self.sector_frontages))+1
        ids = (safe*len(self.radials)+sector)*stride+slot
        parcel = np.where(active & ~(ring|radial|lane|plaza),ids,-1)
        zones = None
        if self.zoning:
            zones = np.full(radius.shape, 'residential', dtype=object)
            for (ring_index, sector_index), use in self.zoning.items():
                if not 0 <= ring_index < len(self.rings) - 1 or not 0 <= sector_index < len(self.radials):
                    raise ValueError('Zone band or sector outside plan')
                zones[(band == ring_index) & (sector == sector_index)] = use
        return PlanRaster(radius,angle,band,parcel,depth,frontage,ring,radial,lane,plaza,zones)
