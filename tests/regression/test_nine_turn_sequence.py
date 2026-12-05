"""Nine-turn deterministic feasibility test (operation interpreter is NOT mocked)."""
from models.edit_models import EditOperation as E, EditPlan
from services.incremental_mapper import apply_edit_plan


def plan(*items):
    return EditPlan(agent_response="test", operations=[E(**x) for x in items])


ROOMS = [
    ("salon",1,1,6,5), ("cocina",7,1,4,5), ("bano",11,1,3,3),
    ("lavadero",14,1,3,3), ("pasillo",11,4,6,2), ("dormitorio",1,6,6,5),
    ("despacho",7,6,4,5), ("comedor",11,6,6,5),
]
OBJECTS = [
    ("mesa_salon","salon",2.2,2.2,1.6,.6),
    ("sofa_salon","salon",1.8,.6,2.4,.9),
    ("televisor_salon","salon",2.4,4.8,1.2,.2),
    ("mesa_cocina","cocina",1.4,2.1,1.2,.8),
    ("frigorifico","cocina",3.2,4.2,.8,.8),
    ("lavabo","bano",.3,2.5,.6,.5),
    ("inodoro","bano",2,.4,.7,.7),
    ("lavadora","lavadero",.4,.4,.7,.7),
    ("armario_lavadero","lavadero",1.4,2.5,1.2,.5),
    ("cama","dormitorio",2,1.8,2,1.6),
    ("armario_dormitorio","dormitorio",.4,4.4,2,.6),
    ("escritorio","despacho",1.2,2.1,1.6,.8),
    ("estanteria","despacho",3.4,1.5,.6,2),
    ("mesa_comedor","comedor",2,2,2,1),
    ("silla_norte","comedor",2.75,3.3,.5,.5),
    ("silla_sur","comedor",2.75,1.2,.5,.5),
]


def test_nine_turns_can_be_processed_from_compact_operations():
    calls=[]
    first=[dict(op="set_global",entity_id="ViviendaStress01",width=18,height=13)]
    first += [dict(op="add_room",entity_id=n,x=x,y=y,width=w,height=h) for n,x,y,w,h in ROOMS]
    first += [dict(op="add_object",entity_id=n,room=r,x=x,y=y,width=w,height=h)
              for n,r,x,y,w,h in OBJECTS]
    calls.append((first,"accept"))
    calls.append(([
        dict(op="move_object",entity_id="mesa_salon",dx=.4,dy=0),
        dict(op="move_object",entity_id="sofa_salon",dx=0,dy=.3),
        dict(op="place_object",entity_id="frigorifico",anchor="northwest",margin_x=.1),
        dict(op="resize_object",entity_id="mesa_comedor",width=2.4,keep_center=True),
    ],"accept"))
    calls.append(([dict(op="move_room",entity_id="despacho",dx=-2,dy=0)],"reject"))
    calls.append(([dict(op="defer_room",entity_id="archivo",reference="comedor",direction="north")],"defer"))
    calls.append(([
        dict(op="resolve_room",entity_id="archivo",width=2,height=1),
        dict(op="add_object",entity_id="estanteria_archivo",room="archivo",x=.2,y=.2,width=.8,height=.3),
    ],"accept"))
    calls.append(([
        dict(op="resize_room",entity_id="salon",width=7),
        dict(op="move_object",entity_id="mesa_salon",dx=.2,dy=0),
        dict(op="move_object",entity_id="silla_sur",dx=0,dy=-.2),
    ],"reject"))
    calls.append(([
        dict(op="move_object",entity_id="mesa_salon",dx=.2,dy=0),
        dict(op="move_object",entity_id="silla_sur",dx=0,dy=-.2),
    ],"accept"))
    calls.append(([dict(op="add_connection",room="dormitorio",destination="lavadero",width=1)],"reject"))
    calls.append(([dict(op="report")],"accept"))
    accepted=None
    results=[]
    for number,(ops,expect) in enumerate(calls,1):
        result=apply_edit_plan(accepted,plan(*ops),use_backend=False)
        assert result["decision"]==expect, f"T{number}: {result['errors']}"
        accepted=result["map"]
        results.append(result["decision"])
    assert results == ["accept","accept","reject","defer","accept","reject","accept","reject","accept"]
    assert len(accepted["rooms"])==9
    assert sum(len(r.get("objects") or []) for r in accepted["rooms"])==17
    assert accepted["pending_rooms"]==[]
    assert accepted["connections"]==[]
    sala=next(r for r in accepted["rooms"] if r["name"]=="salon")
    mesa=next(o for o in sala["objects"] if o["object_id"]=="mesa_salon")
    assert round(mesa["position_x"],6)==2.8
    comedor=next(r for r in accepted["rooms"] if r["name"]=="comedor")
    chair=next(o for o in comedor["objects"] if o["object_id"]=="silla_sur")
    assert round(chair["position_y"],6)==1.0
