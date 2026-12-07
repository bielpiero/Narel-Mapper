"""Phase 2.3 regression checks; never call the language model."""
from copy import deepcopy
from services.instruction_integrity import concrete_move, inspect_intent, propose_object_repair


def _base():
    return {'global_space':{'name':'floor','width':15,'height':15},'rooms':[
        {'name':'salón','position_x':3,'position_y':3,'width':5,'height':5,'objects':[]},
        {'name':'cocina','position_x':8,'position_y':3,'width':4,'height':4,'objects':[]}],
        'connections':[]}


def test_existing_room_move_intent_extracted():
    intent=concrete_move('Mueve cocina 3 metros hacia el oeste, superponiéndola deliberadamente al salón.',_base())
    assert intent['room_name']=='cocina' and intent['delta_x']==-3


def test_absent_room_move_not_invented():
    assert concrete_move('Mueve dormitorio 3 metros hacia el oeste.',_base()) is None


def test_false_accept_move_detected():
    issues=inspect_intent('Mueve cocina 3 metros hacia el oeste.',_base(),_base())
    assert any(code=='P23_MOVE' for code,_ in issues)


def test_valid_move_has_no_postcondition_issue():
    after=deepcopy(_base())
    after['rooms'][1]['position_x']=10
    assert inspect_intent('Mueve cocina 2 metros hacia el este.',_base(),after)==[]


def test_noop_creation_requires_clarification():
    issues=inspect_intent('Añade un sofá, una mesa y una silla en living_room.',_base(),_base(),
                          response='Necesito las dimensiones de los muebles')
    assert any(code=='P23_CLARIFY' for code,_ in issues)


def test_noop_door_fails():
    before=_base()
    issues=inspect_intent('Crea una puerta entre salón y cocina.',before,before)
    assert any(code=='P23_DOOR' for code,_ in issues)


def test_repair_new_object_respects_validator():
    before=_base()
    after=deepcopy(before)
    after['rooms'][0]['objects'].append({'object_id':'mesa_1','width':1,'height':1,'position_x':5,'position_y':5})
    def validator(m):
        o=m['rooms'][0]['objects'][0]
        return [] if 0<=o['position_x']<=4 and 0<=o['position_y']<=4 else ['invalid']
    repaired=propose_object_repair(before,after,'Añade una mesa de 1 por 1 al salón',validator)
    assert validator(repaired)==[]
    assert after['rooms'][0]['objects'][0]['position_x']==5


def test_repair_does_not_override_explicit_location():
    before=_base()
    after=deepcopy(before)
    after['rooms'][0]['objects'].append({'object_id':'mesa_1','width':1,'height':1,'position_x':5,'position_y':5})
    result=propose_object_repair(before,after,'Añade mesa en (5,5)',lambda m:['invalid'])
    assert result==after
