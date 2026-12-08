"""Independent, deterministic, *atomic* commit guard for NAREL-Mapper.

No LLM imports. The accepted map is committed only after validating the
complete post-layout candidate. The rejected candidate is kept separately
for subsequent human-guided repair.

This module validates the C1-C5 constraints described in the IROS manuscript.
It intentionally does not claim physical grounding or collision-free furniture.
"""
from __future__ import annotations

from copy import deepcopy
from services.instruction_integrity import inspect_intent
from dataclasses import dataclass
from math import isfinite
from typing import Any
from services.extended_validation import validate_objects, validate_edit_scope
from services.edit_scope_validation import validate_clearances, validate_scope_fase11

OVERLAP_TOL = 1e-3
CONNECTION_TOL = 0.05


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "detail": self.detail}


def _finite_positive(value: Any) -> bool:
    try:
        return isfinite(float(value)) and float(value) > 0
    except (ValueError, TypeError, OverflowError):
        return False


def _finite_number(value: Any) -> bool:
    try:
        return isfinite(float(value))
    except (ValueError, TypeError, OverflowError):
        return False


def _geometry_unchanged(before: dict, after: dict) -> bool:
    """Compare validated, placed content; unresolved buckets are deliberately excluded."""
    keys = ("global_space", "rooms", "connections", "blocked_connections")
    return all(before.get(k) == after.get(k) for k in keys)


