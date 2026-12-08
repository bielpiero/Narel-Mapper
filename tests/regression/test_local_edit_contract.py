"""M7 local placement regression tests: nested parent and exact object coordinates."""
from copy import deepcopy

from services.grounded_edit_integrity import _spec, grounded_edit
from services.local_edit_contract import check_local_edit


def state():
    return {
        'global_space': {'name':'M7','width':40,'height':40},
        'rooms': [
            {'name':'salón','width':8,'height':8,'position_x':2,'position_y':2,
             'nested_rooms':[],'objects':[],'spatial_relation':None},
            {'name':'dormitorio','width':6,'height':6,'position_x':15,'position_y':15,
             'nested_rooms':[],'objects':[],'spatial_relation':None},
            {'name':'sala técnica','width':5,'height':5,'position_x':25,'position_y':5,
             'nested_rooms':[],'objects':[],'spatial_relation':None},
        ],'connections':[],'pending_rooms':[],'pending_connections':[],'blocked_connections':[]}


def test_m7_t7_recognizes_exact_real_prompt():
    prompt='Dentro del dormitorio crea un baño de 2 por 2 metros en posición local (1,1).'
    spec=_spec(prompt)
    assert spec is not None and spec['op']=='add_nested' and spec['parent']=='dormitorio'
    before=state()
    wrong=deepcopy(before)
    wrong['rooms'][0]['nested_rooms']=[{'name':'baño','width':2,'height':2,'position_x':1,'position_y':1}]
    result, info=grounded_edit(before,wrong,prompt)
    assert info['status']=='applied'
    assert result['rooms'][0]['nested_rooms']==[]
    assert [r['name'] for r in result['rooms'][1]['nested_rooms']]==['baño']
    assert check_local_edit(prompt,result)==[]
    assert before['rooms'][1]['nested_rooms']==[]


def test_m7_t7_rejects_wrong_parent_even_if_geometry_valid():
    before=state(); wrong=deepcopy(before)
    wrong['rooms'][0]['nested_rooms']=[{'name':'baño','width':2,'height':2,'position_x':1,'position_y':1}]
    errors=check_local_edit('Dentro del dormitorio crea un baño de 2 por 2 metros en posición local (1,1).',wrong)
    assert errors and errors[0][0]=='LOCAL_EDIT_PARENT'


def test_m7_t14_exact_coords_and_original_technical_room():
    before=state()
    before,_=grounded_edit(before,{},'Dentro del dormitorio crea un baño de 2 por 2 metros en posición local (1,1).')
    instruction='Mantén la sala técnica en su posición original y añade una mesa de 2 por 1 metros en el salón, en posición local (2,2).'
    result,info=grounded_edit(before,{},instruction)
    assert info['status']=='applied'
    obj=result['rooms'][0]['objects'][0]
    assert (obj['position_x'],obj['position_y'],obj['width'],obj['height'])==(2,2,2,1)
    assert result['rooms'][2]==before['rooms'][2]
    assert check_local_edit(instruction,result)==[]


def test_m7_t14_rejects_silent_relocation():
    instruction='Mantén la sala técnica en su posición original y añade una mesa de 2 por 1 metros en el salón, en posición local (2,2).'
    before=state(); wrong=deepcopy(before)
    wrong['rooms'][0]['objects']=[{'object_class':'mesa','object_id':'mesa_1','width':2,'height':1,'position_x':3,'position_y':3}]
    errors=check_local_edit(instruction,wrong)
    assert errors and errors[0][0]=='LOCAL_EDIT_OBJECT'


def test_m6_supported_syntax_still_recognized():
    prompt='Dentro de la biblioteca, crea una zona de archivo de 2 por 2 metros con posición local (1,1).'
    assert _spec(prompt)['op']=='add_nested'
    prompt='Añade una mesa de 2 por 1 metros en el aula, con posición local (1,2).'
    assert _spec(prompt)['op']=='add_object'


def test_unknown_request_does_not_invent_edits():
    assert check_local_edit('Mueve un poco la mesa.',state())==[]
    assert _spec('Crea un baño dentro del dormitorio.') is None


def test_duplicate_nested_name_is_not_accepted():
    s=state(); p='Dentro del dormitorio crea un baño de 2 por 2 metros en posición local (1,1).'
    s['rooms'][1]['nested_rooms']=[{'name':'baño','width':2,'height':2,'position_x':1,'position_y':1}]
    s['rooms'][0]['nested_rooms']=[{'name':'baño','width':2,'height':2,'position_x':1,'position_y':1}]
    assert check_local_edit(p,s)
