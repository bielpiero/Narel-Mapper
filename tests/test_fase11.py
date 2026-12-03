from copy import deepcopy
from services.commit_guard import apply_guard, validate_map
from services.extended_validation import validate_edit_scope


def room(name, x=0, y=0, w=5, h=5, objects=None, nested=None):
    return dict(name=name,position_x=x,position_y=y,width=w,height=h,orientation=0,objects=objects or [],nested_rooms=nested or [],spatial_relation=None)


def obj(name,x,y,w=1,h=1):
    return dict(object_id=name,object_class='table',navigable=False,position_x=x,position_y=y,width=w,height=h,shape='rectangle',orientation=0)


def mp(*rooms, links=None):
    return dict(global_space=dict(name='lab',width=20,height=20),rooms=list(rooms),connections=links or [],pending_rooms=[],pending_connections=[],blocked_connections=[])


def codes(m):
    return {i.code for i in validate_map(m)}


def test_nested_object_clash():
    m=mp(room('A', objects=[obj('table',1,1,2,2)],nested=[room('B',2,2,2,2)]))
    assert 'O4' in codes(m)


def test_nested_object_touch_is_valid():
    m=mp(room('A',objects=[obj('table',0,0)],nested=[room('B',1,0,2,2)]))
    assert 'O4' not in codes(m)


def test_door_obstruction_origin():
    link=dict(origin_room='A',destination_room='B',width=1,wall_position='east',wall_offset=2.5)
    m=mp(room('A',0,0,5,5,[obj('table',4.95,2)]),room('B',5,0,5,5),links=[link])
    assert 'O5' in codes(m)


def test_door_obstruction_destination():
    link=dict(origin_room='A',destination_room='B',width=1,wall_position='east',wall_offset=2.5)
    m=mp(room('A',0,0,5,5),room('B',5,0,5,5,[obj('table',0,2)]),links=[link])
    assert 'O5' in codes(m)


def test_door_without_obstacle_valid():
    link=dict(origin_room='A',destination_room='B',width=1,wall_position='east',wall_offset=2.5)
    m=mp(room('A',0,0,5,5,[obj('table',1,1)]),room('B',5,0,5,5),links=[link])
    assert not ({'O4','O5'} & codes(m))


def test_authorization_applied_atomic():
    before=mp(room('A'),room('B',6,0))
    after=deepcopy(before)
    after['rooms'][0]['width']=4
    after['rooms'][1]['width']=4
    r=apply_guard(before,after,authorization={'rooms':['A']})
    assert r['decision']=='reject' and r['committed_map']==before
    assert any(e['code']=='E1' for e in r['validation_errors'])


def test_authorized_two_room_edit():
    before=mp(room('A'),room('B',6,0))
    after=deepcopy(before)
    after['rooms'][0]['width']=4
    after['rooms'][1]['width']=4
    r=apply_guard(before,after,authorization={'rooms':['A','B']})
    assert r['decision']=='accept'


def test_missing_authorization_rejected_if_explicitly_required():
    before=mp(room('A'))
    after=deepcopy(before)
    assert apply_guard(before,after,authorization={})['decision']=='accept'
    assert validate_edit_scope(before,after,None)[0].code == 'E0'


def test_unauthorized_object_edit_rejected():
    before=mp(room('A',objects=[obj('table',0,0)]))
    after=deepcopy(before)
    after['rooms'][0]['objects'][0]['position_x']=2
    r=apply_guard(before,after,authorization={'rooms':['A']})
    assert r['decision']=='reject'


def test_object_edit_authorized():
    before=mp(room('A',objects=[obj('table',0,0)]))
    after=deepcopy(before)
    after['rooms'][0]['objects'][0]['position_x']=2
    r=apply_guard(before,after,authorization={'objects':['table']})
    assert r['decision']=='accept'
