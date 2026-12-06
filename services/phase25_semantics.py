"""Conservative, evidence-based semantic postconditions for legacy map commits.

This component neither calls the LLM nor changes geometry. It only classifies
small, explicitly recognizable requests using the authoritative accepted map.
Unsupported natural-language requests remain *unverified*, not proven correct.
"""
from __future__ import annotations

from copy import deepcopy
import re
import unicodedata
from typing import Any

TOL = 1e-5


def normalize(value: object) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(c for c in value if not unicodedata.combining(c)).casefold()


def _rooms(data: dict) -> dict[str, dict]:
    result = {}
    def walk(children, parent=None):
        for room in children or []:
            if isinstance(room, dict) and isinstance(room.get("name"), str):
                result[normalize(room["name"])] = {"room": room, "parent": parent}
                walk(room.get("nested_rooms") or [], room["name"])
    walk((data or {}).get("rooms") or [])
    return result


def _mentioned_rooms(sentence: str, data: dict) -> list[str]:
    s = normalize(sentence)
    mentioned = []
    for key in _rooms(data):
        if re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", s):
            mentioned.append(key)
    return mentioned


def _pairs(data: dict) -> set[frozenset[str]]:
    return {frozenset((normalize(c.get("origin_room")), normalize(c.get("destination_room"))))
            for c in (data or {}).get("connections") or []
            if isinstance(c, dict) and c.get("origin_room") and c.get("destination_room")}


def _shared_wall(a: dict, b: dict) -> bool:
    """For top-level axis-aligned rooms, share a positive-length wall segment."""
    try:
        ax, ay, aw, ah = (float(a[k]) for k in ("position_x", "position_y", "width", "height"))
        bx, by, bw, bh = (float(b[k]) for k in ("position_x", "position_y", "width", "height"))
    except (KeyError, ValueError, TypeError):
        return False
    y_intersection = min(ay + ah, by + bh) - max(ay, by)
    x_intersection = min(ax + aw, bx + bw) - max(ax, bx)
    return ((abs(ax + aw - bx) <= TOL or abs(bx + bw - ax) <= TOL) and y_intersection > TOL or
            (abs(ay + ah - by) <= TOL or abs(by + bh - ay) <= TOL) and x_intersection > TOL)


def _explicit_door(sentence: str, accepted: dict) -> tuple[str, str] | None:
    s = normalize(sentence)
    if not re.search(r"\b(puerta|door|conexion|connection)\b", s):
        return None
    if not re.search(r"\b(entre|between)\b", s):
        return None
    if not re.search(r"\b(crea|anade|agrega|pon|create|add|connect|conecta)\b", s):
        return None
    names = _mentioned_rooms(sentence, accepted)
    if len(names) != 2:
        return None
    return (names[0], names[1])


def _already_east(sentence: str, accepted: dict) -> tuple[str, str] | None:
    s = normalize(sentence)
    if not re.search(r"\b(corrige|restaura|situa|coloca|ubica|restore|place|correct)\b", s):
        return None
    match = re.search(r"\b(inmediatamente\s+al\s+este|immediately\s+east\s+of)\b", s)
    if not match:
        return None
    names = _mentioned_rooms(sentence, accepted)
    if len(names) != 2:
        return None
    # Require explicit target / reference structure, not mere presence of two names.
    pattern = (r"\b(?:corrige|restaura|situa|coloca|ubica)\s+(?:la\s+|el\s+)?"
               r"([\w-]+).*?\b(?:al\s+este\s+de(?:l|\s+la)?|east\s+of)\s+(?:el\s+|la\s+)?([\w-]+)")
    m = re.search(pattern, s)
    if not m or m[1] not in names or m[2] not in names or m[1] == m[2]:
        return None
    return m[1], m[2]


def _east_is_satisfied(target: str, reference: str, accepted: dict) -> bool:
    rooms = _rooms(accepted)
    if target not in rooms or reference not in rooms:
        return False
    if rooms[target]["parent"] is not None or rooms[reference]["parent"] is not None:
        return False
    a, b = rooms[target]["room"], rooms[reference]["room"]
    try:
        tx, ty, tw, th = (float(a[k]) for k in ("position_x", "position_y", "width", "height"))
        rx, ry, rw, rh = (float(b[k]) for k in ("position_x", "position_y", "width", "height"))
    except (KeyError, ValueError, TypeError):
        return False
    return abs(tx - (rx + rw)) <= TOL and min(ty + th, ry + rh) - max(ty, ry) > TOL


def _last_door_request(history: list, current: str, accepted: dict) -> tuple[str, str] | None:
    """Only the most recent preceding USER turn can resolve 'esa conexión'."""
    for item in reversed(history or []):
        if not isinstance(item, dict) or item.get("role") != "user":
            continue
        content = str(item.get("content") or "")
        if normalize(content) == normalize(current):
            continue
        return _explicit_door(content, accepted)
    return None


