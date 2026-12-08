"""Conservative deterministic edits grounded in fully specified instructions.

Never reconstruct an accepted map from an unrelated LLM full snapshot when a
single explicit local operation can be applied atomically to the accepted map.
Unsupported/ambiguous requests remain in the standard LLM/guard pipeline.
"""
from __future__ import annotations

from copy import deepcopy
import re
import unicodedata

NUM = r"-?\d+(?:[.,]\d+)?"
SIZE = rf"(?P<w>{NUM})\s*(?:por|x|×)\s*(?P<h>{NUM})\s*metros?"
XY = rf"\(\s*(?P<x>{NUM})\s*[,;]\s*(?P<y>{NUM})\s*\)"
LOCAL = rf"(?:con\s+|en\s+)?posici[oó]n\s+local\s*{XY}"
NAME = r"[\wáéíóúüñÁÉÍÓÚÜÑ ]+?"


def norm(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value).casefold()) if not unicodedata.combining(c)).strip()


def number(s):
    return float(s.replace(',', '.'))


def walk(rooms):
    for r in rooms or []:
        if isinstance(r, dict):
            yield r
            yield from walk(r.get('nested_rooms') or [])


def unique_room(m, name):
    hits = [r for r in walk(m.get('rooms') or []) if norm(r.get('name')) == norm(name)]
    return hits[0] if len(hits) == 1 else None


def fit(w, h, x, y, parent):
    return w > 0 and h > 0 and x >= 0 and y >= 0 and x + w <= float(parent.get('width') or 0) + 1e-8 and y + h <= float(parent.get('height') or 0) + 1e-8


def room(name, w, h, x, y):
    return dict(name=name, position_x=x, position_y=y, width=w, height=h,
                orientation=0.0, objects=[], nested_rooms=[], spatial_relation=None)


def _spec(instruction):
    """Return a narrow edit plan; never guess unspecified dimensions/position."""
    s = (instruction or '').strip()
    m = re.search(rf'\bdentro\s+(?:de\s+(?:la|el)|del)\s+(?P<parent>{NAME})\s*,?\s*crea\s+(?:una?|el|la)\s+(?P<child>{NAME})\s+de\s+{SIZE}\s+(?:con\s+|en\s+)?{LOCAL}', s, re.I)
    if m:
        return {'op': 'add_nested', 'parent':m['parent'], 'name':m['child'], 'w':number(m['w']), 'h':number(m['h']), 'x':number(m['x']), 'y':number(m['y'])}
    m = re.search(rf'\bcambia\s+(?:la|el)\s+(?P<child>{NAME})\s+de\s+(?:la|el)\s+(?P<parent>{NAME})\s+para\s+que\s+mida\s+{SIZE}\s*;\s*conserva\s+su\s+{LOCAL}', s, re.I)
    if m:
        return {'op':'resize_nested','parent':m['parent'],'name':m['child'],'w':number(m['w']),'h':number(m['h']),'x':number(m['x']),'y':number(m['y'])}
    m = re.search(rf'\b(?:crea|a[nñ]ade|agrega)\s+una?\s+(?P<name>{NAME})\s+de\s+{SIZE}\s+(?:metros\s+)?en\s+{XY}\s*\.?$',s,re.I)
    if m and 'objeto' not in norm(m['name']):
        return {'op':'add_room','name':m['name'],'w':number(m['w']),'h':number(m['h']),'x':number(m['x']),'y':number(m['y'])}
    # Furniture must be singular, explicit, and local; no implicit placement.
    m = re.search(rf'\b(?:a[nñ]ade|agrega|coloca|pon|crea)\s+(?:un\s+objeto\s+tipo\s+|una?\s+)?(?P<cls>mesa|silla|armario|sof[aá]|estanter[ií]a)\s+de\s+{SIZE}\s+(?:dentro\s+de|en)\s+(?:la|el)\s+(?P<parent>{NAME})\s*,\s*{LOCAL}',s,re.I)
    if m:
        return {'op':'add_object','parent':m['parent'],'class':norm(m['cls']),'w':number(m['w']),'h':number(m['h']),'x':number(m['x']),'y':number(m['y'])}
    return None


def grounded_edit(previous_map, candidate_map, instruction):
    """Apply known, fully grounded, single-entity edits atop the accepted map.

    Return (candidate, diagnostic). If the requested operation is impossible,
    return the original candidate unchanged: the normal guard remains arbiter.
    """
    spec = _spec(instruction)
    if spec is None:
        return deepcopy(candidate_map or {}), {'status':'not_applicable'}
    before = deepcopy(previous_map or {})
    if not before.get('global_space'):
        return deepcopy(candidate_map or {}), {'status':'unresolved','reason':'missing accepted global space'}
    op = spec['op']
    w,h,x,y = (spec[k] for k in ('w','h','x','y'))
    if op == 'add_room':
        if unique_room(before,spec['name']) is not None:
            return deepcopy(candidate_map or {}), {'status':'unresolved','reason':'room already exists'}
        if not fit(w,h,x,y,before['global_space']):
            return deepcopy(candidate_map or {}), {'status':'unresolved','reason':'room outside global space'}
        before.setdefault('rooms',[]).append(room(spec['name'].strip(),w,h,x,y))
    else:
        parent=unique_room(before,spec['parent'])
        if parent is None or not fit(w,h,x,y,parent):
            return deepcopy(candidate_map or {}), {'status':'unresolved','reason':'unknown container or invalid footprint'}
        if op == 'add_nested':
            if unique_room(before,spec['name']) is not None:
                return deepcopy(candidate_map or {}), {'status':'unresolved','reason':'nested room name already exists'}
            parent.setdefault('nested_rooms',[]).append(room(spec['name'].strip(),w,h,x,y))
        elif op == 'resize_nested':
            child=[r for r in parent.get('nested_rooms') or [] if norm(r.get('name')) == norm(spec['name'])]
            if len(child)!=1 or abs(float(child[0].get('position_x') or 0)-x)>1e-8 or abs(float(child[0].get('position_y') or 0)-y)>1e-8:
                return deepcopy(candidate_map or {}), {'status':'unresolved','reason':'nested room absent or position mismatch'}
            child[0]['width'],child[0]['height']=w,h
        elif op == 'add_object':
            objects=parent.setdefault('objects',[])
            if any(norm(o.get('object_class'))==spec['class'] and all(abs(float(o.get(k) or 0)-spec[k])<1e-8 for k in ('width','height','position_x','position_y')) for o in objects):
                return before, {'status':'already_satisfied','operation':op}
            ids={norm(r.get('name')) for r in walk(before.get('rooms') or [])}
            ids.update(norm(o.get('object_id')) for r in walk(before.get('rooms') or []) for o in r.get('objects') or [])
            ix=1
            while norm(f"{spec['class']}_{ix}") in ids:
                ix+=1
            objects.append(dict(object_id=f"{spec['class']}_{ix}",object_class=spec['class'],navigable=False,
                                position_x=x,position_y=y,width=w,height=h,shape='rectangle',orientation=0.0))
    return before, {'status':'applied','operation':op,'entity':spec.get('name',spec.get('class'))}
