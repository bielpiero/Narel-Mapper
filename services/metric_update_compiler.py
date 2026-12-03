"""Conservative deterministic compiler for explicitly metric, incremental Spanish edits.

This component recognizes only fully specified, unambiguous forms. It never uses
benchmark names, desired outputs, or geometry taken from a test fixture. It does
not replace the LLM on other forms of natural-language instructions. Returning
None delegates unchanged to the language-model interpreter.
"""
from __future__ import annotations

import re
from typing import Any
from models.edit_models import EditPlan, EditOperation

NUMBER = r"\d+(?:[.,]\d+)?"
IDENT = r"[A-Za-zÀ-ÿ_][\w-]*"

def _n(s: str) -> float:
    return float(s.replace(',', '.'))

def _inventory(state: dict) -> tuple[set[str], dict[str, dict]]:
    rooms, objects = set(), {}
    def visit(items):
        for room in items or []:
            rooms.add(room['name'])
            for obj in room.get('objects') or []:
                objects[obj['object_id']] = obj
            visit(room.get('nested_rooms') or [])
    visit(state.get('rooms') or [])
    return rooms, objects

def _cardinality(text: str) -> int | None:
    match = re.search(r'\b(\d+|una|dos|tres|cuatro|cinco|seis|siete|ocho)\s+modificaciones\b', text, re.I)
    if not match:
        return None
    t = match[1].lower()
    return int(t) if t.isdecimal() else {'una':1,'dos':2,'tres':3,'cuatro':4,'cinco':5,'seis':6,'siete':7,'ocho':8}[t]

_MOVE = re.compile(
    rf'\b(?:desplaza|mueve|traslada|desplazar|mover)\s+'
    rf'(?:solamente\s+|solo\s+|la\s+habitaci[oó]n\s+|el\s+objeto\s+)*'
    rf'(?P<id>{IDENT})\s+(?:exactamente\s+)?(?P<dist>{NUMBER})\s*'
    rf'(?:m\b|metros?\b)\s+(?:hacia\s+(?:el|la)\s+|al\s+|a\s+la\s+)'
    rf'(?P<direction>norte|sur|este|oeste|izquierda|derecha)\b', re.I)

_RESIZE = re.compile(
    rf'\b(?:ampl[ií]a|reduce|redimensiona)\s+(?P<id>{IDENT})\s+'
    rf'de\s+(?P<old>{NUMBER})\s+a\s+(?P<new>{NUMBER})\s*'
    rf'(?:m\b|metros?\b)\s+de\s+(?P<axis>ancho|alto)\b', re.I)

_CORNER = re.compile(
    rf'\b(?:lleva|coloca|sit[uú]a)\s+(?P<id>{IDENT})\s+a\s+la\s+'
    rf'esquina\s+(?P<corner>noroeste|noreste|suroeste|sureste)\s+'
    rf'de\s+(?P<room>{IDENT})\b', re.I)

_DOOR = re.compile(
    rf'\b(?:a[nñ]ade|agrega|crea)\s+(?:una\s+)?puerta(?:\s+directa)?\s+'
    rf'de\s+(?P<width>{NUMBER})\s*(?:m\b|metros?\b)\s+de\s+ancho\s+'
    rf'entre\s+(?P<a>{IDENT})\s+y\s+(?P<b>{IDENT})\b', re.I)

_DEFER_ROOM = re.compile(rf'\b(?:una\s+)?nueva\s+habitaci[oó]n\s+llamada\s+(?P<id>{IDENT})\b', re.I)
_RESOLVE_ROOM = re.compile(
    rf'\bdimensiones\s+de\s+(?P<id>{IDENT})\s*:\s*'
    rf'(?P<w>{NUMBER})\s*(?:m\b|metros?\b)\s+de\s+ancho\s+y\s+'
    rf'(?P<h>{NUMBER})\s*(?:m\b|metros?\b)\s+de\s+alto\b', re.I)
_ADD_LOCAL_OBJECT = re.compile(
    rf'\bdentro\s+de\s+(?P<room>{IDENT})\s+coloca\s+(?:un\s+)?objeto\s+'
    rf'llamado\s+(?P<id>{IDENT})\s+de\s+(?P<w>{NUMBER})\s*(?:por|x|×)\s+'
    rf'(?P<h>{NUMBER})\s*(?:m\b|metros?\b)\s*,\s*'
    rf'con\s+esquina\s+suroeste\s+local\s*\(\s*(?P<x>{NUMBER})\s*,\s*(?P<y>{NUMBER})\s*\)', re.I)

