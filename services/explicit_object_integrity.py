"""Deterministic integrity handling for fully specified local object additions.

This module does not call an LLM. It reconciles a narrowly grounded, explicit
object placement against the last committed map while preserving unaffected
room metadata. All resulting geometry still passes through the normal guard.
"""
from __future__ import annotations

from copy import deepcopy
import re
import unicodedata
from typing import Any

_NUMBER = r"-?\d+(?:[.,]\d+)?"
_OBJECT = re.compile(
    r"\b(?:coloca|añade|anade|agrega|pon|crea)\s+(?:una?\s+)?"
    r"(?P<class>mesa|silla|sof[aá]|armario|estanter[ií]a)\b",
    re.IGNORECASE,
)
_FOOTPRINT = re.compile(
    rf"\b(?:rectangular\s+)?de\s+(?P<w>{_NUMBER})\s*(?:por|x|×)\s*"
    rf"(?P<h>{_NUMBER})\s*metros?\b", re.IGNORECASE,
)
_LOCAL = re.compile(
    rf"\ben\s+posici[oó]n\s+local\s*\(\s*(?P<x>{_NUMBER})\s*,\s*(?P<y>{_NUMBER})\s*\)",
    re.IGNORECASE,
)
_CONTAINER = re.compile(r"\bdentro\s+de\s+(?:la|el)\s+(?P<room>.+?)\s*,\s*en\s+posici[oó]n\s+local\b", re.IGNORECASE)


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    return "".join(c for c in value if not unicodedata.combining(c)).strip()


def _number(value: str) -> float:
    return float(value.replace(",", "."))


def parse_explicit_object(instruction: str) -> dict[str, Any] | None:
    """Recognize only single, unambiguous Spanish local-position requests."""
    if not isinstance(instruction, str):
        return None
    object_match = _OBJECT.search(instruction)
    footprint = _FOOTPRINT.search(instruction)
    local = _LOCAL.search(instruction)
    container = _CONTAINER.search(instruction)
    if not all((object_match, footprint, local, container)):
        return None
    if len(_OBJECT.findall(instruction)) != 1:
        return None
    cls = _normalize(object_match.group("class"))
    width, height = _number(footprint.group("w")), _number(footprint.group("h"))
    x, y = _number(local.group("x")), _number(local.group("y"))
    if width <= 0 or height <= 0 or x < 0 or y < 0:
        return None
    return {"object_class": cls, "width": width, "height": height,
            "position_x": x, "position_y": y, "room": _normalize(container.group("room"))}


def _walk_rooms(rooms: list[dict]):
    for room in rooms or []:
        if isinstance(room, dict):
            yield room
            yield from _walk_rooms(room.get("nested_rooms") or [])


def repair_explicit_object(previous_map: dict, candidate_map: dict, instruction: str) -> tuple[dict, dict]:
    """Use full explicit coordinates if the LLM omitted the object.

    Never silently replace an incompatible object. If a target is ambiguous,
    missing or out of bounds, leave the candidate unchanged for normal guard
    checks and record a diagnostic status.
    """
    candidate = deepcopy(candidate_map or {})
    spec = parse_explicit_object(instruction)
    if spec is None:
        return candidate, {"status": "not_applicable"}
    matches = [r for r in _walk_rooms(candidate.get("rooms") or [])
               if _normalize(str(r.get("name", ""))) == spec["room"]]
    if len(matches) != 1:
        return candidate, {"status": "unresolved_room", "room": spec["room"]}
    room = matches[0]
    if (spec["position_x"] + spec["width"] > float(room.get("width") or 0) + 1e-8
            or spec["position_y"] + spec["height"] > float(room.get("height") or 0) + 1e-8):
        return candidate, {"status": "outside_room", "room": spec["room"]}
    existing = room.setdefault("objects", [])
    matching = [o for o in existing if
                _normalize(str(o.get("object_class", ""))) == spec["object_class"]
                and all(abs(float(o.get(k) or 0) - spec[k]) <= 1e-8
                        for k in ("width", "height", "position_x", "position_y"))]
    if matching:
        return candidate, {"status": "already_present", "object_id": matching[0].get("object_id")}
    previous_room_matches = [r for r in _walk_rooms((previous_map or {}).get("rooms") or [])
                             if _normalize(str(r.get("name", ""))) == spec["room"]]
    previous_objects = previous_room_matches[0].get("objects") or [] if len(previous_room_matches) == 1 else []
    previous_matching = [o for o in previous_objects if
                         _normalize(str(o.get("object_class", ""))) == spec["object_class"]
                         and all(abs(float(o.get(k) or 0) - spec[k]) <= 1e-8
                                 for k in ("width", "height", "position_x", "position_y"))]
    if previous_matching:
        return candidate, {"status": "missing_previous_object", "object_id": previous_matching[0].get("object_id")}
    all_ids = {str(r.get("name")) for r in _walk_rooms(candidate.get("rooms") or [])}
    all_ids.update(str(o.get("object_id")) for r in _walk_rooms(candidate.get("rooms") or []) for o in r.get("objects") or [])
    ordinal = 1
    while f'{spec["object_class"]}_{ordinal}' in all_ids:
        ordinal += 1
    obj = {"object_id": f'{spec["object_class"]}_{ordinal}', "object_class": spec["object_class"],
           "navigable": False, "position_x": spec["position_x"], "position_y": spec["position_y"],
           "width": spec["width"], "height": spec["height"], "shape": "rectangle", "orientation": 0.0}
    existing.append(obj)
    return candidate, {"status": "applied", "object_id": obj["object_id"], "room": room["name"]}


def preserve_unrelated_relations(previous_map: dict, candidate_map: dict, instruction: str) -> dict:
    """Retain established relations for rooms untouched by the current request.

    A relation is restored only if room geometry and parent are unchanged and
    the instruction does not mention that room by name. Explicit edits to the
    room or to its spatial relationship are never overridden.
    """
    candidate = deepcopy(candidate_map or {})
    previous = {str(r.get("name")): r for r in _walk_rooms((previous_map or {}).get("rooms") or [])}
    normalized_instruction = _normalize(instruction or "")
    for room in _walk_rooms(candidate.get("rooms") or []):
        before = previous.get(str(room.get("name")))
        if before is None or before.get("spatial_relation") is None:
            continue
        if room.get("spatial_relation") is not None:
            continue
        if _normalize(str(room.get("name"))) in normalized_instruction:
            continue
        keys = ("parent", "position_x", "position_y", "width", "height", "orientation")
        if any(before.get(k) != room.get(k) for k in keys):
            continue
        room["spatial_relation"] = deepcopy(before["spatial_relation"])
    return candidate


def guard_explicit_object(instruction: str, candidate_map: dict) -> list[tuple[str, str]]:
    """Fail closed when a fully grounded add-object instruction is not reflected in the map."""
    spec = parse_explicit_object(instruction)
    if spec is None:
        return []
    rooms = [r for r in _walk_rooms((candidate_map or {}).get("rooms") or [])
             if _normalize(str(r.get("name", ""))) == spec["room"]]
    if len(rooms) != 1:
        return [("OBJECT_FULFILLMENT", "Explicit object target room not found uniquely")]
    for o in rooms[0].get("objects") or []:
        if _normalize(str(o.get("object_class", ""))) != spec["object_class"]:
            continue
        try:
            if all(abs(float(o.get(k) or 0) - spec[k]) <= 1e-8
                   for k in ("width", "height", "position_x", "position_y")):
                return []
        except (TypeError, ValueError):
            continue
    return [("OBJECT_FULFILLMENT", "Explicit object dimensions/coordinates missing from candidate")]
