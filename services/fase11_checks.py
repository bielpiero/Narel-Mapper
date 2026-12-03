"""Independent checks for nested-region footprint and doorway clearance.

All geometric coordinates are local to the containing room; rectangular
footprints are axis aligned (quarter-turn orientation is metadata).
"""
from dataclasses import dataclass
from math import hypot, isfinite
from services.extended_validation import _footprint, _intersect

TOL = 1e-7
DOOR_DEPTH = 0.10

@dataclass(frozen=True)
class Issue:
    code: str
    detail: str


def _n(v):
    try:
        x = float(v)
        return x if isfinite(x) else None
    except (TypeError, ValueError, OverflowError):
        return None


def validate_clearances(candidate):
    """Detect clashes with nested rooms and a 10-cm interior doorway zone.

    This is 2-D footprint checking, NOT physical navigation clearance, dynamic
    obstacle avoidance, or complete path feasibility. Parent-child connections
    use the child geometry and are excluded from door checks.
    """
    issues = []
    if not isinstance(candidate, dict):
        return issues
    rooms_by_name = {}
    def walk(rooms):
        for room in rooms or []:
            if not isinstance(room, dict):
                continue
            name = room.get('name')
            if not isinstance(name, str):
                continue
            rooms_by_name[name] = room
            objects = []
            for obj in room.get('objects') or []:
                if isinstance(obj, dict):
                    fp = _footprint(obj)
                    if fp is not None:
                        objects.append((str(obj.get('object_id')), fp))
            for child in room.get('nested_rooms') or []:
                if not isinstance(child, dict):
                    continue
                xywh = [_n(child.get(k)) for k in ('position_x','position_y','width','height')]
                if any(v is None for v in xywh) or xywh[2] <= 0 or xywh[3] <= 0:
                    continue
                child_fp = ('rectangle', *xywh)
                for oid, fp in objects:
                    if _intersect(fp, child_fp):
                        issues.append(Issue('O4', f'Object {name}/{oid} intersects nested region {child.get("name")}'))
            walk(room.get('nested_rooms') or [])
    walk(candidate.get('rooms') or [])
    # Door envelopes only for direct sibling connections. The same doorway
    # must be checked on each room side and within each room's coordinates.
    def parents(items, parent=None, out=None):
        out = {} if out is None else out
        for r in items or []:
            if isinstance(r, dict) and isinstance(r.get('name'), str):
                out[r['name']] = parent
                parents(r.get('nested_rooms') or [], r['name'], out)
        return out
    parent_of = parents(candidate.get('rooms') or [])
    opposite = {'east':'west','west':'east','north':'south','south':'north'}
    for link in candidate.get('connections') or []:
        if not isinstance(link, dict):
            continue
        a, b = link.get('origin_room'), link.get('destination_room')
        if a not in rooms_by_name or b not in rooms_by_name or parent_of.get(a) != parent_of.get(b):
            continue
        width, offset = _n(link.get('width')), _n(link.get('wall_offset'))
        wall = link.get('wall_position')
        if width is None or width <= 0 or offset is None or wall not in opposite:
            continue
        # wall_offset convention: centre relative to origin-room lower-left.
        ra, rb = rooms_by_name[a], rooms_by_name[b]
        if not all(_n(r.get(d)) is not None for r in (ra, rb) for d in ('position_x','position_y','width','height')):
            continue
        origin_axis = _n(ra['position_y']) if wall in ('east','west') else _n(ra['position_x'])
        target_axis = _n(rb['position_y']) if wall in ('east','west') else _n(rb['position_x'])
        offset_b = origin_axis + offset - target_axis
        for name, side, centre in ((a, wall, offset), (b, opposite[wall], offset_b)):
            room = rooms_by_name[name]
            rw,rh = float(room['width']),float(room['height'])
            low = centre - width/2
            if side == 'west': rect = ('rectangle', 0., low, DOOR_DEPTH, width)
            elif side == 'east': rect = ('rectangle', rw-DOOR_DEPTH, low, DOOR_DEPTH, width)
            elif side == 'south': rect = ('rectangle', low, 0., width, DOOR_DEPTH)
            else: rect = ('rectangle', low, rh-DOOR_DEPTH, width, DOOR_DEPTH)
            for obj in room.get('objects') or []:
                if isinstance(obj, dict):
                    fp = _footprint(obj)
                    if fp is not None and _intersect(fp,rect):
                        issues.append(Issue('O5', f'Object {name}/{obj.get("object_id")} obstructs doorway towards {b if name==a else a}'))
    return issues


def validate_scope_fase11(before, after, authorization):
    """Protect existing entities while explicitly allowing creation of new ones.

    This is user-selected scope, never an authorization inferred from candidate.
    Caller must supply the authorization, otherwise the legacy compatibility
    path does not enforce edit scopes.
    """
    from services.extended_validation import validate_edit_scope, _entities
    if not isinstance(authorization, dict):
        return [Issue('E0', 'Missing trusted edit authorization')]
    permitted = dict(authorization)
    if authorization.get('allow_new_rooms', False) or authorization.get('allow_new_objects', False):
        before_rooms, before_objects = _entities(before or {})
        after_rooms, after_objects = _entities(after or {})
        if authorization.get('allow_new_rooms', False):
            permitted['rooms'] = list(set(permitted.get('rooms') or []) | (set(after_rooms) - set(before_rooms)))
        if authorization.get('allow_new_objects', False):
            permitted['objects'] = list(set(permitted.get('objects') or []) | (set(after_objects) - set(before_objects)))
    return [Issue(x.code, x.detail) for x in validate_edit_scope(before, after, permitted)]
