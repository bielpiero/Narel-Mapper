"""Conservative, trusted-scope checks for explicit connection-only requests.

This policy intentionally does NOT claim to infer edit permissions for arbitrary
free-form instructions. Unknown/compound requests remain under existing guards.
"""
from __future__ import annotations

from copy import deepcopy
import re
import unicodedata
from math import isfinite


def _norm(value):
    value = unicodedata.normalize('NFKD', str(value or ''))
    return ''.join(ch for ch in value if not unicodedata.combining(ch)).casefold()


def _mentions(text, name):
    return bool(re.search(r'(?<!\w)' + re.escape(_norm(name)) + r'(?!\w)', text))


def _rooms(state):
    result = {}
    def walk(children, parent=None):
        for room in children or []:
            if not isinstance(room, dict) or not isinstance(room.get('name'), str):
                continue
            name = room['name']
            if name in result:
                raise ValueError('Duplicate room name in guarded map: ' + name)
            result[name] = (deepcopy({k: v for k, v in room.items() if k != 'nested_rooms'}), parent)
            walk(room.get('nested_rooms') or [], name)
    walk((state or {}).get('rooms') or [])
    return result


def _pairs(state):
    result = {}
    for link in (state or {}).get('connections') or []:
        if isinstance(link, dict):
            a, b = link.get('origin_room'), link.get('destination_room')
            if isinstance(a, str) and isinstance(b, str) and a != b:
                result.setdefault(frozenset((a, b)), []).append(deepcopy(link))
    return result


def _global_rectangles(state):
    result = {}
    def walk(children, ox, oy):
        for r in children or []:
            if not isinstance(r, dict):
                continue
            try:
                x, y = ox + float(r['position_x']), oy + float(r['position_y'])
                w, h = float(r['width']), float(r['height'])
                if not all(map(isfinite, (x, y, w, h))):
                    continue
            except (TypeError, ValueError, KeyError):
                continue
            result[r.get('name')] = (x, y, w, h)
            walk(r.get('nested_rooms') or [], x, y)
    walk((state or {}).get('rooms') or [], 0.0, 0.0)
    return result


def _adjacent(a, b, tol=0.05):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    vertical = (abs(ax + aw - bx) <= tol or abs(bx + bw - ax) <= tol) and min(ay+ah, by+bh)-max(ay,by)>tol
    horizontal = (abs(ay + ah - by) <= tol or abs(by + bh - ay) <= tol) and min(ax+aw, bx+bw)-max(ax,bx)>tol
    return vertical or horizontal


def _connection_only_intent(instruction, before):
    s = _norm(instruction)
    if not re.search(r'\b(conecta|conectar|conexion|conexiones|puerta|puertas|connect|connection|door)\b', s):
        return None
    if not re.search(r'\b(conecta|conectar|anade|agrega|crea|pon|instala|establece|connect|add|create)\b', s):
        return None
    # An explicit compound operation is NOT a connection-only request.
    if re.search(r'\b(mueve|desplaza|reubica|redimensiona|amplia|reduce|cambia|modifica|elimina|borra|move|resize|delete|remove)\b', s):
        return None
    try:
        names = [name for name in _rooms(before) if _mentions(s, name)]
    except ValueError:
        return None
    return tuple(names) if len(names) == 2 else None


def check_connection_scope(instruction, before, candidate):
    """Return (code,detail) errors; validate only unambiguous single connection edits.

    At commit, any violation means atomic rejection, not a silent repair.
    """
    pair = _connection_only_intent(instruction, before)
    if pair is None:
        return []
    a, b = pair
    issues = []
    try:
        br, ar = _rooms(before), _rooms(candidate)
    except ValueError as exc:
        return [('KB_SCOPE', str(exc))]
    if br != ar:
        changed = sorted(name for name in set(br) | set(ar) if br.get(name) != ar.get(name))
        issues.append(('KB_SCOPE', 'Connection-only instruction changed room/object knowledge: ' + ', '.join(changed)))
    for field in ('global_space', 'pending_rooms', 'pending_connections'):
        if (before or {}).get(field) != (candidate or {}).get(field):
            issues.append(('KB_SCOPE', f'Connection-only instruction modified {field}'))
    before_links, after_links = _pairs(before), _pairs(candidate)
    target = frozenset((a, b))
    all_keys = set(before_links) | set(after_links)
    altered = [key for key in all_keys if before_links.get(key) != after_links.get(key) and key != target]
    if altered:
        issues.append(('KB_SCOPE', 'Connection-only instruction changed unrelated traversal relations'))
    if (before or {}).get('blocked_connections') != (candidate or {}).get('blocked_connections'):
        # Unblocking precisely the requested pair is permissible; no other blocks.
        def blocked(m):
            return {frozenset((r.get('room_a'), r.get('room_b'))) for r in (m or {}).get('blocked_connections') or [] if isinstance(r, dict)}
        x,y = blocked(before),blocked(candidate)
        if (x ^ y) - {target}:
            issues.append(('KB_SCOPE', 'Connection-only instruction changed unrelated blocked connections'))
    geometry = _global_rectangles(before)
    if a not in geometry or b not in geometry:
        issues.append(('KB_CONNECTION', 'Requested connection endpoints cannot be resolved'))
    elif not _adjacent(geometry[a], geometry[b]):
        issues.append(('KB_CONNECTION', f'Requested connection {a}-{b} is not geometrically adjacent'))
    elif target not in after_links and target not in before_links:
        issues.append(('KB_FULFILLMENT', f'Requested connection {a}-{b} was not materialized'))
    return issues
