from copy import deepcopy
from services.correction_recovery import corrected_candidate, is_missing_data_response


def room(name,x,y):
    return {'name':name,'position_x':x,'position_y':y,'width':3,'height':3,
            'spatial_relation':None,'objects':[],'nested_rooms':[]}


def test_existing_room_absolute_idempotent_and_no_collateral_change():
    before={'rooms':[room('laboratorio',14,11),room('cocina',8,3)],'connections':[]}
    original=deepcopy(before)
    candidate,msg,kind=corrected_candidate('Corrige el laboratorio a la posición original (14,11).',before,None)
    assert kind=='already_satisfied'
    assert candidate==before==original
    assert 'no es necesario' in msg


def test_absolute_correction_is_local_and_nonmutating():
    before={'rooms':[room('laboratorio',12,10),room('cocina',8,3)],'connections':[]}
    original=deepcopy(before)
    candidate,_,kind=corrected_candidate('Corrige el laboratorio a la posición original (14,11).',before,None)
    assert kind=='absolute'
    assert candidate['rooms'][0]['position_x']==14
    assert candidate['rooms'][0]['position_y']==11
    assert candidate['rooms'][1]==before['rooms'][1]
    assert before==original


def test_rejected_region_reconstructed_without_importing_rejected_map():
    accepted={'rooms':[room('kitchen',5.5,11)],'connections':[]}
    rejected={'rooms':[room('kitchen',0,0),room('room_1',4,12)],
              'connections':[{'origin_room':'room_1','destination_room':'kitchen'}]}
    candidate,_,kind=corrected_candidate('Para resolver el solapamiento, mueve room_1 dos metros hacia el oeste; no modifiques kitchen.',accepted,rejected)
    assert kind=='reconstructed'
    assert candidate['rooms'][0]==accepted['rooms'][0]
    assert candidate['rooms'][1]['position_x']==2
    assert candidate['connections']==[]
    assert accepted['rooms']==[room('kitchen',5.5,11)]


def test_no_reconstruction_from_old_or_ambiguous_intent():
    before={'rooms':[]}
    rejected={'rooms':[room('room_1',4,12)]}
    assert corrected_candidate('Mueve room_1 dos metros al oeste',before,None) is None
    assert corrected_candidate('Mueve room_1 dos metros al oeste y rota 90 grados',before,rejected) is None


def test_clarification_not_false_accept():
    before={'rooms':[room('kitchen',4,4)]}
    prompt='Solicita una puerta entre room_1 y kitchen pese a que están separadas.'
    answer='Necesito confirmar la posición de room_1; no existe en el mapa actual.'
    assert is_missing_data_response(prompt,answer,before,deepcopy(before))
    assert not is_missing_data_response('Muestra el mapa',answer,before,before)
    assert not is_missing_data_response(prompt,answer,before,{'rooms':[]})