def validate_map(candidate: dict | None) -> list[ValidationIssue]:
    """C1-C5 over an already layout-resolved candidate; no mutation."""
    m = candidate or {}
    issues: list[ValidationIssue] = []

    def err(code: str, detail: str) -> None:
        issues.append(ValidationIssue(code, detail))

    if not isinstance(m, dict):
        return [ValidationIssue("SCHEMA", "Map must be a dictionary")]
    global_space = m.get("global_space")
    rooms = m.get("rooms") or []
    pending = m.get("pending_rooms") or []
    connections = m.get("connections") or []
    if not isinstance(rooms, list) or not isinstance(pending, list) or not isinstance(connections, list):
        return [ValidationIssue("SCHEMA", "Room, pending and connection containers must be lists")]
    if not isinstance(global_space, dict) and (rooms or connections):
        err("C2", "Placed regions require a global space")
    if isinstance(global_space, dict):
        if not _finite_positive(global_space.get("width")) or not _finite_positive(global_space.get("height")):
            err("C2", "Global width and height must be positive and finite")

    # Path-qualified room records support arbitrary nesting depth.
    seen_names: set[str] = set()
    seen_objects: set[str] = set()
    indexed: dict[str, dict] = {}
    siblings_by_parent: dict[str, list[dict]] = {}

    def walk(children: list, parent: dict | None, path: str, ancestors: frozenset[str], origin: tuple[float,float], stack_ids: frozenset[int]):
        for idx, room in enumerate(children):
            if not isinstance(room, dict):
                err("SCHEMA", f"{path}[{idx}] is not a room dictionary")
                continue
            name = room.get("name")
            if not isinstance(name, str) or not name.strip():
                err("C5", f"Missing room name at {path}[{idx}]")
                continue
            if name in seen_names or name in seen_objects:
                err("C5", f"Non-unique entity identifier: {name}")
            seen_names.add(name)
            if id(room) in stack_ids:
                err("C1", f"Containment cycle at {name}")
                continue
            if not all(_finite_number(room.get(k)) for k in ("position_x", "position_y")) or not all(_finite_positive(room.get(k)) for k in ("width", "height")):
                err("C2", f"Invalid coordinates/dimensions for {name}")
                continue
            x, y = float(room["position_x"]), float(room["position_y"])
            w, h = float(room["width"]), float(room["height"])
            theta = room.get("orientation", 0)
            if not _finite_number(theta) or abs((float(theta) % 90)) > 1e-7 and abs((float(theta) % 90) - 90) > 1e-7:
                err("C1", f"Unsupported orientation for {name}: {theta}")
            if parent is None:
                if isinstance(global_space, dict) and _finite_positive(global_space.get("width")) and _finite_positive(global_space.get("height")):
                    if x < -OVERLAP_TOL or y < -OVERLAP_TOL or x+w > float(global_space["width"]) + OVERLAP_TOL or y+h > float(global_space["height"]) + OVERLAP_TOL:
                        err("C2", f"Top-level region {name} outside global bounds")
            elif x < -OVERLAP_TOL or y < -OVERLAP_TOL or x+w > float(parent["width"]) + OVERLAP_TOL or y+h > float(parent["height"]) + OVERLAP_TOL:
                err("C2", f"Nested region {name} outside its parent {parent['name']}")
            xy = (origin[0] + x, origin[1] + y)
            r = {"name":name,"x":xy[0],"y":xy[1],"w":w,"h":h,"ancestors":ancestors,"parent":parent["name"] if parent else None}
            indexed[name]=r
            siblings_by_parent.setdefault(path, []).append(r)
            for obj in room.get("objects") or []:
                if not isinstance(obj, dict):
                    err("C5", f"Invalid object for {name}")
                    continue
                oid = obj.get("object_id")
                if not isinstance(oid, str) or not oid.strip() or oid in seen_names or oid in seen_objects:
                    err("C5", f"Invalid/duplicate object identifier {oid!r} in {name}")
                else:
                    seen_objects.add(oid)
                if not _finite_positive(obj.get("width")) or not _finite_positive(obj.get("height")):
                    err("C5", f"Invalid footprint dimensions for object {oid}")
            nested = room.get("nested_rooms") or []
            if not isinstance(nested,list):
                err("C1", f"nested_rooms must be a list for {name}")
            else:
                walk(nested, room, f"{path}/{name}", ancestors | frozenset((name,)), xy, stack_ids | frozenset((id(room),)))

    walk(rooms, None, "root", frozenset(), (0.,0.), frozenset())
    for parent, group in siblings_by_parent.items():
        for i, a in enumerate(group):
            for b in group[i+1:]:
                ox = min(a["x"]+a["w"], b["x"]+b["w"]) - max(a["x"], b["x"])
                oy = min(a["y"]+a["h"], b["y"]+b["h"]) - max(a["y"], b["y"])
                if ox > OVERLAP_TOL and oy > OVERLAP_TOL:
                    err("C3", f"Overlapping sibling regions {a['name']} and {b['name']} ({ox:.3f} x {oy:.3f} m)")

    # C1: placement dependencies are a directed acyclic graph. This is separate
    # from containment: a placement relation may reference a different room.
    dependencies = {}
    def collect_deps(rr: list):
        for r in rr:
            if not isinstance(r, dict):
                continue
            rel = r.get("spatial_relation")
            if isinstance(rel, dict) and rel.get("reference_room"):
                dependencies[r.get("name")] = rel["reference_room"]
            collect_deps(r.get("nested_rooms") or [])
    collect_deps(rooms)
    for n in dependencies:
        visiting, current = set(), n
        while current in dependencies:
            if current in visiting:
                err("C1", f"Cyclic spatial placement dependency involving {current}")
                break
            visiting.add(current)
            current = dependencies[current]

    for p in pending:
        if not isinstance(p,dict):
            err("C5", "Pending room must be a dictionary")
            continue
        name = p.get("name")
        if not name or name in seen_names:
            err("C5", f"Pending region duplicates a placed region or lacks a name: {name}")
        # A pending entity is allowed to have one or both missing dimensions.
        for dim in ("width", "height"):
            if p.get(dim) is not None and not _finite_positive(p[dim]):
                err("C2", f"Invalid {dim} in pending region {name}")

    blocked = set()
    for b in m.get("blocked_connections") or []:
        if isinstance(b,dict):
            blocked.add(frozenset((b.get("room_a"),b.get("room_b"))))
    for c in connections:
        if not isinstance(c,dict):
            err("C4", "Malformed traversal relation")
            continue
        a, b = c.get("origin_room"), c.get("destination_room")
        if not a or not b or a == b or a not in indexed or b not in indexed:
            err("C4", f"Connection endpoints must be distinct placed regions: {a}, {b}")
            continue
        if frozenset((a,b)) in blocked:
            err("C4", f"Connection {a}-{b} is explicitly blocked")
        if not _finite_positive(c.get("width")):
            err("C4", f"Connection {a}-{b} width must be positive")
            continue
        ra, rb = indexed[a],indexed[b]
        # A nested region / parent connection is deliberately explicit in the model.
        if a in rb["ancestors"] or b in ra["ancestors"]:
            continue
        wall = c.get("wall_position")
        if wall in ("east","west"):
            parallel_gap = abs((ra["x"] + ra["w"] - rb["x"]) if wall=="east" else (rb["x"] + rb["w"] - ra["x"]))
            lo, hi = max(ra["y"],rb["y"]), min(ra["y"]+ra["h"],rb["y"]+rb["h"])
            start_axis = ra["y"]
        elif wall in ("north","south"):
            parallel_gap = abs((ra["y"] + ra["h"] - rb["y"]) if wall=="north" else (rb["y"] + rb["h"] - ra["y"]))
            lo, hi = max(ra["x"],rb["x"]), min(ra["x"]+ra["w"],rb["x"]+rb["w"])
            start_axis = ra["x"]
        else:
            err("C4", f"Invalid wall orientation on connection {a}-{b}")
            continue
        if parallel_gap > CONNECTION_TOL or hi-lo <= CONNECTION_TOL:
            err("C4", f"Connection {a}-{b} lacks an adjacent shared wall")
            continue
        off = c.get("wall_offset")
        # The backend may leave offset unspecified for manually declared links.
        if off is not None:
            if not _finite_number(off):
                err("C4", f"Invalid wall offset for {a}-{b}")
            else:
                # Current backend's auto doors use wall_offset as the CENTER of the passage.
                center = start_axis + float(off)
                width = float(c["width"])
                if center-width/2 < lo-CONNECTION_TOL or center+width/2 > hi+CONNECTION_TOL:
                    err("C4", f"Passage {a}-{b} falls outside shared wall segment")

    issues.extend(ValidationIssue(e.code, e.detail) for e in validate_objects(m))
    issues.extend(ValidationIssue(e.code, e.detail) for e in validate_clearances(m))
    return issues


