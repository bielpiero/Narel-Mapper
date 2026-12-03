"""State-management test with a fake interpreter, real deterministic executor.

This test deliberately does not claim any real LLM accuracy.
"""
from copy import deepcopy
import sys
import types

from models.edit_models import EditOperation as E, EditPlan
from services import incremental_mapper as mapper


def test_state_kept_after_invalid_and_unchanged_under_report(monkeypatch):
    sequence = iter([
        EditPlan(agent_response="add", operations=[
            E(op="set_global", entity_id="Demo", width=10, height=10),
            E(op="add_room", entity_id="salon", x=0, y=0, width=5, height=5),
            E(op="add_room", entity_id="cocina", x=5, y=0, width=5, height=5),
        ]),
        EditPlan(agent_response="move", operations=[E(op="move_room", entity_id="cocina", dx=-1, dy=0)]),
        EditPlan(agent_response="show", operations=[E(op="report")]),
    ])

    def fake_plan(state, prompt, provisional, phase, correction=""):
        return next(sequence), 0.001

    # The real repository supplies these modules; stub only for this isolated unit test.
    config=types.ModuleType("config")
    settings_mod=types.ModuleType("config.settings")
    settings_mod.settings=type("Settings",(),{"MAX_MEMORY_MESSAGES":10})()
    config.settings=settings_mod
    guard=types.ModuleType("services.commit_guard")
    guard.validate_map=lambda candidate: []
    monkeypatch.setitem(sys.modules,"config",config)
    monkeypatch.setitem(sys.modules,"config.settings",settings_mod)
    monkeypatch.setitem(sys.modules,"services.commit_guard",guard)
    monkeypatch.setattr(mapper,"_plan",fake_plan)
    monkeypatch.setenv("MAPPER_PLAN_REPAIRS","0")
    state={"semantic_map":None,"messages":[],"event_log":[]}
    state,r1=mapper.process_incremental_message(state,"Create a global room and two spaces.")
    assert r1["commit_decision"]=="accept"
    before=deepcopy(r1["semantic_map"])
    state,r2=mapper.process_incremental_message(state,"Move cocina 1 m west")
    assert r2["commit_decision"]=="reject"
    assert r2["semantic_map"]==before
    state,r3=mapper.process_incremental_message(state,"Report complete accepted map")
    assert r3["commit_decision"]=="accept"
    assert r3["semantic_map"]==before
    assert '"rejected_requests"' in r3["agent_response"]
    assert len(state["event_log"])==3
