import numpy as np

from lab.mega_ivory_public_realm import Ground, Realm, _find_landing, ground_report


def test_coverage_counts_designated_outdoor_uses_once_and_keeps_roofs_separate():
    district = np.array([[True, True, True, True, True, False]])
    landscape = np.ones_like(district)
    surfaces = np.array([[Ground.GARDEN, Ground.WATER, Ground.PROMENADE, Ground.PLAZA, 0, 0]])
    roofs = np.array([[True, False, False, False, False, False]])
    courts = np.array([[False, True, False, False, True, True]])
    realm = Realm(district, landscape, np.zeros_like(district), surfaces, np.zeros_like(district), [], [])

    report = ground_report(realm, roofs, courts)

    assert report['columns_by_use'] == {'roof': 1, 'garden': 1, 'water': 1, 'promenade': 1, 'plaza': 1}
    assert report['functional_coverage'] == 5/6
    assert report['roof_share'] == 1/5
    assert report['open_program_share'] == 4/5


def test_pool_moves_off_the_riser_without_crossing_the_path():
    x, z = np.ogrid[:45, :41]
    height = np.broadcast_to(np.where(x < 20, 63, 72), (45, 41))
    park = np.broadcast_to(z != 19, height.shape)
    center, window, bowl = _find_landing(height, park, np.hypot(x-20, z-18),
                                       half_width=7, half_depth=5)

    assert center != (20, 18)
    assert len(np.unique(height[window][bowl])) == 1
    assert park[window][bowl].all()
