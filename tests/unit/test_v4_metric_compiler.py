"""Pure deterministic parser and transaction tests. No Ollama, model or benchmarks altered."""
from copy import deepcopy
import sys
import types

from models.edit_models import EditPlan
from services import incremental_mapper as mapper


def _environment(monkeypatch):
    cfg = types.ModuleType('config.settings')
    cfg.settings = type('Settings', (), {'MAX_MEMORY_MESSAGES': 10, 'MAX_CONTEXT_MESSAGES': 6})()
    root = types.ModuleType('config')
    root.settings = cfg
    guard = types.ModuleType('services.commit_guard')
    guard.validate_map = lambda m: []
    monkeypatch.setitem(sys.modules,'config',root)
    monkeypatch.setitem(sys.modules,'config.settings',cfg)
    monkeypatch.setitem(sys.modules,'services.commit_guard',guard)
    monkeypatch.setenv('MAPPER_METRIC_COMPILER','1')
    monkeypatch.setenv('MAPPER_PLAN_REPAIRS','0')


def test_first_turn_requires_no_llm_and_preserves_16_objects(monkeypatch):
    from tests.runners import stress_test
    _environment(monkeypatch)
    def no_llm(*args, **kwargs):
        raise AssertionError('The explicit metric task should not call an LLM')
    monkeypatch.setattr(mapper,'_plan',no_llm)
    original={'semantic_map':None, 'messages':[], 'event_log':[]}
    updated, result=mapper.process_incremental_message(original,stress_test.TURN_1)
    assert result['commit_decision']=='accept',result['validation_errors']
    assert original['semantic_map'] is None
    assert mapper._count_entities(result['semantic_map'])=={'rooms':8,'objects':16}
    assert stress_test.audit(result['semantic_map'],1)['object_geometry_match']==1.0
    assert result['last_llm_calls']==0
    assert all(p['interpreter']=='deterministic_metric' for p in result['last_raw_llm_candidate']['plans'])


def test_parser_generalizes_to_different_names_and_dimensions():
    text='Construye un espacio llamado CampusZeta de 12 m de ancho y 8 m de alto. Zona A: galeria de 3x2 m con origen (1,1); almacen de 2x2 m con origen (5,1).'
    staged=mapper._empty_map()
    plan=mapper._compile_metric_chunk(text,staged,'regions')
    assert plan is not None
    r=mapper.apply_edit_plan(staged,plan,use_backend=False)
    assert r['decision']=='accept',r['errors']
    assert mapper._count_entities(r['map'])['rooms']==2
    objs='- En galeria: banco_azul (1.20x0.50 m), centrado en ambos ejes; pupitre_01 (0.50x0.50 m), con esquina suroeste local (0.20,0.20).'
    plan2=mapper._compile_metric_chunk(objs,r['map'],'objects')
    assert plan2 is not None
    r2=mapper.apply_edit_plan(r['map'],plan2,use_backend=False)
    assert r2['decision']=='accept',r2['errors']
    assert mapper._count_entities(r2['map'])['objects']==2
    assert mapper._room(r2['map'],'galeria')['objects'][0]['position_x']==0.9


def test_ambiguity_falls_back_to_llm():
    assert mapper._compile_metric_chunk('Pon la oficina al norte del salón',mapper._empty_map(),'regions') is None
    assert mapper._compile_metric_chunk('- En galeria: banco (1x1 m), al lado de la ventana.',{'global_space':{},'rooms':[{'name':'galeria'}]},'objects') is None


def test_invalid_geometry_is_rejected_atomically():
    staged=mapper._empty_map()
    text='Crea una planta llamada CampusB de 10 m de ancho y 10 m de alto. sala_a de 6x5 m con origen (1,1); sala_b de 6x5 m con origen (4,1).'
    plan=mapper._compile_metric_chunk(text,staged,'regions')
    assert plan is not None
    r=mapper.apply_edit_plan(staged,plan,use_backend=False)
    assert r['decision']=='reject'
    assert r['map']==staged
    assert any(e['code']=='C3' for e in r['errors'])
