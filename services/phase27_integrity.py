"""Phase 2.7: conservative connection integrity and spatial diagnostics.

Only existing, unchanged connection pairs are reconciled. The guard remains
responsible for validating the complete post-layout candidate atomically.
"""
from __future__ import annotations

from copy import deepcopy
import re
import unicodedata


def _normalize(value):
    value = unicodedata.normalize('NFKD', str(value or ''))
    return ''.join(ch for ch in value if not unicodedata.combining(ch)).casefold()


def _pair(connection):
    if not isinstance(connection, dict):
        return None
    a, b = connection.get('origin_room'), connection.get('destination_room')
    return frozenset((a, b)) if a and b and a != b else None


def _explicit_connection_update(instruction, a, b):
    s = _normalize(instruction)
    if not all(re.search(r'(?<!\w)' + re.escape(_normalize(n)) + r'(?!\w)', s) for n in (a, b)):
        return False
    return bool(re.search(r'\b(puerta|conexion|conexiones|door|connection|opening|paso)\b', s) and
                re.search(r'\b(cambia|modifica|ajusta|desplaza|mueve|edita|actualiza|change|modify|adjust|edit|update|resize)\b', s))


def preserve_connection_metadata(previous_map, candidate_map, instruction):
    """Keep old attributes for unchanged pairs unless specifically edited.

    Never recreate a missing connection; explicit deletions and geometry-based
    removals remain possible and are decided by the normal graph/guard pipeline.
    """
    previous = { _pair(c): c for c in (previous_map or {}).get('connections') or [] if _pair(c) }
    result = deepcopy(candidate_map or {})
    refreshed = []
    for incoming in result.get('connections') or []:
        pair = _pair(incoming)
        earlier = previous.get(pair)
        if earlier is not None and not _explicit_connection_update(instruction, earlier['origin_room'], earlier['destination_room']):
            refreshed.append(deepcopy(earlier))
        else:
            refreshed.append(incoming)
    result['connections'] = refreshed
    return result


def _rooms_with_global_positions(map_data):
    result = {}
    def walk(children, ox, oy):
        for r in children or []:
            if not isinstance(r, dict):
                continue
            try:
                x = ox + float(r['position_x']); y = oy + float(r['position_y'])
                w = float(r['width']); h = float(r['height'])
            except (TypeError, ValueError, KeyError):
                continue
            result[r.get('name')] = (x, y, w, h)
            walk(r.get('nested_rooms'), x, y)
    walk((map_data or {}).get('rooms'), 0., 0.)
    return result


def _geometrically_adjacent(a, b, tol=0.05):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    vertical_contact = (abs(ax + aw - bx) <= tol or abs(bx + bw - ax) <= tol) and min(ay+ah, by+bh)-max(ay,by)>tol
    horizontal_contact = (abs(ay + ah - by) <= tol or abs(by + bh - ay) <= tol) and min(ax+aw, bx+bw)-max(ax,bx)>tol
    return vertical_contact or horizontal_contact


def improve_door_issue(issues, instruction, before, candidate):
    """Specify non-adjacency only when both target rooms can be unambiguously resolved.

    Leaves all other P23/P25 issues unchanged. Never decides whether to commit.
    """
    if not any(issue.code == 'P23_DOOR' for issue in issues):
        return issues
    s = _normalize(instruction)
    rooms = _rooms_with_global_positions(candidate or before)
    mentioned = [name for name in rooms if name and re.search(r'(?<!\w)'+re.escape(_normalize(name))+r'(?!\w)',s)]
    if len(mentioned) != 2 or _geometrically_adjacent(rooms[mentioned[0]], rooms[mentioned[1]]):
        return issues
    a,b = mentioned
    updated = []
    for issue in issues:
        if issue.code == 'P23_DOOR':
            updated.append(type(issue)('P27_NONADJACENT_DOOR',
                f'Requested connection {a}-{b} cannot be created: the regions do not share an adjacent wall'))
        else:
            updated.append(issue)
    return updated
