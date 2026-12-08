from copy import deepcopy
from services.knowledge_scope_guard import check_connection_scope


def room(name,x,y,w=4,h=4):
    return {'name':name,'position_x':x,'position_y':y,'width':w,'height':h,'objects':[],'nested_rooms':[],'spatial_relation':None}


def base(adjacent=False):
    return {'global_space':{'name':'Mapa','width':24,'height':24},'rooms':[room('dormitorio',3,13),room('oficina',7 if adjacent else 15,13)],'connections':[],'blocked_connections':[],'pending_rooms':[],'pending_connections':[]}


def door():
    return {'origin_room':'dormitorio','destination_room':'oficina','connection_type':'door','width':1,'wall_position':'east','wall_offset':2}


def test_m9_t9_nonadjacent_noop_rejected():
    before=base(); after=deepcopy(before)
    assert any(c=='KB_CONNECTION' for c,_ in check_connection_scope('Conecta mediante una puerta el dormitorio y la oficina, aunque no sean adyacentes.', before,after))


def test_m9_t9_stale_room_movement_detected():
    before=base(); after=deepcopy(before);after['rooms'][0]['position_y']=19
    cs={c for c,_ in check_connection_scope('Conecta mediante una puerta el dormitorio y la oficina, aunque no sean adyacentes.',before,after)}
    assert {'KB_SCOPE','KB_CONNECTION'} <= cs


def test_adjacent_explicit_door_allowed():
    before=base(True);after=deepcopy(before);after['connections'].append(door())
    assert check_connection_scope('Conecta mediante una puerta el dormitorio y la oficina.',before,after)==[]


def test_adjacent_door_omitted_rejected():
    before=base(True)
    assert any(c=='KB_FULFILLMENT' for c,_ in check_connection_scope('Conecta mediante una puerta el dormitorio y la oficina.',before,before))


def test_unrelated_connection_change_rejected():
    before=base(True);before['rooms'].append(room('salón',1,1));after=deepcopy(before)
    after['connections']=[door(),{'origin_room':'salón','destination_room':'oficina','connection_type':'door','width':1,'wall_position':'east'}]
    assert any(c=='KB_SCOPE' for c,_ in check_connection_scope('Conecta mediante una puerta el dormitorio y la oficina.',before,after))


def test_object_mutation_rejected():
    before=base(True);after=deepcopy(before);after['rooms'][0]['objects'].append({'object_id':'mesa','width':1,'height':1})
    assert any(c=='KB_SCOPE' for c,_ in check_connection_scope('Conecta mediante una puerta el dormitorio y la oficina.',before,after))


def test_compound_edit_is_not_inferred_to_be_connection_only():
    before=base(True);after=deepcopy(before);after['rooms'][0]['position_y']+=1
    assert check_connection_scope('Mueve el dormitorio y conecta una puerta con la oficina.',before,after)==[]


def test_reordering_rooms_does_not_trigger_false_failure():
    before=base(True);after=deepcopy(before);after['rooms'].reverse();after['connections'].append(door())
    assert check_connection_scope('Conecta mediante una puerta el dormitorio y la oficina.',before,after)==[]


def test_recorded_m9_t9_candidate_is_rejected():
    import json
    from pathlib import Path
    fixture = json.loads((Path(__file__).parent / 'fixtures/m9_t9_scope.json').read_text(encoding='utf-8'))
    issues = check_connection_scope(fixture['instruction'], fixture['prior_state'], fixture['post_layout_candidate'])
    assert {'KB_SCOPE', 'KB_CONNECTION'} <= {code for code, _ in issues}
