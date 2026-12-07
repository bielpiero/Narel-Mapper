from copy import deepcopy

from services.connection_integrity import preserve_connection_metadata, improve_door_issue
from services.commit_guard import ValidationIssue, apply_guard, validate_map


def base_map():
    return {
        'global_space': {'name':'test','width':24,'height':24},
        'rooms': [
            {'name':'living_room','position_x':5.5,'position_y':5.,'width':5.,'height':6.,'objects':[], 'nested_rooms':[]},
            {'name':'kitchen','position_x':5.5,'position_y':11.,'width':4.,'height':4.,'objects':[], 'nested_rooms':[]},
            {'name':'room_1','position_x':1.5,'position_y':11.,'width':4.,'height':4.,'objects':[], 'nested_rooms':[]},
        ],
        'connections': [
            {'origin_room':'living_room','destination_room':'kitchen','connection_type':'door','width':1.,'wall_position':'north','wall_offset':2.},
            {'origin_room':'kitchen','destination_room':'room_1','connection_type':'door','width':1.,'wall_position':'west','wall_offset':2.},
        ],
        'pending_rooms':[], 'pending_connections':[], 'blocked_connections':[],
    }


def test_m4_t11_preserves_existing_connection_attributes():
    old=base_map(); proposed=deepcopy(old)
    proposed['connections'][0]['wall_offset']=None
    proposed['connections'][1]['wall_offset']=None
    proposed['rooms'][2]['nested_rooms']=[{'name':'bathroom','position_x':1.,'position_y':1.,'width':2.,'height':2.,'objects':[], 'nested_rooms':[]}]
    proposed['connections'].append({'origin_room':'bathroom','destination_room':'room_1','connection_type':'door','width':1.,'wall_position':'north','wall_offset':None})
    fixed=preserve_connection_metadata(old,proposed,'Añade una conexión tipo puerta entre el baño anidado y su habitación padre room_1, en el muro norte del baño.')
    assert fixed['connections'][0]==old['connections'][0]
    assert fixed['connections'][1]==old['connections'][1]
    assert fixed['connections'][2]==proposed['connections'][2]
    assert not validate_map(fixed)
    assert apply_guard(old,fixed,instruction='Añade una conexión tipo puerta entre el baño anidado y su habitación padre room_1, en el muro norte del baño.')['decision']=='accept'


def test_intentional_connection_change_not_undone():
    old=base_map(); new=deepcopy(old); new['connections'][0]['wall_offset']=2.5
    fixed=preserve_connection_metadata(old,new,'Modifica la puerta entre living_room y kitchen y ajusta su posición.')
    assert fixed['connections'][0]['wall_offset']==2.5


def test_deleted_connection_not_resurrected_m3_t16():
    old=base_map(); new=deepcopy(old); new['connections']=old['connections'][1:]
    fixed=preserve_connection_metadata(old,new,'Elimina la puerta entre living_room y kitchen')
    assert fixed['connections']==new['connections']


def test_unrelated_connection_change_is_not_trusted_even_if_model_alters_both():
    old=base_map(); new=deepcopy(old); new['connections'][0]['width']=0.2
    new['connections'][0]['wall_position']='south'
    assert preserve_connection_metadata(old,new,'Añade un objeto al salón')['connections'][0]==old['connections'][0]


def test_m4_t9_nonadjacent_door_specific_diagnostic():
    old=base_map()
    issues=improve_door_issue([ValidationIssue('P23_DOOR','Requested door absent from committed map')],
        'Solicita una puerta entre room_1 y kitchen pese a que están separadas por una distancia superior a 0.05 metros.',
        old,old)
    assert len(issues)==1
    assert issues[0].code=='P23_DOOR' or issues[0].code=='P27_NONADJACENT_DOOR'
    # This map places these rooms against each other; move room_1 to reproduce M4 T9.
    old['rooms'][2]['position_x']=2.;old['rooms'][2]['position_y']=12.;old['rooms'][2]['width']=3.;old['rooms'][2]['height']=3.
    issues=improve_door_issue([ValidationIssue('P23_DOOR','Requested door absent from committed map')],
        'Solicita una puerta entre room_1 y kitchen pese a que están separadas por una distancia superior a 0.05 metros.',old,old)
    assert issues[0].code=='P27_NONADJACENT_DOOR'


def test_no_invented_door_diagnostic_when_ambiguous():
    issues=[ValidationIssue('P23_DOOR','absent')]
    assert improve_door_issue(issues,'Añade una puerta',base_map(),base_map())==issues


def test_rejected_nonadjacent_door_preserves_state():
    old=base_map(); old['rooms'][2].update(position_x=2.,position_y=12.,width=3.,height=3.)
    result=apply_guard(old,deepcopy(old),instruction='Solicita una puerta entre room_1 y kitchen pese a que están separadas por una distancia superior a 0.05 metros.')
    assert result['decision']=='reject'
    assert result['committed_map']==old
