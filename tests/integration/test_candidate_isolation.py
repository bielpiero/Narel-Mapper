from copy import deepcopy
from services.candidate_isolation import isolate_move_candidate


def _base():
    return {'global_space': {'name':'test', 'width':20,'height':20},
            'rooms': [{'name':'salon','position_x':3,'position_y':3,'width':5,'height':5,'objects':[],'nested_rooms':[]},
                      {'name':'kitchen','position_x':8,'position_y':3,'width':4,'height':4,'objects':[],'nested_rooms':[]}],
            'connections':[], 'pending_rooms':[], 'pending_connections':[], 'blocked_connections':[]}


def test_model_zeroed_all_coordinates_does_not_corrupt_move_input():
    before=_base();candidate=deepcopy(before)
    for room in candidate['rooms']:
        room['position_x']=0;room['position_y']=0
    cleaned, errors=isolate_move_candidate(before,candidate,[{'room_name':'kitchen','delta_x':-3,'delta_y':0}])
    assert errors==[]
    assert cleaned==before
    assert before['rooms'][1]['position_x']==8


def test_compound_edit_is_rejected_not_silently_discarded():
    before=_base();candidate=deepcopy(before)
    candidate['rooms'].append({'name':'other','position_x':0,'position_y':0,'width':1,'height':1})
    _,errors=isolate_move_candidate(before,candidate,[{'room_name':'kitchen','delta_x':-1}])
    assert any(e['code']=='P2_COMPOUND' for e in errors)


def test_nonexistent_target_is_rejected():
    _,errors=isolate_move_candidate(_base(),_base(),[{'room_name':'unknown','delta_x':1}])
    assert any(e['code']=='P2_MOVE' for e in errors)


def test_original_input_not_mutated():
    before=_base();candidate=deepcopy(before)
    clean,_=isolate_move_candidate(before,candidate,[{'room_name':'kitchen','delta_x':1}])
    clean['rooms'][0]['position_x']=999
    assert before['rooms'][0]['position_x']==3
