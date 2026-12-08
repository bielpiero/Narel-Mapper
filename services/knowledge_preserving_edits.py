"""Conservative deterministic clarification edits against the last committed map.

Only two tightly specified Spanish instruction forms are supported:
- completion of a single furniture object's dimensions and local position;
- deferral of a single new room whose dimensions are explicitly withheld.
All other requests use the existing LLM, placement and commit-guard pipeline.
"""
from __future__ import annotations

from copy import deepcopy
import re
import unicodedata

NUMBER = r"\d+(?:[.,]\d+)?"
DIMENSIONS = rf"(?P<w>{NUMBER})\s*(?:por|x|×)\s*(?P<h>{NUMBER})\s*metros?"
XY = rf"\(\s*(?P<x>{NUMBER})\s*[,;]\s*(?P<y>{NUMBER})\s*\)"


def normalize(value):
    value = unicodedata.normalize('NFKD', str(value or '').casefold())
    return ''.join(c for c in value if not unicodedata.combining(c))


def walk(rooms):
    for room in rooms or []:
        if isinstance(room, dict):
            yield room
            yield from walk(room.get('nested_rooms') or [])


def exact_room(state, name):
    matches = [r for r in walk((state or {}).get('rooms')) if normalize(r.get('name')) == normalize(name)]
    return matches[0] if len(matches) == 1 else None


def _n(value):
    return float(value.replace(',', '.'))


def object_completion(instruction, previous_map):
    """Recognize full, explicit local coordinates and dimensions in a clarification."""
    s = str(instruction or '').strip()
    m = re.search(
        rf"\b(?:la|el)\s+(?P<cls>mesa|silla|armario|sofa|sofá|estanteria|estantería)\s+"
        rf"mide\s+{DIMENSIONS}\s+y\s+su\s+posici[oó]n\s+local\s+"
        rf"dentro\s+del?\s+(?P<parent>[\wáéíóúüñÁÉÍÓÚÜÑ ]+?)\s+es\s+{XY}\s*;\s*"
        r"completa\s+(?:esa|la)\s+operaci[oó]n\s+sin\s+tocar\s+las\s+dem[aá]s\s+habitaciones\s*\.?$",
        s, re.I)
    if not m:
        return None
    parent = m['parent'].strip()
    if exact_room(previous_map, parent) is None:
        return None
    return {'parent':parent,'class':normalize(m['cls']),'width':_n(m['w']),
            'height':_n(m['h']),'position_x':_n(m['x']),'position_y':_n(m['y'])}


def incomplete_room(instruction, previous_map):
    s = str(instruction or '').strip()
    m = re.fullmatch(
        r"a[nñ]ade\s+una?\s+(?P<name>[\wáéíóúüñÁÉÍÓÚÜÑ ]+?)\s+"
        r"al\s+(?P<direction>norte|sur|este|oeste)\s+del?\s+"
        r"(?P<reference>[\wáéíóúüñÁÉÍÓÚÜÑ ]+?)\s*;\s*"
        r"todav[ií]a\s+no\s+he\s+indicado\s+sus\s+dimensiones\s*\.?",
        s, re.I)
    if not m or exact_room(previous_map, m['reference'].strip()) is None:
        return None
    if exact_room(previous_map, m['name'].strip()) is not None:
        return None
    return {'name':m['name'].strip(), 'reference_room':m['reference'].strip(),
            'direction':{'norte':'north','sur':'south','este':'east','oeste':'west'}[normalize(m['direction'])]}


def pending_room_completion(instruction, previous_map):
    s = str(instruction or '').strip()
    m = re.fullmatch(
        rf"(?:la|el)\s+(?P<name>[\wáéíóúüñÁÉÍÓÚÜÑ ]+?)\s+mide\s+{DIMENSIONS}\s*;\s*"
        rf"debe\s+comenzar\s+en\s+{XY}\s*\.?", s, re.I)
    if m is None:
        return None
    matching=[p for p in (previous_map or {}).get('pending_rooms') or []
              if normalize(p.get('name'))==normalize(m['name'].strip())]
    if len(matching)!=1 or exact_room(previous_map,m['name'].strip()) is not None:
        return None
    return {'name':matching[0]['name'],'width':_n(m['w']),'height':_n(m['h']),
            'position_x':_n(m['x']),'position_y':_n(m['y'])}


