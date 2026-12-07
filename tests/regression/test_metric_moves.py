"""Phase 2.6 regression: exact-metric Spanish directions must be grounded."""
from copy import deepcopy
from services.instruction_integrity import concrete_move
from services.commit_guard import apply_guard


def map_fixture():
    return {'global_space':{'name':'floor','width':18,'height':16},
            'rooms':[{'name':'laboratorio','position_x':14.,'position_y':11.,'width':3.,'height':3.,
                      'orientation':0.,'objects':[],'nested_rooms':[],'spatial_relation':None}],
            'connections':[],'blocked_connections':[],'pending_rooms':[],'pending_connections':[]}


def test_al_norte_parsed_without_llm():
    before=map_fixture()
    intent=concrete_move('Mueve el laboratorio 20 metros al norte, más allá del borde global.',before)
    assert intent == {'room_name':'laboratorio','delta_x':0.,'delta_y':20.,'rotation_degrees':0.}


def test_hacia_al_and_english_direction_forms():
    before=map_fixture()
    for sentence,dx,dy in (
        ('Mueve el laboratorio 2 metros hacia el oeste',-2,0),
        ('Desplaza el laboratorio 1 metro al sur',0,-1),
        ('Move laboratorio 3 meters to the east',3,0),
    ):
        candidate=concrete_move(sentence,before)
        assert candidate is not None, sentence
        assert (candidate['delta_x'],candidate['delta_y'])==(dx,dy),sentence


def test_compound_or_unknown_room_fails_closed():
    before=map_fixture()
    assert concrete_move('Mueve el laboratorio y la cocina 2 metros al norte',before) is None
    assert concrete_move('Mueve la cocina 20 metros al norte',before) is None


def test_out_of_bounds_move_rejected_atomically():
    before=map_fixture()
    moved=deepcopy(before)
    moved['rooms'][0]['position_y']+=20
    r=apply_guard(before,moved)
    assert r['decision']=='reject'
    assert r['committed_map']==before
    assert any(e['code']=='C2' for e in r['validation_errors'])
