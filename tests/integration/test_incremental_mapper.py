"""Pure deterministic tests. No Ollama, cloud API, LangGraph or GitHub needed."""
from copy import deepcopy

from models.edit_models import EditOperation as E, EditPlan
from services.incremental_mapper import apply_edit_plan, _counts_requested, _multi_phase


def p(*ops):
    return EditPlan(agent_response="test", operations=[E(**data) for data in ops])


def initial():
    first=p(
        dict(op="set_global", entity_id="Demo", width=12, height=10),
        dict(op="add_room", entity_id="salon", x=1, y=1, width=5, height=5),
        dict(op="add_room", entity_id="cocina", reference="salon",direction="east",width=3,height=5),
        dict(op="add_object",entity_id="mesa",room="salon",width=1.6,height=.6,anchor="center"),
        dict(op="add_object",entity_id="frigorifico",room="cocina",width=.8,height=.8,anchor="northeast"),
    )
    result=apply_edit_plan(None,first,use_backend=False)
    assert result["decision"]=="accept",result["errors"]
    return result["map"]


def test_create_rooms_objects_local_positions():
    m=initial()
    assert len(m["rooms"])==2
    assert m["rooms"][1]["position_x"] == 6
    mesa=m["rooms"][0]["objects"][0]
    assert (mesa["position_x"],mesa["position_y"]) == (1.7,2.2)
    fridge=m["rooms"][1]["objects"][0]
    assert round(fridge["position_x"],5)==2.2
    assert round(fridge["position_y"],5)==4.2


def test_reject_atomic_room_move():
    before=initial()
    original=deepcopy(before)
    result=apply_edit_plan(before,p(dict(op="move_room",entity_id="cocina",dx=-1,dy=0)),use_backend=False)
    assert result["decision"]=="reject"
    assert result["map"]==original
    assert before==original
    assert any(e["code"]=="C3" for e in result["errors"])


def test_edit_locality_by_construction():
    before=initial()
    result=apply_edit_plan(before,p(dict(op="move_object",entity_id="mesa",dx=.4,dy=0)),use_backend=False)
    assert result["decision"]=="accept"
    assert result["map"]["rooms"][1]==before["rooms"][1]
    assert result["map"]["rooms"][0]["objects"][0]["position_x"]==2.1
    assert before["rooms"][0]["objects"][0]["position_x"]==1.7


def test_defer_and_resolve_room_saved_reference():
    before=initial()
    deferred=apply_edit_plan(before,p(dict(op="defer_room",entity_id="archivo",reference="salon",direction="north")),use_backend=False)
    assert deferred["decision"]=="defer"
    assert deferred["map"]["rooms"]==before["rooms"]
    assert deferred["map"]["pending_rooms"][0]["name"]=="archivo"
    completed=apply_edit_plan(deferred["map"],p(
        dict(op="resolve_room",entity_id="archivo",width=2,height=1),
        dict(op="add_object",entity_id="estante",room="archivo",x=.2,y=.2,width=.8,height=.3)),use_backend=False)
    assert completed["decision"]=="accept",completed["errors"]
    assert completed["map"]["rooms"][2]["position_y"]==6
    assert completed["map"]["pending_rooms"]==[]


def test_compound_transaction_rollback_even_if_first_operation_was_valid():
    before=initial()
    compound=p(dict(op="move_object",entity_id="mesa",dx=.2,dy=0),
               dict(op="resize_room",entity_id="salon",width=6))
    result=apply_edit_plan(before,compound,use_backend=False)
    assert result["decision"]=="reject"
    assert result["map"]==before
    assert result["candidate"]!=before


def test_object_outside_room_rejected():
    before=initial()
    result=apply_edit_plan(before,p(dict(op="move_object",entity_id="mesa",dx=10,dy=0)),use_backend=False)
    assert result["decision"]=="reject"
    assert any(i["code"]=="C6" for i in result["errors"])


def test_object_overlap_rejected():
    before=initial()
    result=apply_edit_plan(before,p(dict(op="add_object",entity_id="sofa",room="salon",x=1.7,y=2.2,width=2,height=.9)),use_backend=False)
    assert result["decision"]=="reject"
    assert any(i["code"]=="C7" for i in result["errors"])


def test_door_requires_shared_wall():
    before=initial()
    p1=p(dict(op="add_connection",room="salon",destination="cocina",width=1.0))
    assert apply_edit_plan(before,p1,use_backend=False)["decision"]=="accept"
    p2=p(dict(op="add_room",entity_id="almacen",x=9,y=7,width=2,height=2),
         dict(op="add_connection",room="salon",destination="almacen",width=1.0))
    result=apply_edit_plan(before,p2,use_backend=False)
    assert result["decision"]=="reject"
    assert result["map"]==before


def test_count_check_and_no_silent_success():
    before=initial()
    result=apply_edit_plan(before,p(dict(op="report")),use_backend=False,counts={"rooms":3,"objects":2})
    assert result["decision"]=="reject"
    assert any(e["code"]=="COMPLETENESS" for e in result["errors"])
    assert _counts_requested("exactamente ocho habitaciones y dieciséis objetos") == {"rooms":8,"objects":16}


def test_disallowed_noop_empty_plan():
    before=initial()
    result=apply_edit_plan(before,EditPlan(agent_response="sí",operations=[]),use_backend=False)
    assert result["decision"]=="reject"


def test_split_without_hardcoded_room_names():
    instruction="El espacio tiene habitaciones rectangulares con posiciones definidas. "*24+" Ahora amuebla los espacios. " + "En el taller hay varias herramientas de tamaño variable. "*24
    parts=_multi_phase(instruction)
    assert parts is not None
    assert "Ahora amuebla" in parts[1]
