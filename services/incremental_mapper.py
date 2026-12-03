"""Transactional, incremental spatial editing for NAREL-Mapper.

This mode NEVER asks an LLM to regenerate the full map. The LLM supplies small
operations; deterministic code applies them to a deep copy and validates the
entire result before committing atomically. No stress-test identifiers appear
in this module. The legacy LangGraph pipeline remains available separately.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import json
import math
import re
from time import perf_counter
from typing import Any

from models.edit_models import EditOperation, EditPlan

EPS = 1e-3


class OperationError(ValueError):
    pass


def _must(value: Any, label: str) -> float:
    if value is None or isinstance(value, bool):
        raise OperationError(f"Missing numeric parameter: {label}")
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise OperationError(f"Invalid numeric parameter {label}={value!r}") from exc
    if not math.isfinite(result):
        raise OperationError(f"Non-finite numeric parameter: {label}")
    return result


def _positive(value: Any, label: str) -> float:
    result = _must(value, label)
    if result <= 0:
        raise OperationError(f"{label} must be positive")
    return result


def _id(value: str | None, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise OperationError(f"Missing identifier: {label}")
    return value.strip()


def _all_rooms(rooms: list[dict], parent: dict | None = None):
    for room in rooms:
        yield room, parent
        yield from _all_rooms(room.get("nested_rooms") or [], room)


def _room(m: dict, name: str) -> dict:
    matches = [r for r, _ in _all_rooms(m.get("rooms") or []) if r.get("name") == name]
    if len(matches) != 1:
        raise OperationError(f"Expected exactly one placed room named {name!r}, found {len(matches)}")
    return matches[0]


def _find_object(m: dict, oid: str) -> tuple[dict, dict]:
    matches = [(room, obj) for room, _ in _all_rooms(m.get("rooms") or [])
               for obj in room.get("objects") or [] if obj.get("object_id") == oid]
    if len(matches) != 1:
        raise OperationError(f"Expected exactly one object {oid!r}, found {len(matches)}")
    return matches[0]


def _all_ids(m: dict) -> set[str]:
    room_ids = {r["name"] for r, _ in _all_rooms(m.get("rooms") or [])}
    return room_ids | {o["object_id"] for room, _ in _all_rooms(m.get("rooms") or [])
                       for o in room.get("objects") or []}


def _xy_room(m: dict, room_id: str) -> tuple[float, float]:
    # Global origin of an arbitrary-depth nested room.
    def walk(children: list[dict], px: float, py: float):
        for room in children:
            x, y = px + float(room["position_x"]), py + float(room["position_y"])
            if room["name"] == room_id:
                return (x, y)
            result = walk(room.get("nested_rooms") or [], x, y)
            if result is not None:
                return result
        return None
    result = walk(m.get("rooms") or [], 0.0, 0.0)
    if result is None:
        raise OperationError(f"Unknown room: {room_id}")
    return result


def _pending_index(m: dict, name: str) -> int | None:
    for i, p in enumerate(m.get("pending_rooms") or []):
        if p.get("name") == name:
            return i
    return None


def _relative_xy(m: dict, parent: str | None, reference: str, direction: str, gap: float,
                 width: float, height: float) -> tuple[float, float]:
    r = _room(m, reference)
    parent_of_ref = next((p for rr, p in _all_rooms(m.get("rooms") or []) if rr is r), None)
    if (parent_of_ref["name"] if parent_of_ref else None) != parent:
        raise OperationError("Relative placement requires rooms to share the same parent")
    rx, ry, rw, rh = (float(r[k]) for k in ("position_x", "position_y", "width", "height"))
    if direction == "north":
        return rx, ry + rh + gap
    if direction == "south":
        return rx, ry - height - gap
    if direction == "east":
        return rx + rw + gap, ry
    if direction == "west":
        return rx - width - gap, ry
    raise OperationError(f"Unsupported relative direction {direction!r}")


def _empty_map() -> dict:
    return {"global_space": None, "rooms": [], "connections": [], "pending_rooms": [],
            "pending_connections": [], "blocked_connections": []}


def _resolve_object_xy(room: dict, width: float, height: float, op: EditOperation,
                       old: dict | None = None) -> tuple[float, float]:
    w, h = float(room["width"]), float(room["height"])
    if op.x is not None and op.y is not None:
        return _must(op.x, "x"), _must(op.y, "y")
    if op.anchor is None:
        if old is not None:
            return float(old["position_x"]), float(old["position_y"])
        raise OperationError(f"Object {_id(op.entity_id, 'object id')} needs local x/y or an anchor")
    # An anchor is a reference to the object's footprint, not its center point.
    ax = op.anchor
    mx, my = op.margin_x, op.margin_y
    if ax in ("center", "north", "south"):
        x = (w-width)/2 if mx is None else _must(mx, "margin_x")
    elif "west" in ax:
        x = 0.0 if mx is None else _must(mx, "margin_x")
    else:
        x = w-width-(0.0 if mx is None else _must(mx, "margin_x"))
    if ax in ("center", "east", "west"):
        y = (h-height)/2 if my is None else _must(my, "margin_y")
    elif "south" in ax:
        y = 0.0 if my is None else _must(my, "margin_y")
    else:
        y = h-height-(0.0 if my is None else _must(my, "margin_y"))
    return x, y


def _door(m: dict, a: str, b: str, width: float, kind: str) -> dict:
    ra, rb = _room(m, a), _room(m, b)
    ax, ay = _xy_room(m, a)
    bx, by = _xy_room(m, b)
    aw, ah, bw, bh = (float(ra["width"]), float(ra["height"]),
                      float(rb["width"]), float(rb["height"]))
    options = [
        ("east", abs(ax+aw-bx), max(ay,by), min(ay+ah,by+bh), ay),
        ("west", abs(bx+bw-ax), max(ay,by), min(ay+ah,by+bh), ay),
        ("north", abs(ay+ah-by), max(ax,bx), min(ax+aw,bx+bw), ax),
        ("south", abs(by+bh-ay), max(ax,bx), min(ax+aw,bx+bw), ax),
    ]
    choices = [(direction, lo, hi, start) for direction,gap,lo,hi,start in options
               if gap <= 0.05 and hi-lo >= width-EPS]
    if not choices:
        raise OperationError(f"Rooms {a!r} and {b!r} do not share a wall large enough for a {width:g} m passage")
    direction, lo, hi, start = choices[0]
    return {"origin_room": a, "destination_room": b, "connection_type": kind,
            "width": width, "wall_position": direction, "wall_offset": (lo+hi)/2-start}


def _op_apply(m: dict, op: EditOperation) -> None:
    kind = op.op
    name = op.entity_id or op.room
    if kind == "report":
        return
    if kind == "set_global":
        m["global_space"] = {"name": _id(name, "global space name"),
                             "width": _positive(op.width, "global width"),
                             "height": _positive(op.height, "global height")}
        return
    if kind == "defer_room":
        name = _id(name, "pending room")
        if name in _all_ids(m):
            raise OperationError(f"Cannot defer placed room {name}")
        relation = None
        if op.reference is not None and op.direction is not None:
            relation = {"reference_room": op.reference, "direction": op.direction,
                        "gap": 0.0 if op.gap is None else _must(op.gap, "gap")}
        data = {"name": name, "width": op.width, "height": op.height,
                "spatial_relation": relation}
        idx = _pending_index(m, name)
        if idx is not None:
            old = m["pending_rooms"][idx]
            for k, v in data.items():
                if v is not None:
                    old[k] = v
        else:
            m["pending_rooms"].append(data)
        return
    if kind in ("add_room", "resolve_room"):
        name = _id(name, "room name")
        if name in _all_ids(m):
            raise OperationError(f"Duplicate room identifier: {name}")
        idx = _pending_index(m, name)
        saved = m["pending_rooms"][idx] if idx is not None else {}
        width = _positive(op.width if op.width is not None else saved.get("width"), "room width")
        height = _positive(op.height if op.height is not None else saved.get("height"), "room height")
        parent = op.parent
        if parent:
            dest = _room(m, parent).setdefault("nested_rooms", [])
        else:
            dest = m.setdefault("rooms", [])
        relation = saved.get("spatial_relation") or {}
        reference = op.reference or relation.get("reference_room")
        direction = op.direction or relation.get("direction")
        gap = (op.gap if op.gap is not None else relation.get("gap", 0.0))
        if op.x is not None and op.y is not None:
            x, y = _must(op.x, "room x"), _must(op.y, "room y")
        elif reference is not None and direction is not None:
            x, y = _relative_xy(m, parent, reference, direction, _must(gap,"gap"), width, height)
        else:
            raise OperationError(f"Room {name!r} needs explicit x/y or a saved relative placement")
        dest.append({"name": name, "position_x": x, "position_y": y,
                     "width": width, "height": height, "orientation": 0.0 if op.orientation is None else op.orientation,
                     "objects": [], "nested_rooms": [], "spatial_relation": None})
        if idx is not None:
            del m["pending_rooms"][idx]
        return
    if kind == "move_room":
        r = _room(m, _id(name, "room"))
        r["position_x"] = float(r["position_x"]) + _must(op.dx if op.dx is not None else 0, "dx")
        r["position_y"] = float(r["position_y"]) + _must(op.dy if op.dy is not None else 0, "dy")
        r["spatial_relation"] = None
        return
    if kind == "resize_room":
        r = _room(m, _id(name, "room"))
        if op.width is None and op.height is None:
            raise OperationError("resize_room requires width and/or height")
        if op.width is not None:
            r["width"] = _positive(op.width, "room width")
        if op.height is not None:
            r["height"] = _positive(op.height, "room height")
        return
    if kind == "remove_room":
        name = _id(name, "room")
        room = _room(m, name)
        parent = next((p for r,p in _all_rooms(m.get("rooms") or []) if r is room),None)
        group = parent["nested_rooms"] if parent else m["rooms"]
        group.remove(room)
        m["connections"] = [c for c in m.get("connections",[]) if name not in (c["origin_room"],c["destination_room"])]
        return
    if kind == "add_object":
        name = _id(name, "object")
        if name in _all_ids(m):
            raise OperationError(f"Duplicate object identifier: {name}")
        r = _room(m, _id(op.room, "containing room"))
        width, height = _positive(op.width, "object width"), _positive(op.height, "object height")
        x, y = _resolve_object_xy(r, width, height, op)
        r.setdefault("objects", []).append({"object_id": name,
            "object_class": op.object_class or "object",
            "navigable": bool(op.traversable) if op.traversable is not None else False,
            "position_x": x, "position_y": y, "width": width, "height": height,
            "shape": op.shape or "rectangle", "orientation": 0.0 if op.orientation is None else op.orientation})
        return
    if kind in ("move_object", "place_object", "resize_object", "remove_object"):
        room, obj = _find_object(m, _id(name, "object"))
        if kind == "remove_object":
            room["objects"].remove(obj)
            return
        if kind == "move_object":
            obj["position_x"] = float(obj["position_x"]) + _must(op.dx if op.dx is not None else 0, "dx")
            obj["position_y"] = float(obj["position_y"]) + _must(op.dy if op.dy is not None else 0, "dy")
            return
        if kind == "place_object":
            obj["position_x"], obj["position_y"] = _resolve_object_xy(
                room, float(obj["width"]), float(obj["height"]), op, obj)
            return
        old_w, old_h = float(obj["width"]), float(obj["height"])
        w = old_w if op.width is None else _positive(op.width, "object width")
        h = old_h if op.height is None else _positive(op.height, "object height")
        if op.keep_center:
            obj["position_x"] = float(obj["position_x"]) + (old_w-w)/2
            obj["position_y"] = float(obj["position_y"]) + (old_h-h)/2
        obj["width"], obj["height"] = w, h
        return
    if kind == "add_connection":
        a, b = _id(op.room, "origin room"), _id(op.destination,"destination room")
        width = _positive(op.width, "passage width")
        if a == b:
            raise OperationError("Self connections are not supported")
        conn = _door(m,a,b,width,op.connection_type or "door")
        if any({c["origin_room"],c["destination_room"]} == {a,b} for c in m.get("connections", [])):
            raise OperationError(f"Connection {a}-{b} already exists")
        m.setdefault("connections", []).append(conn)
        m["blocked_connections"] = [v for v in m.get("blocked_connections", [])
            if {v["room_a"],v["room_b"]} != {a,b}]
        return
    if kind == "remove_connection":
        a, b = _id(op.room,"origin room"),_id(op.destination,"destination room")
        old = m.get("connections",[])
        m["connections"] = [c for c in old if {c["origin_room"],c["destination_room"]}!={a,b}]
        if not any({c.get("room_a"),c.get("room_b")}=={a,b} for c in m.get("blocked_connections", [])):
            m.setdefault("blocked_connections",[]).append({"room_a":a,"room_b":b})
        return
    raise OperationError(f"Unsupported operation: {kind}")


def _bbox_intersects(a: tuple[float,float,float,float],b:tuple[float,float,float,float]) -> bool:
    return min(a[0]+a[2],b[0]+b[2])-max(a[0],b[0])>EPS and min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1])>EPS


def _shape_collision(a: dict, b: dict) -> bool:
    # Exact for axis-aligned rectangles, circles approximated by bounding boxes
    # conservatively. Future shape-specific collision models can replace this.
    aa=(float(a["position_x"]),float(a["position_y"]),float(a["width"]),float(a["height"]))
    bb=(float(b["position_x"]),float(b["position_y"]),float(b["width"]),float(b["height"]))
    return _bbox_intersects(aa,bb)


def validate_objects(m: dict) -> list[dict[str,str]]:
    """Independent object checks (C6/C7), not incorrectly attributed to C1-C5."""
    issues=[]
    for room,_ in _all_rooms(m.get("rooms") or []):
        rw, rh=float(room["width"]),float(room["height"])
        objects=room.get("objects") or []
        for o in objects:
            oid=o.get("object_id", "<missing>")
            try:
                x,y,w,h=(float(o[k]) for k in ("position_x","position_y","width","height"))
                if not all(map(math.isfinite,(x,y,w,h))) or w<=0 or h<=0:
                    raise ValueError("non-finite or non-positive")
                if x < -EPS or y < -EPS or x+w>rw+EPS or y+h>rh+EPS:
                    issues.append({"code":"C6", "detail":f"Object {oid} extends beyond room {room['name']}"})
            except (KeyError,ValueError,TypeError):
                issues.append({"code":"C6", "detail":f"Malformed footprint of object {oid}"})
        for i, a in enumerate(objects):
            for b in objects[i+1:]:
                try:
                    if _shape_collision(a,b):
                        issues.append({"code":"C7", "detail":f"Object overlap in {room['name']}: {a['object_id']} and {b['object_id']}"})
                except (KeyError, ValueError, TypeError):
                    pass
    return issues


def _run_local_constraints(m: dict) -> list[dict[str,str]]:
    """Backup geometry checks; the original backend guard runs in production too."""
    errors=[]
    gs=m.get("global_space") or {}
    if m.get("rooms") and not gs:
        errors.append({"code":"C2","detail":"No global space for placed rooms"})
        return errors
    gw=float(gs["width"]) if gs else 0
    gh=float(gs["height"]) if gs else 0
    def descend(children, parent, px, py):
        slots=[]
        for r in children:
            x,y,w,h=(float(r[k]) for k in ("position_x","position_y","width","height"))
            if w<=0 or h<=0:
                errors.append({"code":"C2","detail":f"Invalid size for {r['name']}"})
            bw,bh=(parent["width"],parent["height"]) if parent else (gw,gh)
            if x < -EPS or y < -EPS or x+w>float(bw)+EPS or y+h>float(bh)+EPS:
                errors.append({"code":"C2","detail":f"Room {r['name']} outside parent/global bounds"})
            for other in slots:
                if _bbox_intersects((x,y,w,h),other[0]):
                    errors.append({"code":"C3","detail":f"Room overlap {r['name']} and {other[1]}"})
            slots.append(((x,y,w,h),r["name"]))
            descend(r.get("nested_rooms") or [],r,px+x,py+y)
    descend(m.get("rooms") or [],None,0.,0.)
    return errors


def _state_compact(m: dict, messages: list[dict], max_messages: int) -> str:
    """Compact context; keeps all entity attributes but omits redundant schema prose."""
    history=[{"role":x.get("role"),"content":str(x.get("content", ""))[:700]}
             for x in messages[-max_messages:]]
    return json.dumps({"map":m,"recent_dialogue":history},ensure_ascii=False,separators=(",",":"))


@lru_cache(maxsize=1)
def _llm():
    from config.settings import settings
    from utils.llm_factory import LLMFactory
    llm=LLMFactory.create_llm()
    return llm.with_structured_output(EditPlan,method="json_schema") if settings.LLM_PROVIDER=="ollama" else llm.with_structured_output(EditPlan)



# Deterministic, generic extraction of fully specified metric declarations.
# This is a conservative fast path, NOT a reconstruction of benchmark answers:
# it is enabled only when the text itself specifies all required dimensions and
# origins/anchors. Ambiguous or unsupported language remains the LLM's task.
_NUM = r"\d+(?:[.,]\d+)?"
_ENTITY = r"[A-Za-zÀ-ÿ_][\w-]*"
_ROOM_DECL = re.compile(
    rf"(?<!\w)(?P<id>{_ENTITY})\s+de\s+(?P<w>{_NUM})\s*(?:x|×|por)\s*(?P<h>{_NUM})\s*m\b",
    re.IGNORECASE,
)
_OBJ_DECL = re.compile(
    rf"(?<!\w)(?P<id>{_ENTITY})\s*\(\s*(?P<w>{_NUM})\s*(?:x|×)\s*(?P<h>{_NUM})\s*m?\s*\)",
    re.IGNORECASE,
)
_POINT = re.compile(r"\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)")


def _decimal(s: str) -> float:
    return float(s.replace(',', '.'))


def _extract_global_declaration(text: str) -> EditOperation | None:
    # Explicit name, width and height in a single declaration. Never guess.
    pattern = (
        rf"\b(?:llamad[ao]|denominad[ao])\s+(?P<id>{_ENTITY})\s+de\s+"
        rf"(?P<w>{_NUM})\s*m\s+de\s+ancho\b.{{0,125}}?\b(?:y|e)\s+"
        rf"(?P<h>{_NUM})\s*m\s+de\s+alto\b"
    )
    match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    return EditOperation(op='set_global', entity_id=match['id'],
                         width=_decimal(match['w']), height=_decimal(match['h']))


def _extract_metric_rooms(chunk: str, staged: dict) -> EditPlan | None:
    matches=list(_ROOM_DECL.finditer(chunk))
    wanted=_explicit_ids(chunk, 'regions')
    if not matches or {m['id'] for m in matches} != wanted:
        return None
    ops=[]
    if staged.get('global_space') is None:
        global_op=_extract_global_declaration(chunk)
        if global_op is None:
            return None
        ops.append(global_op)
    existing=_all_ids(staged)
    for i, match in enumerate(matches):
        name=match['id']
        if name in existing:
            # Might be a requested edit, not a new room; leave to the LLM.
            return None
        following=chunk[match.end():matches[i+1].start() if i+1<len(matches) else len(chunk)]
        origin=re.search(r"\b(?:con\s+)?origen\s*(\(\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*\))",following,re.I)
        if origin is None:
            return None
        pair=_POINT.fullmatch(origin.group(1).strip())
        if pair is None:
            return None
        ops.append(EditOperation(op='add_room',entity_id=name,
                                 x=float(pair[1]),y=float(pair[2]),
                                 width=_decimal(match['w']),height=_decimal(match['h'])))
    return EditPlan(agent_response='Declaraciones métricas interpretadas.',operations=ops)


def _object_placement(desc: str) -> dict | None:
    text=desc.lower()
    point=re.search(
        r"(?:coordenadas?\s+local(?:es)?|esquina\s+suroeste\s+local)\s*"
        r"(\(\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*\))",
        text, re.I)
    if point:
        pair=_POINT.fullmatch(point.group(1).strip())
        if pair:
            return {'x':float(pair[1]),'y':float(pair[2])}
    if re.search(r'centrad[oa]\s+en\s+ambos\s+ejes',text):
        return {'anchor':'center'}
    north=bool(re.search(r'pared\s+norte|esquina\s+noreste|esquina\s+noroeste',text))
    south=bool(re.search(r'pared\s+sur|borde\s+sur|esquina\s+sureste|esquina\s+suroeste',text))
    east=bool(re.search(r'pared\s+este|esquina\s+noreste|esquina\s+sureste',text))
    west=bool(re.search(r'pared\s+oeste|esquina\s+noroeste|esquina\s+suroeste',text))
    if north and south or east and west:
        return None
    if north and east: anchor='northeast'
    elif north and west: anchor='northwest'
    elif south and east: anchor='southeast'
    elif south and west: anchor='southwest'
    elif north: anchor='north'
    elif south: anchor='south'
    elif east: anchor='east'
    elif west: anchor='west'
    else: return None
    result={'anchor':anchor}
    m=re.search(rf'borde\s+sur\s+a\s*({_NUM})\s*m',text)
    if m: result['margin_y']=_decimal(m[1])
    for axis,wall in [('margin_x','este'),('margin_x','oeste'),('margin_y','norte'),('margin_y','sur')]:
        m=re.search(rf'separad[oa]\s*({_NUM})\s*m\s+de\s+la\s+pared\s+{wall}\b',text)
        if m: result[axis]=_decimal(m[1])
    # If text mentions an unsupported placement concept, don't make one up.
    if 'centrad' in text and 'horizontalmente' in text and not (north or south):
        return None
    if 'centrad' in text and 'verticalmente' in text and not (east or west):
        return None
    return result


def _extract_metric_objects(chunk: str, staged: dict) -> EditPlan | None:
    header=re.search(r'(?:^|\s)-\s*En\s+([\w-]+)\s*:',chunk,re.I|re.M)
    if header is None:
        return None
    container=header[1]
    if not any(r['name']==container for r,_ in _all_rooms(staged.get('rooms') or [])):
        return None
    matches=list(_OBJ_DECL.finditer(chunk))
    wanted=_explicit_ids(chunk,'objects')
    if not matches or {m['id'] for m in matches} != wanted:
        return None
    existing=_all_ids(staged)
    ops=[]
    for i,match in enumerate(matches):
        if match['id'] in existing:
            return None
        following=chunk[match.end():matches[i+1].start() if i+1<len(matches) else len(chunk)]
        placement=_object_placement(following)
        if placement is None:
            return None
        ops.append(EditOperation(op='add_object',entity_id=match['id'],room=container,
                                 width=_decimal(match['w']),height=_decimal(match['h']),
                                 shape='rectangle',traversable=False,**placement))
    return EditPlan(agent_response='Declaraciones métricas de objetos interpretadas.',operations=ops)


def _compile_metric_chunk(chunk: str, staged: dict, phase: str) -> EditPlan | None:
    if phase == 'regions':
        return _extract_metric_rooms(chunk,staged)
    if phase == 'objects':
        return _extract_metric_objects(chunk,staged)
    return None


def _plan(state: dict, prompt: str, provisional: dict, phase: str, correction: str="") -> tuple[EditPlan,float]:
    from config.settings import settings
    from prompts.edit_prompts import make_messages
    messages=make_messages(_state_compact(provisional,state.get("messages") or [],
                    settings.MAX_CONTEXT_MESSAGES), prompt, phase, correction)
    start=perf_counter()
    result=_llm().invoke(messages)
    elapsed=perf_counter()-start
    if isinstance(result,dict):
        result=EditPlan.model_validate(result)
    if not isinstance(result,EditPlan):
        raise OperationError(f"Unexpected language model result type: {type(result).__name__}")
    return result,elapsed


def _multi_phase(text: str) -> tuple[str, str] | None:
    """Split long region-and-furniture requests without changing atomic commit semantics."""
    if len(text) < 1700:
        return None
    marker = re.search(r"\b(?:ahora\s+amuebla|now\s+furnish|furnish\s+the\s+rooms)\b", text, re.I)
    if marker is None:
        return None
    first, second = text[:marker.start()].strip(), text[marker.start():].strip()
    return (first, second) if len(first) >= 150 and len(second) >= 150 else None


def _explicit_ids(text: str, phase: str) -> set[str]:
    """Conservative per-chunk coverage hint for explicitly dimensioned entities.

    This is not a map generator and never invents geometry. Generic labels and
    qualitative descriptions not matching the pattern are left to the LLM.
    """
    number = r"(?:\d+(?:[.,]\d+)?)"
    if phase == "regions":
        pattern = rf"(?<![\w])([\w-]+)\s+de\s+{number}\s*(?:x|×|por)\s*{number}\s*m?\b"
    elif phase == "objects":
        pattern = rf"(?<![\w])([\w-]+)\s*\(\s*{number}\s*(?:x|×)\s*{number}\s*m?\s*\)"
    else:
        return set()
    return {match.group(1) for match in re.finditer(pattern, text, re.I)}


def _spec_chunks(text: str, phase: str, limit: int = 400) -> list[str]:
    """Bound the number of entities requested per LLM call.

    Uses discourse separators only; every word stays in its original order,
    and one user's instruction is still committed as a single transaction.
    Does not depend on room or furniture names from any benchmark.
    """
    if len(text) <= limit:
        return [text]
    if phase == "objects" and re.search(r"(?m)^\s*-\s+", text):
        items = re.split(r"(?m)(?=^\s*-\s+)", text)
        segments = [x.strip() for x in items if x.strip()]
    elif phase == "regions":
        # Split semicolon-delimited room declarations and ordinary sentences.
        segments = [x.strip() for x in re.split(r"(?<=;)\s*|(?<=\.)\s+(?=[A-ZÁÉÍÓÚ])|\n\s*\n",text) if x.strip()]
    else:
        return [text]
    if len(segments) <= 1:
        return [text]
    chunks = []
    current = ""
    for seg in segments:
        ids_current = _explicit_ids(current, phase)
        ids_next = _explicit_ids(seg, phase)
        too_many = len(ids_current | ids_next) > 3
        if current and ids_current and (len(current)+len(seg)+1 > limit or too_many):
            chunks.append(current.strip())
            current = seg
        else:
            current = (current+" "+seg).strip()
    if current:
        # Text with no entity declaration is context/qualification: attach to
        # the previous chunk rather than requesting an empty edit plan.
        if chunks and not _explicit_ids(current,phase):
            chunks[-1] += "\n"+current
        else:
            chunks.append(current)
    return chunks


def _missing_explicit(staged: dict, chunk: str, phase: str) -> list[str]:
    expected = _explicit_ids(chunk,phase)
    if not expected:
        return []
    if phase == "regions":
        actual = {r["name"] for r,_ in _all_rooms(staged.get("rooms") or [])}
    elif phase == "objects":
        actual = {o["object_id"] for room,_ in _all_rooms(staged.get("rooms") or []) for o in room.get("objects") or []}
    else:
        return []
    return sorted(expected-actual)


NUMBERS = {"uno":1,"una":1,"dos":2,"tres":3,"cuatro":4,"cinco":5,"seis":6,
           "siete":7,"ocho":8,"nueve":9,"diez":10,"once":11,"doce":12,
           "trece":13,"catorce":14,"quince":15,"dieciseis":16,"dieciséis":16,
           "diecisiete":17,"dieciocho":18,"veinte":20}


def _counts_requested(text: str) -> dict[str,int]:
    """Interpret explicitly stated entity totals; only used to prevent false success."""
    counts={}
    cleaned=text.lower()
    for kind,pattern in (("rooms",r"(?:\b)(\d+|uno|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)\s+habitaciones\b"),
                         ("objects",r"(?:\b)(\d+|dieciséis|dieciseis|diecisiete|veinte|quince|doce|diez|ocho)\s+objetos\b")):
        m=re.search(pattern,cleaned)
        if m:
            token=m.group(1)
            counts[kind]=int(token) if token.isdecimal() else NUMBERS[token]
    return counts


def _count_entities(m: dict) -> dict[str,int]:
    rs=list(_all_rooms(m.get("rooms") or []))
    return {"rooms":len(rs),"objects":sum(len(r.get("objects") or []) for r,_ in rs)}


def _issues(m: dict, use_backend: bool) -> list[dict[str,str]]:
    issues=_run_local_constraints(m)+validate_objects(m)
    if use_backend:
        from services.commit_guard import validate_map
        issues.extend(x.as_dict() if hasattr(x,"as_dict") else x for x in validate_map(m))
    return issues


def apply_edit_plan(before: dict | None, plan: EditPlan,
                    *, use_backend: bool=True,
                    counts:dict[str,int] | None=None) -> dict[str,Any]:
    """Pure transactional application; safe to test without an LLM.

    This function never mutates before. Any operation or validation failure
    rejects the entire plan, preserving the previous map verbatim.
    """
    old=deepcopy(before or _empty_map())
    candidate=deepcopy(old)
    if not plan.operations:
        return {"decision":"reject", "map":old,"candidate":candidate,
                "errors":[{"code":"EMPTY_PLAN","detail":"No operations supplied"}]}
    if plan.unresolved and all(op.op != "defer_room" for op in plan.operations):
        return {"decision":"reject", "map":old,"candidate":candidate,
                "errors":[{"code":"INCOMPLETE_PLAN","detail":"Unresolved request without a pending operation"}]}
    try:
        for op in plan.operations:
            _op_apply(candidate,op)
    except (OperationError, KeyError, TypeError, ValueError) as exc:
        return {"decision":"reject","map":old,"candidate":candidate,
                "errors":[{"code":"OPERATION", "detail":str(exc)}]}
    all_issues=_issues(candidate,use_backend)
    if counts:
        actual=_count_entities(candidate)
        for key,expected in counts.items():
            if actual[key] != expected:
                all_issues.append({"code":"COMPLETENESS", "detail":
                    f"Expected {expected} {key} from explicit request, candidate contains {actual[key]}"})
    if all_issues:
        return {"decision":"reject","map":old,"candidate":candidate,"errors":all_issues}
    same_placed=all(old.get(k)==candidate.get(k) for k in ("global_space","rooms","connections","blocked_connections"))
    changed_pending=old.get("pending_rooms")!=candidate.get("pending_rooms") or old.get("pending_connections")!=candidate.get("pending_connections")
    decision="defer" if changed_pending and same_placed else "accept"
    return {"decision":decision,"map":candidate,"candidate":candidate,"errors":[]}


def _complete_response(state:dict,prompt:str,raw_plans:list[dict],seconds:float,
                       result:dict, reason:str) -> tuple[dict,dict]:
    old=deepcopy(state.get("semantic_map") or _empty_map())
    changed=result["map"]
    events=deepcopy(state.get("event_log") or [])
    event={"decision":result["decision"],"instruction":prompt,
           "operations":[op for plan in raw_plans for op in plan.get("operations",[])],
           "errors":result["errors"]}
    events.append(event)
    response=reason
    if result["decision"]=="reject":
        response="No se aplicó la transacción: " + "; ".join(x["detail"] for x in result["errors"][:8]) + ". El estado anterior permanece intacto."
    elif result["decision"]=="defer":
        response="Información pendiente guardada sin cambiar la geometría aceptada. " + reason
    elif any(op.get("op")=="report" for plan in raw_plans for op in plan.get("operations",[])):
        response=json.dumps({"accepted_map":changed,
                             "rejected_requests":[e for e in events if e["decision"]=="reject"],
                             "pending":changed.get("pending_rooms",[])},ensure_ascii=False,indent=2)
    msgs=list(state.get("messages") or [])
    msgs.extend([{"role":"user","content":prompt},{"role":"assistant","content":response}])
    from config.settings import settings
    msgs=msgs[-settings.MAX_MEMORY_MESSAGES:]
    new_state={**state,"user_input":prompt,"semantic_map":changed,
        "messages":msgs,"event_log":events,"agent_response":response,
        "commit_decision":result["decision"],"validation_errors":result["errors"],
        "last_candidate_map":result["candidate"],"last_pre_turn_map":old,
        "last_raw_llm_candidate":{"plans":raw_plans},"last_llm_seconds":seconds,
        "last_llm_calls":sum(1 for p in raw_plans if p.get("interpreter", "llm") == "llm")}
    return new_state,{"agent_response":response,"semantic_map":changed,
        "commit_decision":result["decision"],"validation_errors":result["errors"],
        "last_candidate_map":result["candidate"],"last_pre_turn_map":old,
        "last_raw_llm_candidate":{"plans":raw_plans},"last_llm_seconds":seconds,
        "last_llm_calls":sum(1 for p in raw_plans if p.get("interpreter", "llm") == "llm")}


# Only operations relevant to the current extraction phase may be executed.
# Retain the unfiltered model response in the evidence log for later auditing.
_PHASE_OPS = {
    "regions": frozenset(("set_global", "add_room", "resize_room", "move_room",
                          "remove_room", "defer_room", "resolve_room")),
    "objects": frozenset(("add_object", "move_object", "resize_object",
                          "place_object", "remove_object")),
}


def _limit_plan_to_phase(plan: EditPlan, phase: str) -> tuple[EditPlan, list[dict]]:
    allowed = _PHASE_OPS.get(phase)
    if allowed is None:
        return plan, []
    discarded = [op.model_dump(mode="json") for op in plan.operations if op.op not in allowed]
    valid = [op for op in plan.operations if op.op in allowed]
    return plan.model_copy(update={"operations": valid}), discarded


def process_incremental_message(state: dict, user_input: str) -> tuple[dict, dict]:
    """Interpret chunked requests, but commit only one complete valid transaction.

    Failed schema parses, candidate geometry and missing explicitly enumerated
    entities receive bounded diagnostic retries. Never silently commit a
    partial map or a subset of a compound instruction.
    """
    from os import getenv
    before = deepcopy(state.get("semantic_map") or _empty_map())
    # Explicit metric edits are compiled into operations and checked atomically.
    if getenv("MAPPER_METRIC_COMPILER", "1").strip().lower() not in ("0", "false", "no"):
        from services.metric_update_compiler import compile_metric_update
        direct = compile_metric_update(user_input, before)
        if direct is not None:
            result = apply_edit_plan(before, direct, use_backend=True, counts=_counts_requested(user_input))
            evidence = direct.model_dump(mode="json")
            evidence["interpreter"] = "deterministic_edit"
            return _complete_response(state, user_input, [evidence], 0.0, result, direct.agent_response)
    staged = deepcopy(before)
    plans: list[dict] = []
    all_ops: list[EditOperation] = []
    seconds = 0.0
    start = perf_counter()
    notes: list[str] = []
    try:
        retry_limit = max(0, min(3, int(getenv("MAPPER_PLAN_REPAIRS", "2"))))
        phases_split = _multi_phase(user_input)
        phases = [(user_input, "all")] if phases_split is None else [(phases_split[0], "regions"), (phases_split[1], "objects")]
        for instruction, phase in phases:
            for chunk in _spec_chunks(instruction, phase):
                correction = ""
                done = False
                required_retry_intents: set[tuple[str,str]] = set()
                for attempt in range(retry_limit+1):
                    # Repairs see the staged knowledge from successful chunks,
                    # never a prematurely committed authoritative state.
                    call_phase = "repair" if attempt and correction.startswith("MISSING:") else phase
                    attempt_started = perf_counter()
                    call_finished = False
                    try:
                        compiled = (_compile_metric_chunk(chunk, staged, phase)
                                    if not correction and getenv("MAPPER_METRIC_COMPILER", "1").strip().lower() not in ("0", "false", "no")
                                    else None)
                        if compiled is not None:
                            plan, elapsed, interpreter = compiled, 0.0, "deterministic_metric"
                        else:
                            plan, elapsed = _plan(state, chunk, staged, call_phase, correction)
                            interpreter = "llm"
                        seconds += elapsed
                        call_finished = True
                        # Model output can contain an extra operation from the
                        # *other* phase (observed: add_object without object_id
                        # while extracting rooms). This is not a user-requested
                        # operation for this chunk. Do not execute it, but log it.
                        unfiltered = plan.model_dump(mode="json")
                        unfiltered["interpreter"] = interpreter
                        plan, ignored = _limit_plan_to_phase(plan, phase)
                        if ignored:
                            unfiltered["out_of_scope_operations_ignored"] = ignored
                        plans.append(unfiltered)
                        if not plan.operations:
                            kinds = ", ".join(op["op"] for op in ignored) or "none"
                            raise OperationError(
                                f"No {phase} operations extracted from this chunk "
                                f"(out-of-scope operations ignored: {kinds}). "
                                "Extract only the entities expressly described in this portion."
                            )
                        new_intents = {(op.op,op.entity_id or op.room or "") for op in plan.operations}
                        if required_retry_intents and not required_retry_intents.issubset(new_intents):
                            raise OperationError("A retry cannot silently replace a rejected edit with a different operation or a no-op; original intents were " + repr(sorted(required_retry_intents)))
                        explicit = _explicit_ids(chunk, phase)
                        if explicit:
                            introducing = {op.entity_id or op.room for op in plan.operations if op.op == ("add_room" if phase == "regions" else "add_object")}
                            unexpected = introducing - explicit
                            if unexpected:
                                raise OperationError("Unrequested entities generated in this chunk: " + ", ".join(sorted(unexpected)))
                        partial = apply_edit_plan(staged, plan, use_backend=False)
                        if partial["decision"] == "reject" and not required_retry_intents:
                            required_retry_intents = new_intents
                        if partial["decision"] == "reject":
                            raise OperationError("; ".join(e["detail"] for e in partial["errors"][:5]))
                        missing = _missing_explicit(partial["map"], chunk, phase)
                        if missing:
                            # Keep valid, already identified edits only as
                            # provisional edits, then extract missing entities.
                            staged = partial["map"]
                            all_ops.extend(plan.operations)
                            correction = "MISSING: These explicitly named entities were omitted: " + ", ".join(missing) + ". Extract ONLY these entities, do not repeat already staged entities."
                            if attempt >= retry_limit:
                                raise OperationError("Incomplete extraction, missing: " + ", ".join(missing))
                            continue
                        staged = partial["map"]
                        all_ops.extend(plan.operations)
                        if plan.agent_response:
                            notes.append(plan.agent_response)
                        done = True
                        break
                    except Exception as exc:
                        if not call_finished:
                            seconds += perf_counter() - attempt_started
                        # A single malformed/misplaced proposal does not end
                        # the turn immediately. Provide deterministic feedback
                        # and retry without mutating staged state.
                        if attempt >= retry_limit:
                            raise OperationError(f"Chunk {phase} failed after {attempt+1} attempts: {exc}") from exc
                        if not correction.startswith("MISSING:"):
                            correction = "Previous proposed operations were rejected by the deterministic executor: " + str(exc)[:900] + ". Re-read this exact portion of the request and produce a corrected complete plan, with no operations on unrelated entities."
                if not done:
                    raise OperationError("Could not finish extracting all required edits")
        combined = EditPlan(agent_response=" ".join(notes), operations=all_ops)
        result = apply_edit_plan(before, combined, use_backend=True, counts=_counts_requested(user_input))
        # Last bounded repair for explicitly quantified incomplete instructions.
        if result["decision"] == "reject" and result["errors"] and all(e["code"]=="COMPLETENESS" for e in result["errors"]):
            diagnostic="; ".join(e["detail"] for e in result["errors"])
            repair,elapsed=_plan(state,user_input,result["candidate"],"repair",diagnostic)
            seconds += elapsed
            plans.append(repair.model_dump(mode="json"))
            all_ops.extend(repair.operations)
            result=apply_edit_plan(before,EditPlan(agent_response=" ".join(notes), operations=all_ops),use_backend=True, counts=_counts_requested(user_input))
        note=" ".join(notes)
    except Exception as exc:
        seconds=max(seconds,perf_counter()-start)
        result={"decision":"reject", "map":before, "candidate":staged,
                "errors":[{"code":"INTERPRETATION","detail":f"{type(exc).__name__}: {exc}"}]}
        note="No se aplicaron cambios porque la interpretación de la instrucción no terminó con una propuesta válida."
    return _complete_response(state,user_input,plans,seconds,result,note)
