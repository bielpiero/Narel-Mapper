"""Pure offline regression tests for Phase 2.5. No Ollama required."""
from copy import deepcopy

from services.semantic_outcomes import assess_turn


def room(name,x,y,w,h):
    return {'name':name,'position_x':x,'position_y':y,'width':w,'height':h,'nested_rooms':[],'objects':[]}


def sample():
    return {'global_space':{'name':'Lab','width':24,'height':24},
            'rooms':[room('salón',3,3,5,5),room('cocina',8,3,4,4),room('oficina',14,4,4,4),room('laboratorio',14,11,5,5)],
            'connections':[{'origin_room':'salón','destination_room':'cocina','width':1,'wall_position':'east'}],
            'pending_rooms':[], 'blocked_connections':[]}


def assess(prompt, before, candidate=None, decision='accept', history=None, response='hecho'):
    state={'user_input':prompt,'pre_turn_map':before,'agent_response':response,'messages':history or []}
    result={'decision':decision,'committed_map':deepcopy(candidate if candidate is not None else before),
            'validation_errors':[]}
    return assess_turn(state,result)


def test_m3_t12_east_correction_does_not_claim_overlap():
    before=sample()
    bad=deepcopy(before); bad['rooms'][1]['position_x']=0
    result,status,msg=assess('Corrige la cocina: sitúala de nuevo inmediatamente al este del salón y mantén todas las demás regiones.',before,bad,decision='reject')
    assert result['decision']=='accept'
    assert result['committed_map']==before
    assert status=='already_satisfied'
    assert 'sin solapamiento' in msg


def test_m3_t15_nonadjacent_door_rejected_with_relevant_reason():
    before=sample()
    candidate=deepcopy(before);candidate['rooms'][0]['position_x']=0
    result,status,msg=assess('Crea una puerta entre la oficina y la cocina aunque no comparten pared.',before,candidate,decision='reject')
    assert result['decision']=='reject'
    assert result['committed_map']==before
    assert result['validation_errors'][0]['code']=='P25_NONADJACENT_DOOR'
    assert 'no comparten pared' in msg


def test_m3_t16_conditionally_remove_absent_connection_after_rejected_turn():
    before=sample()
    prompt='Elimina esa conexión inválida si existe y muestra el mapa final.'
    history=[{'role':'user','content':'Crea una puerta entre la oficina y la cocina aunque no comparten pared.'},
             {'role':'assistant','content':'No se puede crear esa conexión'},
             {'role':'user','content':prompt}]
    result,status,msg=assess(prompt,before,decision='reject',history=history)
    assert result['decision']=='accept'
    assert result['committed_map']==before
    assert status=='already_satisfied'
    assert 'no existe' in msg


def test_no_resurrection_from_rejected_map():
    before=sample()
    prompt='Elimina esa conexión inválida si existe.'
    history=[{'role':'user','content':'Añade una habitación sin dimensiones.'},{'role':'user','content':prompt}]
    result,status,msg=assess(prompt,before,decision='reject',history=history)
    assert result['decision']=='reject'
    assert status=='rejected'
    assert msg is None


def test_general_noop_mutation_not_accepted():
    before=sample()
    result,status,msg=assess('Crea un laboratorio nuevo.',before)
    assert result['decision']=='reject'
    assert result['validation_errors'][0]['code']=='P25_NOOP'
    assert status=='unfulfilled'


def test_report_only_is_not_a_failure():
    result,status,msg=assess('Muestra el mapa actual.',sample())
    assert result['decision']=='accept'
    assert status=='report_only'
    assert msg is None


def test_defer_is_not_an_accept():
    result,status,_=assess('Añade un sillón.',sample(),decision='defer')
    assert result['decision']=='defer'
    assert status=='needs_clarification'


def test_changed_state_not_claimed_instruction_faithful():
    m=sample();after=deepcopy(m);after['rooms'][1]['position_x']=9
    result,status,_=assess('Cambia la cocina.',m,after)
    assert result['decision']=='accept'
    assert status=='state_changed_unverified'


def test_existing_door_is_not_called_nonadjacent():
    before=sample()
    result,status,_=assess('Crea una puerta entre salón y cocina.',before)
    assert result['validation_errors'][0]['code']=='P25_NOOP'  # not auto-claimed as applied
    assert status=='unfulfilled'


def test_no_name_only_fallback_if_room_missing():
    before=sample()
    result,status,_=assess('Crea una puerta entre la oficina y la bodega.',before,decision='reject')
    assert status=='rejected'
    assert result['decision']=='reject'
