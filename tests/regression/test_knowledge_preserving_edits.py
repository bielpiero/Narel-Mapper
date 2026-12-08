import json
from copy import deepcopy
from pathlib import Path
from services.knowledge_preserving_edits import (
    apply_known_clarification, check_object_completion_scope, object_completion,
)

FIXTURE=Path(__file__).parent/'fixtures'/'m10_knowledge_edits.json'
DATA=json.loads(FIXTURE.read_text(encoding='utf-8'))


def test_t10_reproduced_and_repaired():
    case=DATA['t10']
    before=case['before']
    bad=case['bad_candidate']
    assert check_object_completion_scope(case['instruction'],before,bad)
    result, meta=apply_known_clarification(before,bad,case['instruction'])
    assert meta['kind']=='object_completion'
    assert meta['skip_auto_placement']
    assert check_object_completion_scope(case['instruction'],before,result)==[]
    assert result['rooms'][2]['position_x']==18
    assert result['rooms'][2]['position_y']==3
    assert result['rooms'][3]['position_y']==3
    assert len(result['connections'])==2
    obj=result['rooms'][2]['objects'][0]
    assert (obj['position_x'],obj['position_y'],obj['width'],obj['height'])==(1,1,1,1)
    assert before['rooms'][2]['objects']==[]


def test_t4_deferred_without_zero_dimensions():
    case=DATA['t4']
    result, meta=apply_known_clarification(case['before'],case['bad_candidate'],case['instruction'])
    assert meta['kind']=='incomplete_room'
    assert meta['skip_auto_placement']
    assert [r['name'] for r in result['rooms']]==[r['name'] for r in case['before']['rooms']]
    assert result['pending_rooms'][-1]=={'name':'biblioteca','width':None,'height':None,
        'spatial_relation':{'reference_room':'salón','direction':'north','gap':0.0}}


def test_scope_fails_on_unrelated_connection_change():
    case=DATA['t10']; result,_=apply_known_clarification(case['before'],case['bad_candidate'],case['instruction'])
    result['connections'].append({'origin_room':'salón','destination_room':'despacho'})
    assert any(code=='KB_OBJECT_SCOPE' for code,_ in check_object_completion_scope(case['instruction'],case['before'],result))


def test_scope_fails_on_wrong_furniture_position():
    case=DATA['t10']; result,_=apply_known_clarification(case['before'],case['bad_candidate'],case['instruction'])
    result['rooms'][2]['objects'][0]['position_x']=2
    assert any(code=='KB_OBJECT_FULFILLMENT' for code,_ in check_object_completion_scope(case['instruction'],case['before'],result))


def test_ambiguous_request_not_forced():
    case=DATA['t10']; before=case['before']; candidate=deepcopy(case['bad_candidate'])
    result, meta=apply_known_clarification(before,candidate,'Añade varios muebles donde puedas.')
    assert meta['status']=='not_applicable' and result==candidate


def test_preserve_existing_object_if_ambiguous():
    case=DATA['t10']; before=deepcopy(case['before'])
    before['rooms'][2]['objects'].append({'object_id':'mesa_1','object_class':'mesa','position_x':2,'position_y':2})
    result,meta=apply_known_clarification(before,case['bad_candidate'],case['instruction'])
    assert meta['status']=='not_applicable'


def test_source_is_immutable():
    case=DATA['t10'];before=deepcopy(case['before']);candidate=deepcopy(case['bad_candidate'])
    apply_known_clarification(before,candidate,case['instruction'])
    assert before==case['before'] and candidate==case['bad_candidate']


def test_t4_other_missing_info_left_untouched():
    case=DATA['t4'];bad=deepcopy(case['bad_candidate'])
    result,meta=apply_known_clarification(case['before'],bad,'Crea una biblioteca sin indicar medidas.')
    assert meta['status']=='not_applicable' and result==bad


def test_t5_completes_pending_room_after_t4():
    t4=DATA['t4']; t5=DATA['t5']
    deferred,_=apply_known_clarification(t4['before'],t4['bad_candidate'],t4['instruction'])
    result, meta=apply_known_clarification(deferred,t5['bad_candidate'],t5['instruction'])
    assert meta['kind']=='pending_room_completion'
    assert result.get('pending_rooms')==[]
    library=[r for r in result['rooms'] if r['name']=='biblioteca']
    assert len(library)==1 and (library[0]['position_x'],library[0]['position_y'],library[0]['width'],library[0]['height'])==(3,9,5,4)
    assert result['connections']==deferred['connections']
