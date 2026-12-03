"""Deterministic extension for NAREL-Mapper object footprints and edit scopes.

Coordinates of objects are local to their containing room. For circles, width
and height must be equal and denote the bounding-box diameter. Rectangle
orientation is restricted to quarter turns; width/height describe the oriented
footprint along local axes (not dimensions to swap a second time).

An authorization is external evidence, not something inferred from the LLM's
own candidate. Callers must verify it against the user instruction independently.
"""
from __future__ import annotations
from dataclasses import dataclass
from math import hypot, isfinite
from typing import Any

EPS = 1e-7

@dataclass(frozen=True)
class ExtraIssue:
    code: str
    detail: str


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
        return v if isfinite(v) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _objects_in_room(room: dict):
    return room.get('objects') or []


def _footprint(obj: dict):
    x, y, w, h = (_num(obj.get(k)) for k in ('position_x','position_y','width','height'))
    if None in (x,y,w,h) or w <= 0 or h <= 0:
        return None
    shape = obj.get('shape', 'rectangle')
    theta = _num(obj.get('orientation', 0))
    if shape == 'circle':
        if abs(w-h)>EPS:
            return None
        return ('circle', x+w/2, y+h/2, w/2)
    if shape != 'rectangle' or theta is None or abs(theta/90-round(theta/90))>EPS:
        return None
    # The dimensions define the footprint along the room's two axes. A 90°
    # orientation is metadata and does not rotate the supplied bounding box.
    return ('rectangle',x,y,w,h)


def _intersect(a,b):
    if a[0]=='rectangle' and b[0]=='rectangle':
        return min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1])>EPS and min(a[2]+a[4],b[2]+b[4])-max(a[2],b[2])>EPS
    if a[0]=='circle' and b[0]=='circle':
        return hypot(a[1]-b[1],a[2]-b[2]) < a[3]+b[3]-EPS
    c,r = (a,b) if a[0]=='circle' else (b,a)
    cx,cy,radius=c[1:]
    rx,ry,rw,rh=r[1:]
    closest_x=max(rx,min(cx,rx+rw))
    closest_y=max(ry,min(cy,ry+rh))
    return hypot(cx-closest_x,cy-closest_y)<radius-EPS


def validate_objects(candidate: dict | None) -> list[ExtraIssue]:
    """Check footprints and collisions of *all* modeled objects in each room.

    This is a conservative policy: decorative, floor-level and traversable
    entities are not exempted merely because navigable=True. Object vs nested
    room or door geometry is NOT covered by this validator.
    """
    errors=[]
    m=candidate or {}
    def walk(rooms):
        for room in rooms or []:
            if not isinstance(room,dict):
                continue
            name=room.get('name','<unknown>')
            width,height=_num(room.get('width')),_num(room.get('height'))
            found=[]
            for i,obj in enumerate(_objects_in_room(room)):
                if not isinstance(obj,dict):
                    errors.append(ExtraIssue('O1',f'Non-dictionary object in {name}'))
                    continue
                oid=obj.get('object_id') or f'index-{i}'
                f=_footprint(obj)
                if f is None:
                    errors.append(ExtraIssue('O1',f'Invalid or unsupported footprint for {name}/{oid}'))
                    continue
                if width is not None and height is not None:
                    if f[0]=='circle':
                        inside=f[1]-f[3]>=-EPS and f[2]-f[3]>=-EPS and f[1]+f[3]<=width+EPS and f[2]+f[3]<=height+EPS
                    else:
                        inside=f[1]>=-EPS and f[2]>=-EPS and f[1]+f[3]<=width+EPS and f[2]+f[4]<=height+EPS
                    if not inside:
                        errors.append(ExtraIssue('O2',f'Object {name}/{oid} extends beyond its containing room'))
                found.append((str(oid),f))
            for i,(aid,a) in enumerate(found):
                for bid,b in found[i+1:]:
                    if _intersect(a,b):
                        errors.append(ExtraIssue('O3',f'Footprint collision in {name}: {aid} and {bid}'))
            walk(room.get('nested_rooms') or [])
    if isinstance(m,dict):
        walk(m.get('rooms') or [])
    return errors


def _entities(m):
    rooms,objects={},{}
    def walk(items):
        for room in items or []:
            if not isinstance(room,dict):
                continue
            name=room.get('name')
            if not isinstance(name,str):
                continue
            rooms[name]={k:v for k,v in room.items() if k not in ('nested_rooms','objects')}
            for o in room.get('objects') or []:
                if isinstance(o,dict) and isinstance(o.get('object_id'),str):
                    objects[o['object_id']]={'room':name, 'content':o}
            walk(room.get('nested_rooms') or [])
    walk(m.get('rooms') or [])
    return rooms,objects


def validate_edit_scope(before: dict | None, after: dict | None, authorization: dict | None) -> list[ExtraIssue]:
    """Enforce an independently supplied allowlist for a full-map candidate.

    Authorization shape: {rooms:[names], objects:[ids], global_space:bool,
    connections:bool, pending:bool}. An empty allowlist permits no changes.
    Omitting authorization returns an issue (fail-closed when called).
    """
    if not isinstance(authorization,dict):
        return [ExtraIssue('E0','No independent edit authorization supplied')]
    before,after=before or {},after or {}
    a_rooms,b_objects=_entities(before)
    b_rooms,a_objects=_entities(after)
    permitted_rooms=set(authorization.get('rooms') or [])
    permitted_objects=set(authorization.get('objects') or [])
    errors=[]
    for key in sorted(set(a_rooms)|set(b_rooms)):
        if a_rooms.get(key)!=b_rooms.get(key) and key not in permitted_rooms:
            errors.append(ExtraIssue('E1',f'Unauthorized room change: {key}'))
    for key in sorted(set(a_objects)|set(b_objects)):
        if a_objects.get(key)!=b_objects.get(key) and key not in permitted_objects:
            errors.append(ExtraIssue('E1',f'Unauthorized object change: {key}'))
    for field,permission in (('global_space','global_space'),('connections','connections'),('blocked_connections','connections'),('pending_rooms','pending'),('pending_connections','pending')):
        if before.get(field)!=after.get(field) and not authorization.get(permission,False):
            errors.append(ExtraIssue('E1',f'Unauthorized {field} change'))
    # Detect unaccounted nesting changes (addition/removal of rooms is already
    # captured by entity change; parent reassignment of an identical room is not).
    def parents(m):
        result={}
        def visit(items,parent):
            for r in items or []:
                if isinstance(r,dict) and isinstance(r.get('name'),str):
                    result[r['name']]=parent
                    visit(r.get('nested_rooms') or [],r['name'])
        visit(m.get('rooms') or [],None)
        return result
    p1,p2=parents(before),parents(after)
    for key in sorted(set(p1)|set(p2)):
        if p1.get(key)!=p2.get(key) and key not in permitted_rooms:
            errors.append(ExtraIssue('E1',f'Unauthorized hierarchy change: {key}'))
    return errors
