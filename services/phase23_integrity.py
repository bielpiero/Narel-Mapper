# NAREL_PHASE26_DIAGNOSTICS_V1 - recognize explicit Spanish "al norte/sur/este/oeste"
"""Conservative, auditable post-condition checks for NAREL-Mapper legacy mode.

This module does not use a model, assume a benchmark-specific room name, or
pretend that general language understanding can be solved with regular expressions.
"""
from __future__ import annotations

from copy import deepcopy
import re
import unicodedata


def norm(value):
    value = unicodedata.normalize('NFKD', str(value or ''))
    return ''.join(ch for ch in value if not unicodedata.combining(ch)).casefold()


def rooms_of(map_data):
    output = {}
    def walk(children):
        for room in children or []:
            if isinstance(room, dict) and isinstance(room.get('name'), str):
                output[room['name']] = room
                walk(room.get('nested_rooms') or [])
    walk((map_data or {}).get('rooms') or [])
    return output


def concrete_move(text, before):
    """Recognise only simple explicit metric room displacements.

    Return None on ambiguity. Intent is anchored to an existing accepted room.
    """
    line = norm(text)
    if not re.search(r'\b(mueve|desplaza|move|shift)\b', line):
        return None
    pattern = (r'\b(mueve|desplaza|move|shift)\s+(?:la\s+|el\s+|the\s+)?'
               r'([\w-]+)\s+(\d+(?:[.,]\d+)?)\s*(?:metros?|m|meters?)\s+'
               r'(?:hacia\s+|al\s+|a\s+la\s+|to\s+the\s+)?(?:el\s+|the\s+)?'
               r'(norte|sur|este|oeste|north|south|east|west)\b')
    matches = list(re.finditer(pattern, line))
    if len(matches) != 1:
        return None
    match = matches[0]
    if re.search(r'\b(y\s+(mueve|desplaza)|and\s+(move|shift)|rota|rotate)\b', line):
        return None
    name = next((name for name in rooms_of(before) if norm(name) == match[2]), None)
    if name is None:
        return None
    distance = float(match[3].replace(',', '.'))
    direction = match[4]
    dx = distance * (1 if direction in ('este','east') else -1 if direction in ('oeste','west') else 0)
    dy = distance * (1 if direction in ('norte','north') else -1 if direction in ('sur','south') else 0)
    return {'room_name':name, 'delta_x':dx, 'delta_y':dy, 'rotation_degrees':0.0}


def _object_refs(map_data):
    return {(rname, obj.get('object_id')):obj for rname,r in rooms_of(map_data).items()
            for obj in (r.get('objects') or []) if isinstance(obj, dict)}


def _pairs(map_data):
    return {frozenset((c.get('origin_room'),c.get('destination_room')))
            for c in (map_data or {}).get('connections') or [] if isinstance(c, dict)}


def inspect_intent(text, before, after, *, move_intents=None, response=''):
    """Return issues for verifiable intent mismatches; no guessed success claims."""
    issues = []
    before = before or {}
    after = after or {}
    br = rooms_of(before)
    ar = rooms_of(after)
    movement = concrete_move(text, before)
    if movement:
        name = movement['room_name']
        base = br[name]
        final = ar.get(name)
        if final is None:
            issues.append(('P23_MOVE', f'Moved room {name} disappeared'))
        else:
            for key, delta in [('position_x',movement['delta_x']),('position_y',movement['delta_y'])]:
                target = float(base.get(key) or 0) + delta
                actual = float(final.get(key) or 0)
                if abs(target - actual) > 1e-4:
                    issues.append(('P23_MOVE',f'Requested {name}.{key}={target:g}; actual={actual:g}'))
    if move_intents and before == after:
        issues.append(('P23_NOOP_MOVE', 'Explicit move was not applied'))

    normalized = norm(text)
    if ('puerta' in normalized or 'door' in normalized) and re.search(r'\b(entre|between)\b',normalized):
        # Only exact room-name matches. No guessing partial names.
        names = list(br)
        mentioned = [n for n in names if re.search(r'(?<!\w)'+re.escape(norm(n))+r'(?!\w)',normalized)]
        if len(mentioned)==2 and re.search(r'\b(anade|crea|pon|solicita|add|create)\b',normalized):
            pair = frozenset(mentioned)
            if pair not in _pairs(after):
                issues.append(('P23_DOOR','Requested door absent from committed map'))
    if before == after and not issues:
        # A question/description/report is legitimate; a no-op on a clear edit is not.
        mutation = re.search(r'\b(anade|agrega|crea|coloca|introduce|mueve|desplaza|elimina|borra|quita|'
                             r'add|create|insert|move|remove|delete|resize)\b',normalized)
        if mutation and not re.search(r'\b(si existe|if (it )?exists|muestra|show|consulta|report)\b',normalized):
            if re.search(r'\b(mesa|silla|sofa|table|chair|couch)\b',normalized) and re.search(r'\b(dimensiones|medidas|dimensions|sizes)\b',norm(response)):
                issues.append(('P23_CLARIFY','Model requested missing object dimensions; no object was created'))
            else:
                issues.append(('P23_NOOP','Requested edit did not change the accepted map'))
    return issues


def propose_object_repair(before, candidate, text, validate):
    """Try deterministic candidate positions for newly added objects only.

    Only if user supplied no explicit object coordinates. Return unchanged on
    ambiguity or if no validation-clean placement exists. This is not a packing solver.
    """
    if re.search(r'\b(?:en|at|coordinates?|coordenadas?)\s*\(\s*[-\d.,]+\s*,\s*[-\d.,]+\s*\)', norm(text)):
        return candidate
    br = rooms_of(before)
    cr = rooms_of(candidate)
    before_objs = _object_refs(before)
    changes = []
    for rname,room in cr.items():
        for obj in room.get('objects') or []:
            key = (rname,obj.get('object_id'))
            if key not in before_objs:
                changes.append((rname,obj.get('object_id')))
    if len(changes)!=1:
        return candidate
    rname, oid = changes[0]
    room=cr[rname]
    obj=next(o for o in room['objects'] if o.get('object_id')==oid)
    try:
        w,h=float(obj['width']),float(obj['height'])
        rw,rh=float(room['width']),float(room['height'])
    except (ValueError,TypeError,KeyError):
        return candidate
    if w<=0 or h<=0 or w>rw or h>rh:
        return candidate
    try:
        baseline=validate(candidate)
    except Exception:
        return candidate
    if not baseline:
        return candidate
    # Grid plus geometric center. Deterministic preference: center first,
    # then increasing distance from center; exact accepted state never changed.
    maxx,maxy=rw-w,rh-h
    xs={0.,maxx,maxx/2}
    ys={0.,maxy,maxy/2}
    for i in range(1,21):
        xs.add(maxx*i/20)
        ys.add(maxy*i/20)
    positions=sorted(((x,y) for x in xs for y in ys),key=lambda p:((p[0]-maxx/2)**2+(p[1]-maxy/2)**2,p[0],p[1]))
    for x,y in positions:
        trial=deepcopy(candidate)
        target=rooms_of(trial)[rname]
        element=next(o for o in target['objects'] if o.get('object_id')==oid)
        element['position_x']=round(x,4)
        element['position_y']=round(y,4)
        if not validate(trial):
            return trial
    return candidate
