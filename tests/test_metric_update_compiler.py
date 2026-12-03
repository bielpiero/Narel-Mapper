"""Deterministic tests of the v5 interpreter; no Ollama or benchmark-specific identifiers."""
from copy import deepcopy
from models.edit_models import EditOperation, EditPlan
from services.incremental_mapper import _empty_map, apply_edit_plan, process_incremental_message
from services.metric_update_compiler import compile_metric_update


def _building():
    plan=EditPlan(agent_response='',operations=[
        EditOperation(op='set_global',entity_id='CampusGamma',width=22,height=14),
        EditOperation(op='add_room',entity_id='aula',x=1,y=1,width=6,height=5),
        EditOperation(op='add_room',entity_id='taller',x=7,y=1,width=5,height=5),
        EditOperation(op='add_room',entity_id='laboratorio',x=12,y=1,width=5,height=5),
        EditOperation(op='add_object',entity_id='pupitre',room='aula',x=2,y=2,width=1,height=.5),
        EditOperation(op='add_object',entity_id='silla',room='aula',x=2,y=.5,width=.5,height=.5),
        EditOperation(op='add_object',entity_id='armario',room='taller',x=4,y=4,width=.6,height=.6),
    ])
    result=apply_edit_plan(_empty_map(),plan,use_backend=True)
    assert result['decision']=='accept',result['errors']
    return result['map']


def test_two_moves_corner_and_resize_compiled_without_llm(monkeypatch):
    old=_building()
    command=("Haz CUATRO modificaciones a la vez: (1) desplaza solo pupitre exactamente 0.40 m hacia el este; "
      "(2) desplaza solo silla exactamente 0.30 m hacia el norte; "
      "(3) lleva armario a la esquina noroeste de taller, dejando 0.10 m de margen con la pared oeste y pegándolo a la pared norte; "
      "(4) amplía pupitre de 1.00 a 1.20 m de ancho, manteniendo exactamente su centro geométrico.")
    plan=compile_metric_update(command,old)
    assert plan is not None
    assert [o.op for o in plan.operations]==['move_object','move_object','place_object','resize_object']
    result=apply_edit_plan(old,plan,use_backend=True)
    assert result['decision']=='accept',result['errors']
    assert len(result['map']['rooms'])==3
    aula=result['map']['rooms'][0]
    pupitre=next(o for o in aula['objects'] if o['object_id']=='pupitre')
    assert abs(pupitre['position_x']-2.3)<1e-8
    assert pupitre['width']==1.2
    assert old['rooms'][0]['objects'][0]['position_x']==2


def test_bad_room_move_rejected_atomically():
    old=_building()
    command='Sobre el plano, intenta desplazar la habitación taller exactamente 3.00 m hacia el oeste. No está permitido mover aula.'
    plan=compile_metric_update(command,old)
    assert plan is not None and len(plan.operations)==1
    assert plan.operations[0].entity_id=='taller'
    result=apply_edit_plan(old,plan,use_backend=True)
    assert result['decision']=='reject'
    assert result['map']==old
    assert any(e['code']=='C3' for e in result['errors'])


def test_group_atomicity_with_one_conflicting_resize():
    old=_building()
    command=('Necesito tres modificaciones: 1. Amplía aula de 6 a 7 metros de ancho; '
             '2. Desplaza pupitre 0.20 metros al este; '
             '3. Desplaza silla 0.20 metros al sur.')
    plan=compile_metric_update(command,old)
    assert plan and len(plan.operations)==3
    result=apply_edit_plan(old,plan,use_backend=True)
    assert result['decision']=='reject'
    assert result['map']==old


def test_defer_resolve_and_report():
    old=_building()
    text='Quiero añadir una nueva habitación llamada archivo inmediatamente al norte de aula. Todavía no sé cuánto mide.'
    plan=compile_metric_update(text,old)
    assert plan and plan.operations[0].op=='defer_room'
    result=apply_edit_plan(old,plan,use_backend=True)
    assert result['decision']=='defer'
    assert result['map']['pending_rooms'][0]['name']=='archivo'
    plan2=compile_metric_update('Ya tengo las dimensiones de archivo: 2 metros de ancho y 1 metro de alto. Dentro de archivo coloca un objeto llamado caja de 0.50 por 0.30 metros, con esquina suroeste local (0.20,0.20).',result['map'])
    assert plan2 and len(plan2.operations)==2
    result2=apply_edit_plan(result['map'],plan2,use_backend=True)
    assert result2['decision']=='accept',result2['errors']
    assert len(result2['map']['rooms'])==4
    assert compile_metric_update('Sin reconstruir la vivienda desde cero ni introducir nuevos cambios, proporciona el estado completo.',result2['map']).operations[0].op=='report'


def test_false_success_and_unsupported_edits_fall_back():
    old=_building()
    assert compile_metric_update('Mueve el aula un poquito hacia la ventana.',old) is None
    assert compile_metric_update('Haz cuatro modificaciones: desplaza pupitre 0.4 m al este.',old) is None
    assert compile_metric_update('Amplía pupitre de 99 a 100 m de ancho.',old) is None
    assert compile_metric_update('Desplaza inventado 2 metros al oeste.',old) is None
    assert compile_metric_update('Borra el aula y desplaza pupitre 1 metro al este.',old) is None


def test_elliptical_second_move():
    old=_building()
    plan=compile_metric_update('Desplaza pupitre 0.20 metros al este y silla 0.20 metros al sur.',old)
    assert plan and len(plan.operations)==2
    assert [o.entity_id for o in plan.operations]==['pupitre','silla']


def test_full_pipeline_preserves_accepted_map_on_rejection(monkeypatch):
    monkeypatch.setenv('MAPPER_METRIC_COMPILER','1')
    old=_building()
    before=deepcopy(old)
    state={'semantic_map':old,'messages':[],'event_log':[]}
    new_state,result=process_incremental_message(state,
       'Intenta desplazar la habitación taller exactamente 3 metros hacia el oeste.')
    assert result['commit_decision']=='reject'
    assert result['semantic_map']==before
    assert result['last_llm_calls']==0
    assert new_state['event_log'][-1]['decision']=='reject'
