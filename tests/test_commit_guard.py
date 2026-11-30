"""Pure offline regression tests: no Ollama, no LangGraph, no tokens."""
from copy import deepcopy
from services.commit_guard import apply_guard, reconcile_state, validate_map


def room(name,x,y,w,h,**extras):
    return {"name":name,"position_x":x,"position_y":y,"width":w,"height":h,"orientation":0.,"objects":[],"nested_rooms":[],"spatial_relation":None,**extras}


def map_of(*rooms, pending=None, connections=None):
    return {"global_space":{"name":"Lab","width":16,"height":16}, "rooms":list(rooms),
            "pending_rooms":list(pending or []),"pending_connections":[],"blocked_connections":[],"connections":list(connections or [])}


def valid_map():
    return map_of(room("living",5.5,5,5,6),room("kitchen",5.5,11,4,4))


def codes(m):
    return [x.code for x in validate_map(m)]


def test_valid_adjacent_top_level_map():
    assert codes(valid_map())==[]


def test_overlap_rejected_and_state_unchanged():
    old=valid_map(); original=deepcopy(old)
    proposal=deepcopy(old); proposal["rooms"].append(room("bad",4,12,3,3))
    res=apply_guard(old,proposal)
    assert res["decision"]=="reject" and "C3" in [x["code"] for x in res["validation_errors"]]
    assert res["committed_map"]==old and old==original
    assert len(res["candidate_map"]["rooms"])==3


def test_valid_corrected_candidate_accepted_after_rejection():
    old=valid_map(); reject=deepcopy(old); reject["rooms"].append(room("bad",4,12,3,3))
    assert apply_guard(old,reject)["decision"]=="reject"
    corrected=deepcopy(old); corrected["rooms"].append(room("bad",1.5,12,3,3))
    res=apply_guard(old,corrected)
    assert res["decision"]=="accept"
    assert len(res["committed_map"]["rooms"])==3


def test_deferred_candidate_adds_pending_without_changing_geometry():
    old=valid_map(); proposed=deepcopy(old)
    proposed["pending_rooms"]=[{"name":"hall","width":None,"height":None,"spatial_relation":None}]
    result=apply_guard(old,proposed)
    assert result["decision"]=="defer"
    assert result["committed_map"]["rooms"]==old["rooms"]
    assert result["committed_map"]["pending_rooms"][0]["name"]=="hall"


def test_rejected_move_preserves_unrelated_rooms():
    before=valid_map(); proposed=deepcopy(before)
    proposed["rooms"][0]["position_y"]=9
    result=apply_guard(before,proposed)
    assert result["decision"]=="reject"
    assert result["committed_map"]==before


def test_out_of_bounds_rejected():
    assert "C2" in codes(map_of(room("out",15,15,3,3)))


def test_nested_region_containment_and_recursive_coordinates():
    bathroom=room("bathroom",1,1,2,2)
    bedroom=room("bedroom",2,2,6,6,nested_rooms=[bathroom])
    assert codes(map_of(bedroom))==[]
    bad=deepcopy(bedroom);bad["nested_rooms"][0]["position_x"]=5
    assert "C2" in codes(map_of(bad))


def test_sibling_nested_overlap_rejected():
    a=room("a",1,1,2,2);b=room("b",2,2,2,2)
    p=room("parent",1,1,6,6,nested_rooms=[a,b])
    assert "C3" in codes(map_of(p))


def test_parent_child_not_counted_as_overlap():
    p=room("parent",1,1,6,6,nested_rooms=[room("child",0,0,2,2)])
    assert "C3" not in codes(map_of(p))


def test_duplicate_region_and_object_identifiers():
    assert "C5" in codes(map_of(room("dup",0,0,2,2),room("dup",3,0,2,2)))
    r=room("r",0,0,3,3,objects=[{"object_id":"r","width":1,"height":1}])
    assert "C5" in codes(map_of(r))


def test_bad_geometry_dimensions():
    assert "C2" in codes(map_of(room("bad",1,1,-2,3)))


def test_non_adjacent_explicit_connection_rejected():
    d={"origin_room":"a","destination_room":"b","connection_type":"door","width":1,"wall_position":"east","wall_offset":1}
    assert "C4" in codes(map_of(room("a",0,0,3,3),room("b",5,0,3,3),connections=[d]))


def test_valid_door_and_bad_offset():
    d={"origin_room":"a","destination_room":"b","connection_type":"door","width":1,"wall_position":"east","wall_offset":1.5}
    m=map_of(room("a",0,0,3,3),room("b",3,0,3,3),connections=[d])
    assert codes(m)==[]
    m["connections"][0]["wall_offset"]=10
    assert "C4" in codes(m)


def test_discarded_explicit_connection_request_rejected():
    before=map_of(room("a",0,0,3,3),room("b",5,0,3,3))
    raw=deepcopy(before)
    raw["connections"].append({"origin_room":"a","destination_room":"b","connection_type":"door","width":1,"wall_position":"east"})
    assert apply_guard(before, before, raw)["decision"]=="reject"


def test_clamped_candidate_must_not_be_committed():
    before=map_of(room("a",0,0,3,3))
    after=deepcopy(before);after["rooms"][0]["position_x"]=13
    state={"pre_turn_map":before,"semantic_map":after,"raw_llm_candidate":after,"clamped_move_rooms":["a"],
            "agent_response":"Ajustado", "messages":[{"role":"assistant","content":"Ajustado"}]}
    updated=reconcile_state(state)
    assert updated["commit_decision"]=="reject"
    assert updated["semantic_map"]==before
    assert updated["messages"][-1]["content"]==updated["agent_response"]


def test_rejected_candidate_preserved_for_next_turn():
    before=valid_map();proposed=deepcopy(before);proposed["rooms"].append(room("bad",4,12,3,3))
    state={"pre_turn_map":before,"semantic_map":proposed,"raw_llm_candidate":proposed,"messages":[{"role":"assistant","content":"OK"}]}
    updated=reconcile_state(state)
    assert updated["rejected_candidate"]==proposed
    assert updated["semantic_map"]==before
    assert updated["commit_decision"]=="reject"


def test_cyclic_placement_dependency():
    a=room("a",1,1,3,3,spatial_relation={"reference_room":"b","direction":"east","gap":0})
    b=room("b",5,1,3,3,spatial_relation={"reference_room":"a","direction":"west","gap":0})
    assert "C1" in codes(map_of(a,b))
