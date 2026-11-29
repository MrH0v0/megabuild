import numpy as np

from lab.mega_ivory_districts import Form, Use, assign_sites, lot_masses


def test_row_houses_have_a_lane_and_multiple_ridge_heights():
    u, v = np.meshgrid(np.linspace(-1, 1, 81), np.linspace(-1, 1, 73), indexing='ij')
    homes = lot_masses(Use.HOUSES, u, v, 25, 21, 8)
    assert np.unique(homes.wall[homes.wall > 0]).size >= 4
    assert np.all(homes.form[homes.wall > 0] == Form.GABLE)
    assert np.count_nonzero((homes.wall == 0) & (abs(v) < .2) & (abs(u) < .9)) > 50
    assert homes.roof.max() > 6
    assert np.any(homes.partition & (homes.wall > 0))


def test_public_buildings_have_distinct_footprints_and_sections():
    u, v = np.meshgrid(np.linspace(-1, 1, 101), np.linspace(-1, 1, 101), indexing='ij')
    programs = {use:lot_masses(use,u,v,30,22,6) for use in Use}
    for use, mass in programs.items():
        for other, later in programs.items():
            if use < other:
                assert np.count_nonzero((mass.wall > 0) != (later.wall > 0)) > 100
    assert programs[Use.ACADEMY].wall[50,50] == 0
    assert programs[Use.LOGGIA].wall[90,15] > programs[Use.LOGGIA].wall[90,80]
    assert programs[Use.MARKET].wall[50,50] > programs[Use.MARKET].wall[50,86]
    assert programs[Use.ROTUNDA].roof[50,46] > programs[Use.ROTUNDA].roof[65,46] > 0
    chapel=programs[Use.CHAPEL]
    assert np.any(chapel.form == Form.NAVE) and np.any(chapel.form == Form.SPIRE)
    assert (chapel.wall + chapel.roof)[chapel.form == Form.SPIRE].max() > 45


def test_placement_identifies_prime_sites_by_space_and_position():
    lots={10:(315,.62,0,1800),11:(315,.60,0,240),12:(377,5.58,3,1400)}
    result=assign_sites(lots)
    assert result[10] == Use.ROTUNDA
    assert result[12] == Use.CHAPEL
    assert result[11] != Use.ROTUNDA
