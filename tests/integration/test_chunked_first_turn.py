"""Mock interpretation at the LLM boundary: checks retry/chunk/atomic orchestration.

Does NOT assess the accuracy of Ollama or the particular model.
"""
from copy import deepcopy
import re
import sys
import types

from models.edit_models import EditOperation as E, EditPlan
from services import incremental_mapper as mapper


def test_first_turn_chunking_and_repair_keeps_one_atomic_commit(monkeypatch):
    from tests.runners import stress_test

    settings_module=types.ModuleType('config.settings')
    settings_module.settings=type('Settings',(),{'MAX_MEMORY_MESSAGES':10,'MAX_CONTEXT_MESSAGES':6})()
    config_module=types.ModuleType('config')
    config_module.settings=settings_module
    guard=types.ModuleType('services.commit_guard')
    guard.validate_map=lambda m: []
    monkeypatch.setitem(sys.modules,'config',config_module)
    monkeypatch.setitem(sys.modules,'config.settings',settings_module)
    monkeypatch.setitem(sys.modules,'services.commit_guard',guard)
    monkeypatch.setenv('MAPPER_PLAN_REPAIRS','2')
    monkeypatch.setenv('MAPPER_METRIC_COMPILER','0')

    objects={oid:(room, *values) for room,items in stress_test.OBJECTS.items() for oid,values in items.items()}
    attempts={}

    def fake_plan(state,chunk,staged,phase,correction=''):
        calls=attempts.setdefault((chunk,phase),0)
        attempts[(chunk,phase)]+=1
        ops=[]
        if 'ViviendaStress01 de 18 m' in chunk and not (staged.get('global_space')):
            ops.append(E(op='set_global',entity_id='ViviendaStress01',width=18,height=13))
        required_rooms=mapper._explicit_ids(chunk,'regions')
        required_objs=mapper._explicit_ids(chunk,'objects')
        if phase=='regions':
            for name in sorted(required_rooms):
                x,y,w,h=stress_test.ROOMS[name]
                # Intentionally simulate a bad first extraction.
                if name=='cocina' and not correction:
                    x=1
                ops.append(E(op='add_room',entity_id=name,x=x,y=y,width=w,height=h))
        if phase=='objects':
            for name in sorted(required_objs):
                if name=='frigorifico' and not correction:
                    continue
                room,x,y,w,h=objects[name]
                ops.append(E(op='add_object',entity_id=name,room=room,x=x,y=y,width=w,height=h))
        if phase=='repair':
            missing=correction.split('omitted: ',1)[-1].split('.',1)[0].split(', ')
            for name in missing:
                if name in objects:
                    room,x,y,w,h=objects[name]
                    ops.append(E(op='add_object',entity_id=name,room=room,x=x,y=y,width=w,height=h))
        return EditPlan(agent_response='mock',operations=ops),.01

    monkeypatch.setattr(mapper,'_plan',fake_plan)
    state={'semantic_map':None,'messages':[],'event_log':[]}
    updated,result=mapper.process_incremental_message(state,stress_test.TURN_1)
    assert result['commit_decision']=='accept',result['validation_errors']
    assert len(result['semantic_map']['rooms'])==8
    assert sum(len(r['objects']) for r in result['semantic_map']['rooms'])==16
    assert state['semantic_map'] is None
    assert len(updated['event_log'])==1
    assert result['last_llm_calls'] > 11


def test_extract_explicit_entities_without_preloading_benchmark_names():
    s='Añade galeria de 3x4 m y almacen de 2x3 m. - En galeria: banco_azul (1.20x0.50 m).'
    assert mapper._explicit_ids(s,'regions') == {'galeria','almacen'}
    assert mapper._explicit_ids(s,'objects') == {'banco_azul'}


def test_first_turn_subplan_rejection_does_not_mutate_accepted_state(monkeypatch):
    from tests.runners import stress_test
    settings_module=types.ModuleType('config.settings')
    settings_module.settings=type('Settings',(),{'MAX_MEMORY_MESSAGES':10,'MAX_CONTEXT_MESSAGES':6})()
    config_module=types.ModuleType('config')
    config_module.settings=settings_module
    guard=types.ModuleType('services.commit_guard')
    guard.validate_map=lambda m: []
    monkeypatch.setitem(sys.modules,'config',config_module)
    monkeypatch.setitem(sys.modules,'config.settings',settings_module)
    monkeypatch.setitem(sys.modules,'services.commit_guard',guard)
    monkeypatch.setenv('MAPPER_PLAN_REPAIRS','1')
    monkeypatch.setenv('MAPPER_METRIC_COMPILER','0')

    def fake_plan(*args,**kwargs):
        return EditPlan(agent_response='bad',operations=[E(op='add_room',entity_id='x',width=5,height=5,x=0,y=0)]),.01
    monkeypatch.setattr(mapper,'_plan',fake_plan)
    state={'semantic_map':None,'messages':[],'event_log':[]}
    updated,result=mapper.process_incremental_message(state,stress_test.TURN_1)
    assert result['commit_decision']=='reject'
    assert result['semantic_map']['rooms']==[]
    assert len(result['validation_errors'])>=1
    assert state['semantic_map'] is None