def apply_guard(previous_map: dict | None, candidate_map: dict | None, raw_candidate: dict | None = None, forced_errors: list[dict] | None = None, authorization: dict | None = None, instruction: str = "", move_intents: list | None = None, response: str = "") -> dict[str, Any]:
    """Atomic commit decision, returning all evidence needed for paired B0/B1 replay."""
    before = deepcopy(previous_map or {})
    after = deepcopy(candidate_map or {})
    issues = validate_map(after)
    from services.knowledge_preserving_edits import check_object_completion_scope
    for code, detail in check_object_completion_scope(instruction, before, after):
        issues.append(ValidationIssue(code, detail))
    from services.knowledge_scope_guard import check_connection_scope
    for code, detail in check_connection_scope(instruction, before, after):
        issues.append(ValidationIssue(code, detail))
    from services.local_edit_contract import check_local_edit
    for code, detail in check_local_edit(instruction, after):
        issues.append(ValidationIssue(code, detail))
    from services.explicit_object_integrity import guard_explicit_object
    for code, detail in guard_explicit_object(instruction, after):
        issues.append(ValidationIssue(code, detail))
    # Check verifiable requested changes independently of geometric validity.
    for code,detail in inspect_intent(instruction, before, after,
                                      move_intents=move_intents, response=response):
        issues.append(ValidationIssue(code, detail))
    if authorization is not None:
        issues.extend(ValidationIssue(e.code, e.detail) for e in validate_scope_fase11(before, after, authorization))
    # Detect explicit passage requests silently discarded by the geometry
    # backend. A structurally valid resulting map is NOT sufficient evidence
    # that the user's requested edit was actually applied.
    def pairs(m: dict) -> set[frozenset]:
        return {frozenset((c.get("origin_room"), c.get("destination_room"))) for c in (m.get("connections") or []) if isinstance(c,dict)}
    if isinstance(raw_candidate, dict):
        new_requests = pairs(raw_candidate) - pairs(before)
        lost_requests = new_requests - pairs(after)
        for pair in lost_requests:
            issues.append(ValidationIssue("C4", f"Explicitly proposed connection was discarded by geometry processing: {sorted(str(p) for p in pair)}"))
    for e in (forced_errors or []):
        issues.append(ValidationIssue(e["code"], e["detail"]))
    from services.connection_integrity import improve_door_issue
    issues = improve_door_issue(issues, instruction, before, after)
    if issues:
        decision = "reject"
        committed = before
    else:
        pending_changed = before.get("pending_rooms",[]) != after.get("pending_rooms",[]) or before.get("pending_connections",[]) != after.get("pending_connections",[])
        decision = "defer" if pending_changed and _geometry_unchanged(before,after) else "accept"
        committed = after
    return {
        "decision": decision,
        "committed_map": committed,
        "validation_errors": [x.as_dict() for x in issues],
        "candidate_map": after,
        "raw_llm_candidate": deepcopy(raw_candidate),
    }


