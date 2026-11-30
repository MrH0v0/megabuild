import pytest

from lab.mega_ivory_access import cardinal_path, grade_stations, grade_walk


def test_grade_walk_joins_rings_without_a_discontinuity():
    desired = [18, 18, 18, 18, 9, 9, 7, 7, 7, 7, 7, 7]
    grades = grade_walk(desired, [(0, 18), (5, 13), (11, 7)])
    assert (grades[0], grades[5], grades[11]) == (18, 13, 7)
    assert all(0 <= a-b <= 1 for a, b in zip(grades, grades[1:]))


def test_grade_walk_rejects_an_impossible_run():
    with pytest.raises(ValueError, match='longer stair run'):
        grade_walk([10, 8, 4], [(0, 10), (2, 4)])


def test_stair_station_preserves_wide_rows_even_as_centerline_moves_sideways():
    path = cardinal_path([(0, 0), (2, 0), (2, 1), (4, 1)])
    first, grades = grade_stations(path, [10, 10, 10, 7, 7, 7],
                                   [(0, 10), (5, 7)], (1, 0))
    rows = [grades[x-first] for x, _ in path]
    assert rows[2] == rows[3]
    assert all(0 <= a-b <= 1 for a, b in zip(rows, rows[1:]))
