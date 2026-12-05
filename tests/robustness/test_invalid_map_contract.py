"""Pure deterministic guard robustness tests with malformed geometry."""
from copy import deepcopy
from services.commit_guard import apply_guard,validate_map

def room(name,x,y,width=3,height=3):
    return {'name':name,'position_x':x,'position_y':y,'width':width,'height':height,
            'orientation':0.,'objects':[],'nested_rooms':[],'spatial_relation':None}

def world(*rooms):
    return {'global_space':{'name':'robustness','width':20,'height':20},'rooms':list(rooms),
            'connections':[],'pending_rooms':[],'pending_connections':[],'blocked_connections':[]}

def test_negative_dimensions_are_rejected():
    assert any(e.code=='C2' for e in validate_map(world(room('x',1,1,-1,2))))

def test_out_of_bounds_room_is_rejected():
    assert any(e.code=='C2' for e in validate_map(world(room('x',19,19,3,3))))

def test_duplicate_room_name_is_rejected():
    assert any(e.code=='C5' for e in validate_map(world(room('x',0,0),room('x',4,0))))

def test_valid_previous_map_survives_bad_candidate():
    previous=world(room('accepted',1,1));original=deepcopy(previous)
    candidate=world(room('accepted',1,1),room('bad',19,19))
    result=apply_guard(previous,candidate)
    assert result['decision']=='reject'
    assert result['committed_map']==previous==original

def test_nonadjacent_door_does_not_enter_accepted_map():
    previous=world(room('a',0,0),room('b',10,0))
    candidate=deepcopy(previous)
    candidate['connections']=[{'origin_room':'a','destination_room':'b',
        'connection_type':'door','width':1.,'wall_position':'east','wall_offset':1.5}]
    result=apply_guard(previous,candidate)
    assert result['decision']=='reject'
    assert result['committed_map']['connections']==[]
