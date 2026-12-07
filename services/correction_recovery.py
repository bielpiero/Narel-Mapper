"""Conservative, explicit coordinate corrections and rejected-room recovery.

This module cannot commit maps. Geometry and edit authorisation remain the
responsibility of the existing deterministic backend and commit guard.
"""
from __future__ import annotations

from copy import deepcopy
import re
import unicodedata

WORDS = {'un':1, 'una':1, 'uno':1, 'dos':2, 'tres':3, 'cuatro':4, 'cinco':5,
         'seis':6, 'siete':7, 'ocho':8, 'nueve':9, 'diez':10}
NUMBER = r'(?:\d+(?:[.,]\d+)?|un|una|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)'
XY = r'\(\s*(-?\d+(?:[.,]\d+)?)\s*[,;]\s*(-?\d+(?:[.,]\d+)?)\s*\)'


def normalized(text):
    s=unicodedata.normalize('NFKD',str(text or ''))
    return ''.join(ch for ch in s if not unicodedata.combining(ch)).casefold()


def room_index(data):
    result={}
    def walk(children):
        for room in children or []:
            if isinstance(room,dict) and isinstance(room.get('name'),str):
                result[normalized(room['name'])]=room
                walk(room.get('nested_rooms') or [])
    walk((data or {}).get('rooms') or [])
    return result


def _decimal(s):
    return float(s.replace(',','.'))


def parse_absolute(text, accepted):
    """Only one named accepted room and one explicit coordinate pair are safe."""
    s=normalized(text)
    if not re.search(r'\b(corrige|restaura|situa|coloca|ubica|mueve|move|place|restore|set)\b',s):
        return None
    pts=list(re.finditer(XY,s))
    if len(pts)!=1: return None
    prefix=s[:pts[0].start()]
    if not re.search(r'(?:posicion|coordenadas|origen|original|en|a|at|to)\s*$',prefix):
        return None
    rooms=room_index(accepted)
    matches=[name for name in rooms if re.search(r'(?<!\w)'+re.escape(name)+r'(?!\w)',s)]
    if len(matches)!=1: return None
    return {'name':matches[0],'x':_decimal(pts[0][1]),'y':_decimal(pts[0][2])}


def parse_rejected_move(text, accepted, rejected):
    """Explicitly reconstruct one absent room from a rejected proposal.

    Never copy the rejected map's other rooms or connections. This is only
    available while the previous rejected proposal remains in state.
    """
    if not rejected: return None
    s=normalized(text)
    pat=(r'\b(?:mueve|desplaza|move|shift)\s+(?:la\s+|el\s+|the\s+)?'
         r'([\w-]+)\s+('+NUMBER+r')\s*(?:metros?|m|meters?)\s+'
         r'(?:hacia\s+|to\s+the\s+)?(?:el\s+|the\s+)?'
         r'(norte|sur|este|oeste|north|south|east|west)\b')
    matches=list(re.finditer(pat,s))
    if len(matches)!=1 or re.search(r'\b(?:rota|rotate|y\s+mueve|and\s+move)\b',s):return None
    name=matches[0][1]
    if name in room_index(accepted): return None
    source=room_index(rejected).get(name)
    if source is None or any(normalized(r.get('name'))==name for r in accepted.get('rooms') or []):return None
    amount=WORDS.get(matches[0][2])
    if amount is None:amount=_decimal(matches[0][2])
    direction=matches[0][3]
    dx=amount if direction in ('east','este') else -amount if direction in ('west','oeste') else 0
    dy=amount if direction in ('north','norte') else -amount if direction in ('south','sur') else 0
    # Do not silently relocate nested entities as top-level room candidates.
    if source not in (rejected.get('rooms') or []):return None
    if source.get('spatial_relation'):return None
    return {'name':name,'dx':dx,'dy':dy}


def corrected_candidate(instruction, accepted, rejected):
    """Return (new map, factual message, kind), or None for ambiguous language."""
    old=deepcopy(accepted or {})
    absolute=parse_absolute(instruction,old)
    if absolute is not None:
        room=room_index(old)[absolute['name']]
        if abs(float(room['position_x'])-absolute['x'])<1e-6 and abs(float(room['position_y'])-absolute['y'])<1e-6:
            return old,(f"La región '{room['name']}' ya se encuentra en "
                        f"({absolute['x']:g}, {absolute['y']:g}); no es necesario modificarla."),'already_satisfied'
        room['position_x']=absolute['x'];room['position_y']=absolute['y']
        room['spatial_relation']=None
        return old,(f"Se ha propuesto establecer la posición de '{room['name']}' "
                    f"en ({absolute['x']:g}, {absolute['y']:g})."),'absolute'
    move=parse_rejected_move(instruction,old,rejected)
    if move is None:return None
    room=deepcopy(room_index(rejected)[move['name']])
    room['position_x']=round(float(room['position_x'])+move['dx'],6)
    room['position_y']=round(float(room['position_y'])+move['dy'],6)
    room['spatial_relation']=None
    old.setdefault('rooms',[]).append(room)
    return old,(f"Se ha reconstruido una nueva propuesta para '{room['name']}' "
                f"en ({room['position_x']:g}, {room['position_y']:g}) "
                'a partir de la última región rechazada. La propuesta requiere validación.'),'reconstructed'


def is_missing_data_response(instruction, response, before, after):
    """Do not classify unchanged reports as pending operations."""
    if (before or {})!=(after or {}): return False
    s=normalized(instruction)
    if not re.search(r'\b(solicita|anade|agrega|crea|coloca|introduce|mueve|desplaza|corrige|cambia|add|create|move|place|request)\b',s):return False
    r=normalized(response)
    return bool(re.search(r'\b(necesito|necesitamos|falta|faltan|confirma|confirmar|indica|indicar|no existe|no se encuentra|no esta|need|missing|confirm|does not exist)\b',r))
