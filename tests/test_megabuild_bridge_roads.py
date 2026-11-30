import pytest

from lab.mega_ivory_bridge_roads import blend_shoulders, grade_ribbon, stair_directions, walk_issues


def test_ribbon_grades_both_sides_of_a_turn_and_holds_the_landings():
    preferred = {(x,z):(9 if x<3 else 17) for x in range(10) for z in range(4)
                 if x>=2 or z<2}
    anchors = {(0,0):9, (0,1):9, (9,3):17}
    result = grade_ribbon(preferred, anchors)

    assert {p:result[p] for p in anchors} == anchors
    assert all(abs(y-result[n])<=1 for (x,z),y in result.items()
               for n in ((x+1,z),(x,z+1)) if n in result)


def test_ribbon_rejects_impossible_landing_heights():
    with pytest.raises(ValueError, match='one-block grade'):
        grade_ribbon({(0,0):20,(1,0):25}, {(0,0):20,(1,0):25})


def test_road_shoulders_remove_a_wall_and_support_the_exposed_edge():
    ground = {(-1,0):94, (1,0):20, (0,1):20, (0,-1):94}

    blend_shoulders(ground, {(0,0):76}, {(0,-1)}, lambda x,z:548 if z==1 else 555)

    assert ground[(-1,0)] == 79
    assert ground[(1,0)] == 73
    assert ground[(0,1)] == 20
    assert ground[(0,-1)] == 94


def test_stair_is_on_the_high_tread_and_faces_away_from_the_lower_one():
    path = [(0,81,0), (1,82,0), (2,82,0), (2,81,1)]
    assert stair_directions(path) == {(1,0):'east',(2,0):'north'}
    assert stair_directions(path[::-1]) == stair_directions(path)


def test_one_step_cannot_face_two_distinct_lower_approaches():
    with pytest.raises(ValueError, match='two lower approaches'):
        stair_directions([(0,81,0),(1,82,0),(1,81,1)])


def test_route_checks_under_the_tread_and_over_the_feet():
    class Source:
        def __init__(self):
            self.blocks = {81:'tuff',82:'polished_andesite'}

        def state(self, x, y, z):
            return self.blocks.get(y,'air')

    source = Source()
    assert walk_issues(source,(5,82,10)) == ()
    source.blocks[81] = 'water'
    source.blocks[85] = 'stone_bricks'
    assert walk_issues(source,(5,82,10)) == ('floor_or_support','headroom')