def apply_known_clarification(previous_map, candidate_map, instruction):
    """Return (new_candidate, diagnostic). All fields outside the intended edit stay unchanged."""
    before = deepcopy(previous_map or {})
    if not isinstance(before.get('global_space'), dict):
        return deepcopy(candidate_map or {}), {'status':'not_applicable'}
    completion = pending_room_completion(instruction, before)
    if completion is not None:
        glob=before['global_space']
        if (completion['width'] <= 0 or completion['height'] <= 0 or completion['position_x'] < 0 or completion['position_y'] < 0
            or completion['position_x'] + completion['width'] > float(glob['width']) + 1e-8
            or completion['position_y'] + completion['height'] > float(glob['height']) + 1e-8):
            return deepcopy(candidate_map or {}), {'status':'not_applicable'}
        before['pending_rooms'] = [p for p in before.get('pending_rooms') or []
                                   if normalize(p.get('name')) != normalize(completion['name'])]
        before.setdefault('rooms', []).append({**completion, 'orientation':0.0, 'objects':[],
                                                'nested_rooms':[], 'spatial_relation':None})
        return before, {'status':'applied','kind':'pending_room_completion','skip_auto_placement':True}
    spec = object_completion(instruction,before)
    if spec is not None:
        room = exact_room(before,spec['parent'])
        if (spec['width'] <= 0 or spec['height'] <= 0 or spec['position_x'] < 0 or spec['position_y'] < 0
            or spec['position_x'] + spec['width'] > float(room['width']) + 1e-8
            or spec['position_y'] + spec['height'] > float(room['height']) + 1e-8):
            return deepcopy(candidate_map or {}), {'status':'not_applicable'}
        objects=room.setdefault('objects',[])
        matching=[o for o in objects if normalize(o.get('object_class')) == spec['class']]
        if matching:
            # Never silently change an existing object on an ambiguous reference.
            return deepcopy(candidate_map or {}), {'status':'not_applicable'}
        rawroom=exact_room(candidate_map,spec['parent'])
        rawobjects=(rawroom or {}).get('objects') or []
        exact=[o for o in rawobjects if isinstance(o,dict)
               and normalize(o.get('object_class')) == spec['class']
               and all(abs(float(o.get(k,1e99))-spec[k]) <= 1e-7
                       for k in ('width','height','position_x','position_y'))]
        existing_ids={normalize(o.get('object_id')) for r in walk(before.get('rooms')) for o in r.get('objects') or []}
        if len(exact)==1 and normalize(exact[0].get('object_id')) not in existing_ids:
            new_object=deepcopy(exact[0])
        else:
            base=f"{spec['class']}_{normalize(spec['parent']).replace(' ','_')}"
            identifier=base
            index=2
            while normalize(identifier) in existing_ids:
                identifier=f'{base}_{index}';index+=1
            new_object={'object_id':identifier,'object_class':spec['class'],'navigable':False,
                        'position_x':spec['position_x'],'position_y':spec['position_y'],
                        'width':spec['width'],'height':spec['height'],'shape':'rectangle','orientation':0.0}
        objects.append(new_object)
        return before, {'status':'applied','kind':'object_completion','skip_auto_placement':True}
    pending=incomplete_room(instruction,before)
    if pending is not None:
        prior=before.setdefault('pending_rooms',[])
        if any(normalize(item.get('name')) == normalize(pending['name']) for item in prior):
            return deepcopy(candidate_map or {}), {'status':'not_applicable'}
        prior.append({'name':pending['name'],'width':None,'height':None,
                      'spatial_relation':{'reference_room':pending['reference_room'],
                                          'direction':pending['direction'],'gap':0.0}})
        return before, {'status':'applied','kind':'incomplete_room','skip_auto_placement':True}
    return deepcopy(candidate_map or {}), {'status':'not_applicable'}


def check_object_completion_scope(instruction,before,candidate):
    """Guard fallback: reject any nonlocal changes for recognized object-only instructions."""
    spec=object_completion(instruction,before)
    if spec is None:
        return []
    a=deepcopy(before or {})
    b=deepcopy(candidate or {})
    ar=exact_room(a,spec['parent'])
    br=exact_room(b,spec['parent'])
    if ar is None or br is None:
        return [('KB_OBJECT_SCOPE','Target room was removed')]
    ar.pop('objects',None)
    br.pop('objects',None)
    if a != b:
        return [('KB_OBJECT_SCOPE','Object-only instruction changed unrelated knowledge')]
    r=exact_room(candidate,spec['parent'])
    fits=[o for o in r.get('objects') or [] if normalize(o.get('object_class')) == spec['class']
          and all(abs(float(o.get(k,1e99))-spec[k]) <= 1e-7 for k in ('width','height','position_x','position_y'))]
    if len(fits)!=1:
        return [('KB_OBJECT_FULFILLMENT','Requested object was not created with its exact dimensions and coordinates')]
    return []
