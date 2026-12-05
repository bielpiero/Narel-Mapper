from copy import deepcopy
from services.extended_validation import validate_objects, validate_edit_scope

def obj(oid,x,y,w,h,shape='rectangle'):
    return dict(object_id=oid,object_class='table',navigable=False,position_x=x,position_y=y,width=w,height=h,shape=shape,orientation=0)
def room(name='room',objects=None):
    return dict(name=name,position_x=0,position_y=0,width=5,height=4,orientation=0,objects=objects or [],nested_rooms=[],spatial_relation=None)
def mp(*rooms):
    return dict(global_space={'name':'lab','width':10,'height':10},rooms=list(rooms),connections=[],blocked_connections=[],pending_rooms=[],pending_connections=[])
def codes(errors):return [e.code for e in errors]

def test_valid_two_objects():
    assert validate_objects(mp(room(objects=[obj('a',0,0,1,1),obj('b',2,2,1,1)])))==[]
def test_outside_rectangle():
    assert 'O2' in codes(validate_objects(mp(room(objects=[obj('a',4.5,0,1,1)]))))
def test_outside_circle():
    assert 'O2' in codes(validate_objects(mp(room(objects=[obj('a',4.5,1,1,1,'circle')]))))
def test_rectangle_overlap():
    assert 'O3' in codes(validate_objects(mp(room(objects=[obj('a',0,0,2,2),obj('b',1,1,2,2)]))))
def test_touch_is_not_overlap():
    assert 'O3' not in codes(validate_objects(mp(room(objects=[obj('a',0,0,1,1),obj('b',1,0,1,1)]))))
def test_circle_circle_collision():
    assert 'O3' in codes(validate_objects(mp(room(objects=[obj('a',0,0,1,1,'circle'),obj('b',0.5,0,1,1,'circle')]))))
def test_rectangle_circle_collision():
    assert 'O3' in codes(validate_objects(mp(room(objects=[obj('a',0,0,1,1),obj('b',0.5,0.5,1,1,'circle')]))))
def test_bad_circle_dimensions():
    assert 'O1' in codes(validate_objects(mp(room(objects=[obj('a',0,0,1,2,'circle')]))))
def test_unauthorized_room_edit():
    before=mp(room());after=deepcopy(before);after['rooms'][0]['width']=4
    assert 'E1' in codes(validate_edit_scope(before,after,{'rooms':[]}))
    assert validate_edit_scope(before,after,{'rooms':['room']})==[]
def test_unauthorized_object_edit():
    before=mp(room(objects=[obj('a',0,0,1,1)]));after=deepcopy(before);after['rooms'][0]['objects'][0]['position_x']=1
    assert 'E1' in codes(validate_edit_scope(before,after,{'rooms':['room']}))
    assert validate_edit_scope(before,after,{'objects':['a']})==[]
def test_multiple_authorized_changes_and_unauthorized_third():
    before=mp(room('a'),room('b'),room('c'));after=deepcopy(before)
    for r in after['rooms']:r['width']=4
    issues=validate_edit_scope(before,after,{'rooms':['a','b']})
    assert len(issues)==1 and 'c' in issues[0].detail
def test_missing_authorization_fails_closed():
    assert 'E0' in codes(validate_edit_scope(mp(room()),mp(room()),None))
