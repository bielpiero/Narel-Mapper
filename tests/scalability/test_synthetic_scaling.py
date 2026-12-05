"""Lightweight fixture checks; actual performance study runs separately."""
from tests.scalability.benchmark_validation import make_grid_map

def test_generated_maps_have_unique_room_names():
    for size in (1,3,5,8,15,30):
        world=make_grid_map(size)
        rooms=world['rooms']
        assert len(rooms)==size
        assert len(set(r['name'] for r in rooms))==size

def test_generated_bounds_contain_rooms():
    world=make_grid_map(30)
    w=world['global_space']['width'];h=world['global_space']['height']
    assert all(0<=r['position_x'] and r['position_x']+r['width']<=w and
               0<=r['position_y'] and r['position_y']+r['height']<=h for r in world['rooms'])