def _conditional_remove(sentence: str, history: list, accepted: dict) -> tuple[str, str] | None:
    s = normalize(sentence)
    if not re.search(r"\b(elimina|borra|quita|remove|delete)\b", s):
        return None
    if not re.search(r"\b(si\s+existe|if\s+it\s+exists)\b", s):
        return None
    if not re.search(r"\b(conexion|puerta|connection|door)\b", s):
        return None
    if not re.search(r"\b(esa|esta|that|this)\b", s):
        return None
    # Ambiguity is NOT resolved by searching all past turns.
    return _last_door_request(history, sentence, accepted)


def _metadata_issue(code: str, detail: str) -> dict[str, str]:
    return {"code": code, "detail": detail}


def assess_turn(state: dict, result: dict) -> tuple[dict, str, str | None]:
    """Return (copy of guarded result, semantic outcome, factual response override).

    Never accept an unsupported geometric change. Recognized already-satisfied
    requests may repair an invalid LLM candidate by retaining the accepted map.
    Result statuses do not imply independently established instruction fidelity.
    """
    result = deepcopy(result)
    before = deepcopy(state.get("pre_turn_map") or {})
    after = result.get("committed_map") or {}
    prompt = str(state.get("user_input") or "")
    s = normalize(prompt)
    history = state.get("messages") or []
    rooms = _rooms(before)
    if result.get("decision") not in {"accept", "defer", "reject"}:
        return result, "unknown", None

    door = _explicit_door(prompt, before)
    if door is not None:
        a, b = door
        if rooms[a]["parent"] is None and rooms[b]["parent"] is None:
            if not _shared_wall(rooms[a]["room"], rooms[b]["room"]):
                result["decision"] = "reject"
                result["committed_map"] = before
                result["validation_errors"] = [_metadata_issue(
                    "P25_NONADJACENT_DOOR", f"Rooms {rooms[a]['room']['name']} and {rooms[b]['room']['name']} do not share a wall")]
                return (result, "rejected",
                        f"No se puede crear una puerta entre '{rooms[a]['room']['name']}' y "
                        f"'{rooms[b]['room']['name']}': no comparten pared. "
                        "El mapa previamente aceptado permanece intacto.")

    conditional_pair = _conditional_remove(prompt, history, before)
    if conditional_pair is not None:
        a, b = conditional_pair
        if frozenset((a, b)) not in _pairs(before):
            result["decision"] = "accept"
            result["committed_map"] = before
            result["validation_errors"] = []
            n = len(rooms)
            links = len(_pairs(before))
            return (result, "already_satisfied",
                    f"La conexión entre '{rooms[a]['room']['name']}' y '{rooms[b]['room']['name']}' "
                    "no existe en el mapa aceptado; no se ha eliminado ninguna conexión. "
                    f"El mapa permanece con {n} regiones y {links} conexiones.")

    east_pair = _already_east(prompt, before)
    if east_pair is not None and _east_is_satisfied(*east_pair, before):
        a, b = east_pair
        result["decision"] = "accept"
        result["committed_map"] = before
        result["validation_errors"] = []
        return (result, "already_satisfied",
                f"'{rooms[a]['room']['name']}' ya está inmediatamente al este de "
                f"'{rooms[b]['room']['name']}', sin solapamiento. "
                "No se ha modificado la geometría ni el resto de entidades.")

    decision = result["decision"]
    if decision == "reject":
        return result, "rejected", None
    if decision == "defer":
        return result, "needs_clarification", None

    if before == after:
        # Explicit position restorations are already supported by Phase 2.4.
        r = normalize(state.get("agent_response") or "")
        if re.search(r"\b(ya se encuentra|no es necesario modificarla|already at|already in place)\b", r):
            return result, "already_satisfied", None
        if re.search(r"\b(muestra|describe|consulta|informa|show|report|describe|list)\b", s) and not re.search(
                r"\b(crea|anade|agrega|mueve|corrige|elimina|borra|coloca|create|add|move|delete)\b", s):
            return result, "report_only", None
        if re.search(r"\b(crea|anade|agrega|mueve|desplaza|corrige|elimina|borra|coloca|introduce|"
                     r"create|add|move|shift|remove|delete|place|insert|correct)\b", s):
            result["decision"] = "reject"
            result["committed_map"] = before
            result["validation_errors"] = [_metadata_issue("P25_NOOP", "A requested edit was accepted but no map change was committed")]
            return (result, "unfulfilled",
                    "No se ha aplicado la modificación solicitada y el estado del mapa "
                    "permanece intacto. Es necesario reformular la operación o aportar más información.")
        return result, "unchanged_unverified", None
    return result, "state_changed_unverified", None