def compile_metric_update(text: str, current_map: dict | None) -> EditPlan | None:
    """Produce operation-only plans from explicit commands; otherwise return None.

    Never infers an entity identifier from a sentence with an ambiguous referent.
    Output is subject to the same atomic C1--C7 checks as LLM-generated plans.
    """
    current_map = current_map or {}
    rooms, objects = _inventory(current_map)
    if not rooms:
        return None  # The existing first-turn metric compiler owns construction.

    # Reporting does not change the geometry. Only compile a pure audit request.
    if re.search(r'\b(?:proporciona|muestra|devuelve)\s+el\s+estado\s+completo\b', text, re.I) and re.search(r'\bsin\s+(?:reconstruir|introducir\s+nuevos\s+cambios)',text,re.I):
        return EditPlan(agent_response='Se proporciona el estado persistente.',operations=[EditOperation(op='report')])

    # A new room is explicitly incomplete and linked to an already placed room.
    d = _DEFER_ROOM.search(text)
    if d and re.search(r'\b(?:todav[ií]a\s+no\s+s[eé]|sin\s+dimensiones|faltan\s+las\s+dimensiones)\b',text,re.I):
        rel = re.search(rf'\b(?:inmediatamente\s+)?al\s+(norte|sur|este|oeste)\s+de\s+({IDENT})\b', text, re.I)
        if rel and rel[2] in rooms and d['id'] not in rooms:
            return EditPlan(agent_response='Descripción de región incompleta.', operations=[EditOperation(
                op='defer_room',entity_id=d['id'],reference=rel[2],direction={'norte':'north','sur':'south','este':'east','oeste':'west'}[rel[1].lower()],gap=0)])
        return None

    # Completing a previously deferred region, optionally with a local object.
    resolve = _RESOLVE_ROOM.search(text)
    if resolve and any(p.get('name') == resolve['id'] for p in (current_map.get('pending_rooms') or [])):
        ops = [EditOperation(op='resolve_room',entity_id=resolve['id'],width=_n(resolve['w']),height=_n(resolve['h']))]
        object_spec = _ADD_LOCAL_OBJECT.search(text)
        if object_spec:
            if object_spec['room'] != resolve['id'] or object_spec['id'] in objects:
                return None
            ops.append(EditOperation(op='add_object',entity_id=object_spec['id'],room=object_spec['room'],width=_n(object_spec['w']),height=_n(object_spec['h']),x=_n(object_spec['x']),y=_n(object_spec['y']),traversable=False,shape='rectangle'))
        elif re.search(r'\b(?:dentro\s+de|coloca|a[nñ]ade)\b',text,re.I):
            return None  # The request contains additional instructions we cannot parse.
        return EditPlan(agent_response='Se completaron los datos declarados.',operations=ops)

    door = _DOOR.search(text)
    if door:
        if door['a'] not in rooms or door['b'] not in rooms:
            return None
        return EditPlan(agent_response='Se comprueba la conexión solicitada.',operations=[EditOperation(
            op='add_connection',room=door['a'],destination=door['b'],width=_n(door['width']),connection_type='door')])

    matches: list[tuple[int,int,EditOperation]]=[]
    for match in _MOVE.finditer(text):
        name=match['id']
        # Guard against false matches in negated safety instructions.
        lead=text[max(0,match.start()-35):match.start()].lower()
        if re.search(r'\b(?:no\s+est[aá]\s+permitido|no\s+quiero|sin\s+|tampoco\s+autorizo)\s*$',lead):
            continue
        dist = _n(match['dist'])
        direction=match['direction'].lower()
        dx,dy={'este':(dist,0),'derecha':(dist,0),'oeste':(-dist,0),'izquierda':(-dist,0),'norte':(0,dist),'sur':(0,-dist)}[direction]
        if name in rooms:
            op=EditOperation(op='move_room',entity_id=name,dx=dx,dy=dy)
        elif name in objects:
            op=EditOperation(op='move_object',entity_id=name,dx=dx,dy=dy)
        else:
            return None
        matches.append((match.start(),match.end(),op))

    # Coordinated edits can elide the second verb: "mueve A 0.2 m al este y B 0.3 m al sur".
    ellipsis = re.compile(
        rf'\by\s+(?P<id>{IDENT})\s+(?:exactamente\s+)?(?P<dist>{NUMBER})\s*'
        rf'(?:m\b|metros?\b)\s+(?:hacia\s+(?:el|la)\s+|al\s+|a\s+la\s+)'
        rf'(?P<direction>norte|sur|este|oeste|izquierda|derecha)\b', re.I)
    for match in ellipsis.finditer(text):
        if any(start <= match.start() < end for start,end,_ in matches):
            continue
        # Must follow a move in the same clause, not an unrelated statement.
        previous_moves = [(start,end,op) for start,end,op in matches if op.op in ('move_object','move_room') and end <= match.start()]
        if not previous_moves:
            continue
        prev = previous_moves[-1]
        intervening = text[prev[1]:match.start()]
        if len(intervening) > 15 or re.search(r'[.;:\n]',intervening):
            continue
        name = match['id']
        dist = _n(match['dist'])
        direction=match['direction'].lower()
        dx,dy={'este':(dist,0),'derecha':(dist,0),'oeste':(-dist,0),'izquierda':(-dist,0),'norte':(0,dist),'sur':(0,-dist)}[direction]
        if name in rooms:
            op=EditOperation(op='move_room',entity_id=name,dx=dx,dy=dy)
        elif name in objects:
            op=EditOperation(op='move_object',entity_id=name,dx=dx,dy=dy)
        else:
            return None
        matches.append((match.start(),match.end(),op))

    for match in _RESIZE.finditer(text):
        name=match['id']
        if name in rooms:
            old = next((r for r in _visit_rooms(current_map.get('rooms') or []) if r['name']==name),None)
            kind='resize_room'
        elif name in objects:
            old=objects[name]
            kind='resize_object'
        else:
            return None
        key='width' if match['axis'].lower()=='ancho' else 'height'
        if old is None or abs(float(old[key])-_n(match['old']))>0.001:
            return None  # Stale/ambiguous reference: do not silently override.
        suffix=text[match.end():]
        keep_center=bool(re.search(r'manteniendo\s+(?:exactamente\s+)?su\s+centro\s+geom[eé]trico',suffix,re.I))
        op=EditOperation(op=kind,entity_id=name,keep_center=keep_center,**{key:_n(match['new'])})
        matches.append((match.start(),match.end(),op))

    for match in _CORNER.finditer(text):
        name=match['id']
        if name not in objects or match['room'] not in rooms:
            return None
        # An object must already belong to the named room. Transferring an
        # entity to another parent requires an explicit transfer operation.
        owner=next((r['name'] for r in _visit_rooms(current_map.get('rooms') or [])
                    if any(o.get('object_id')==name for o in r.get('objects') or [])),None)
        if owner != match['room']:
            return None
        suffix=text[match.end():]
        margin_x=None
        margin_y=None
        xmatch=re.search(rf'(?:dejando\s+)?({NUMBER})\s*(?:m\b|metros?\b)\s+de\s+margen\s+con\s+la\s+pared\s+(este|oeste)',suffix,re.I)
        ymatch=re.search(rf'(?:dejando\s+)?({NUMBER})\s*(?:m\b|metros?\b)\s+de\s+margen\s+con\s+la\s+pared\s+(norte|sur)',suffix,re.I)
        if xmatch: margin_x=_n(xmatch[1])
        if ymatch: margin_y=_n(ymatch[1])
        anchors={'noroeste':'northwest','noreste':'northeast','suroeste':'southwest','sureste':'southeast'}
        op=EditOperation(op='place_object',entity_id=name,anchor=anchors[match['corner'].lower()],margin_x=margin_x,margin_y=margin_y)
        matches.append((match.start(),match.end(),op))

    if not matches:
        return None
    matches.sort(key=lambda t:t[0])
    if any(a[1]>b[0] for a,b in zip(matches,matches[1:])):
        return None
    ops=[m[2] for m in matches]
    required=_cardinality(text)
    if required is not None and len(ops)!=required:
        return None
    # A request containing additional actionable commands is not partially compiled.
    action_starts=[m.start() for m in re.finditer(r'\b(?:desplaza|mueve|traslada|ampl[ií]a|reduce|redimensiona|lleva|sit[uú]a|coloca|a[nñ]ade|agrega|elimina|borra|gira)\b',text,re.I)]
    if any(not any(start<=p<end for start,end,_ in matches) for p in action_starts):
        return None
    return EditPlan(agent_response='Operaciones métricas interpretadas para validación.',operations=ops)

def _visit_rooms(rooms: list[dict]):
    for room in rooms:
        yield room
        yield from _visit_rooms(room.get('nested_rooms') or [])
