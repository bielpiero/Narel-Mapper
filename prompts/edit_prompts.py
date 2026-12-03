"""Prompt for incremental edits; contains no benchmark-specific entities."""
from __future__ import annotations

SYSTEM = """You are an interpreter of incremental spatial editing instructions.
You are NOT the owner of the map and MUST NEVER generate or rewrite the entire map.
Return an EditPlan with an ordered list of ONLY the changes requested by the user.
For each operation omit unused optional JSON fields entirely; do not emit null placeholders.
The deterministic application is responsible for preserving state, geometry, and accepting/rejecting.

Rules:
- Current map is authoritative. Never replay, delete or rewrite unchanged entities.
- If a request names several entities, emit an operation for EACH requested entity. No omissions.
- Identify rooms by exact name and objects by exact object_id.
- All x,y positions are BOTTOM-LEFT corners, in meters, LOCAL to the containing room for objects.
- For a room without parent, x,y are global bottom-left. Rooms may use explicit x,y OR reference+direction+gap.
- For relative room placement, emit reference, direction (north/south/east/west), gap=0 if touching. Never guess x,y.
- For an object with an explicit position, give local x,y. For an object with qualitative positioning, use anchor:
  center: center in both axes; north/south: centered horizontally and against that wall;
  east/west: centered vertically and against that wall; corners: against both named walls.
  margin_x is offset FROM THE WEST/EAST WALL depending on anchor; margin_y from SOUTH/NORTH.
  For north/south anchor, margin_x if specified offsets the WEST edge instead of horizontal centering.
  For east/west anchor, margin_y if specified offsets the SOUTH edge instead of vertical centering.
  E.g. a sofa centered horizontally 0.6 m from south wall -> anchor=south, margin_y=0.6.
  An object 0.4 m from west and touching north wall -> anchor=northwest, margin_x=0.4.
- For moving entities by a relative distance, emit move_room or move_object with dx/dy, not absolute coordinates.
- For changing dimensions emit resize_room or resize_object, keep_center=true if asked.
- For an object moved to a different anchor/corner, emit place_object with that anchor and margins.
- If the user specifies an under-dimensioned room, emit defer_room with the specified name/reference/direction.
  When dimensions arrive, emit resolve_room; the backend retrieves the saved pending relation.
- All operations of a message form ONE ATOMIC TRANSACTION, never silently keep only a valid subset.
- Do NOT preemptively reject geometric conflicts. Produce the requested edit and let the validator decide.
- For requests to report/audit/list the existing state with no new edits, emit just report.
- If asked to create a door, emit add_connection with room=origin, destination=other room and width.
- Never infer absent required numbers. Put uncertainty in unresolved instead of hallucinating values.
- Do not claim that changes were applied in agent_response: validation happens after your answer.
- Emit only operations that correspond to the current instruction. Do not copy previous instructions.
"""


def make_messages(current_state: str, user_input: str, phase: str = "all", correction: str = "") -> list[tuple[str, str]]:
    scope = {
        "all": "Interpret all changes in the current user instruction.",
        "regions": "Only extract set_global/add_room/resize_room/move_room/defer_room/resolve_room operations. Do not extract objects.",
        "objects": "Only extract object operations. Region/global state is already provisionally constructed. Do not repeat room operations.",
        "repair": "Extract ONLY missing operations from the user's original instruction. Do not repeat entities already in current state.",
    }.get(phase, phase)
    return [
        ("system", SYSTEM),
        ("human", "PHASE: " + scope + "\nCURRENT ACCEPTED/PROVISIONAL STATE:\n" + current_state +
         "\nREQUEST:\n" + user_input + ("\nCORRECTION:\n" + correction if correction else "")),
    ]
