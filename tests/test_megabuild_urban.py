import math

import numpy as np
import pytest

from megabuild.urban import PolarPlan, RoundPlaza


def test_elliptical_streets_split_parcels_at_radials_and_round_nodes():
    plan = PolarPlan((0, 0), (20, 42, 67), (0, math.pi/2, math.pi, 3*math.pi/2),
                     (RoundPlaza(33, 30, 5),), scale=(1.2, 1), ring_width=4,
                     radial_width=6, parcel_frontage=30)
    r = plan.raster(np.array([40, 50, 0, 33, 39, 50]), np.array([0, 16, 40, 30, 30, -16]))
    assert r.radial[0] and r.radial[2]
    assert r.plaza[3] and not r.plaza[4]
    assert r.parcel[0] == r.parcel[3] == -1
    assert 0 <= r.parcel[1] != r.parcel[5]
    assert plan.raster(50.4, 0).ring


def test_curved_perimeters_keep_an_open_garden_and_do_not_fill_streets():
    plan = PolarPlan((0, 0), (32, 72, 115), (0, math.pi/2, math.pi, 3*math.pi/2),
                     ring_width=8, radial_width=9, parcel_frontage=44)
    x,z = np.ogrid[-120:121,-120:121]
    raster = plan.raster(x,z)
    roofs, gardens = raster.courtyard(9)
    assert not np.any(roofs & gardens)
    assert not np.any((roofs | gardens) & raster.pavement)
    np.testing.assert_array_equal(roofs | gardens, raster.parcel >= 0)
    assert 0.55 < roofs.sum() / (roofs | gardens).sum() < 0.9
    assert np.unique(raster.parcel[gardens]).size >= 12
    wings = raster.perimeter_wings(9, stories=(2, 3), floor_height=7)
    np.testing.assert_array_equal(wings.building, roofs)
    np.testing.assert_array_equal(wings.garden, gardens)
    assert np.all(wings.height[roofs] >= 14)
    assert np.all(wings.height[~roofs] == 0)
    assert np.all(wings.height[wings.facade] > 0)


def test_invalid_street_geometry_is_rejected():
    with pytest.raises(ValueError, match='distinct'):
        PolarPlan((0,0),(10,30),(0,math.tau))
    with pytest.raises(ValueError, match='leave room'):
        PolarPlan((0,0),(20,22),(0,math.pi))
    with pytest.raises(ValueError, match='positive radius'):
        RoundPlaza(0,0,0)


def test_tapered_contour_and_primary_radials_are_variable():
    plan=PolarPlan((0,0),(85,125),(0,math.pi/2,math.pi,3*math.pi/2),
                   taper=.35,radial_widths=(22,8,22,8),sector_frontages=(26,45,32,60))
    south=plan.point(125,math.pi/4)
    north=plan.point(125,-math.pi/4)
    assert south[0]>north[0]*1.5
    assert plan.raster(*south).radius==pytest.approx(125)
    assert plan.raster(*north).radius==pytest.approx(125)
    assert plan.raster(103,9).radial
    assert not plan.raster(9,103).radial
    rounder=PolarPlan((0,0),(85,125),plan.radials,taper=.35,shoulder=.18)
    x,z=rounder.point(125,-math.pi/4)
    assert x>north[0]
    assert z==north[1] and rounder.raster(x,z).radius==pytest.approx(125)


def test_swept_radials_bend_while_the_long_axis_stays_fixed():
    plan=PolarPlan((0,0),(20,60,100),(0,math.pi/2,math.pi,3*math.pi/2),sweep=.22)
    x,z=plan.point(95,0)
    assert x<95 and z>15
    raster=plan.raster(x,z)
    assert raster.radius==pytest.approx(95)
    assert raster.radial
    assert plan.point(95,math.pi/2)==pytest.approx((0,95))
    assert plan.point(95,3*math.pi/2)==pytest.approx((0,-95))