def reconcile_state(state: dict) -> dict:
    """LangGraph last node: validate candidate and replace any invalid state atomically."""
    clamps = state.get("clamped_move_rooms") or []
    forced = [{"code":"C2", "detail":f"Requested coordinates for {name} were clamped; rejecting rather than silently changing the request"} for name in clamps]
    # NAREL_PHASE2_RECOVERY_20261204: reject unsupported compound move edits.
    forced.extend(state.get("candidate_forced_errors") or [])
    result = apply_guard(state.get("pre_turn_map"), state.get("semantic_map"), state.get("raw_llm_candidate"), forced_errors=forced, authorization=state.get("edit_authorization"), instruction=state.get("user_input", ""), move_intents=state.get("move_intents"), response=state.get("agent_response", ""))
    # A missing-data-only request is deferred, not treated as an inconsistent edit.
    if (result["decision"] == "reject"
            and len(result["validation_errors"]) == 1
            and result["validation_errors"][0].get("code") == "P23_CLARIFY"
            and result["candidate_map"] == (state.get("pre_turn_map") or {})):
        result["decision"] = "defer"
        result["committed_map"] = deepcopy(state.get("pre_turn_map") or {})
        result["validation_errors"] = [{"code": "P27_CLARIFICATION",
                                        "detail": "Requested objects need additional dimensions; no object was committed"}]
    # is not an accepted map edit. Keep the last accepted map intact.
    from services.correction_recovery import is_missing_data_response
    if (result["decision"] == "accept" and
            is_missing_data_response(state.get("user_input", ""),
                                     state.get("agent_response", ""),
                                     state.get("pre_turn_map"),
                                     result["committed_map"])):
        result["decision"] = "defer"
        result["committed_map"] = deepcopy(state.get("pre_turn_map") or {})
        result["validation_errors"] = [{"code":"P24_CLARIFICATION",
                                        "detail":"The requested operation was not executed; more information is required"}]
    from services.semantic_outcomes import assess_turn
    result, phase25_outcome, phase25_response = assess_turn(state, result)
    decision = result["decision"]
    # Don't let an invalid new proposal silently become the active spatial map.
    rejected = result["candidate_map"] if decision == "reject" else None
    response = state.get("agent_response") or ""
    if decision == "reject":
        errors = "; ".join(f"{e['code']}: {e['detail']}" for e in result["validation_errors"])
        response = f"No se ha aplicado la propuesta: {errors}. El mapa aceptado permanece intacto. Corrige la propuesta si deseas continuar."
    elif decision == "defer":
        if any(e.get("code") == "P24_CLARIFICATION" for e in result["validation_errors"]):
            response += " [No se ha aplicado ningún cambio; falta información para completar la instrucción.]"
        else:
            # pending items are part of M_t; accepted geometry is unchanged.
            response += " [Actualización pendiente de aclaración; geometría aceptada preservada.]"
    if phase25_response is not None:
        response = phase25_response
    history = list(state.get("messages") or [])
    if history and history[-1].get("role") == "assistant":
        history[-1] = {"role":"assistant","content":response}
    return {**state,
            # A rejected candidate is not an active overlap in the accepted map.
            "overlapping_rooms": [] if decision == "reject" else state.get("overlapping_rooms", []),
            "conflict_rooms": [] if decision == "reject" else state.get("conflict_rooms", []),
            "semantic_map":result["committed_map"],
            "agent_response":response,
            "messages":history,
            "semantic_outcome": phase25_outcome,
            "commit_decision":decision,
            "validation_errors":result["validation_errors"],
            "last_candidate_map":result["candidate_map"],
            "last_pre_turn_map": deepcopy(state.get("pre_turn_map")),
            "last_raw_llm_candidate":result["raw_llm_candidate"],
            "rejected_candidate":rejected}
