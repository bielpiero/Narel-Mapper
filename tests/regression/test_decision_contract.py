"""Protect atomicity and reject invalid, unrelated structural proposals."""
from copy import deepcopy
from services.commit_guard import apply_guard

def base():
    return {'global_space':{'name':'demo','width':16,'height':16},
            'rooms':[{'name':'kitchen','position_x':8,'position_y':3,'width':4,'height':4,
                      'orientation':0.,'objects':[],'nested_rooms':[],'spatial_relation':None},
                     {'name':'salon','position_x':3,'position_y':3,'width':5,'height':5,
                      'orientation':0.,'objects':[],'nested_rooms':[],'spatial_relation':None}],
            'connections':[],'pending_rooms':[],'pending_connections':[],'blocked_connections':[]}

def test_overlap_reject_is_atomic():
    before=base();candidate=deepcopy(before)
    candidate['rooms'][0]['position_x']=5
    verdict=apply_guard(before,candidate)
    assert verdict['decision']=='reject'
    assert verdict['committed_map']==before

def test_nonoverlapping_move_accepts():
    before=base();candidate=deepcopy(before)
    candidate['rooms'][0]['position_x']=9
    verdict=apply_guard(before,candidate)
    assert verdict['decision']=='accept'
    assert verdict['committed_map']['rooms'][1]==before['rooms'][1]
