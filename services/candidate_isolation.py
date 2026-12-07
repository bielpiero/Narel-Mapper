"""Pure helpers for protecting accepted states from full-snapshot LLM drift.

This component does not decide which natural-language requests are authorized.
The caller uses it only when the structured response contains explicit move intents.
"""
from copy import deepcopy


def _index_rooms(rooms):
    found = {}
    def walk(children):
        for room in children:
            if not isinstance(room, dict) or not isinstance(room.get('name'), str):
                continue
            found[room['name']] = room
            walk(room.get('nested_rooms') or [])
    walk(rooms or [])
    return found


def isolate_move_candidate(accepted, proposed, move_intents):
    """Use accepted snapshot as the sole input to deterministic move operations.

    Return (base_map, errors). Do not reinterpret a different request as a move.
    Raw model proposals remain available separately for provenance.
    Compound edits with move intents are conservatively rejected rather than
    silently ignored or partially committed.
    """
    old = deepcopy(accepted or {})
    incoming = proposed or {}
    old_index = _index_rooms(old.get('rooms'))
    new_index = _index_rooms(incoming.get('rooms'))
    errors = []
    requested = [x.get('room_name') for x in (move_intents or []) if isinstance(x, dict)]
    if len(set(requested)) != len(requested):
        errors.append({'code': 'P2_MOVE', 'detail': 'Duplicate or malformed move intent'})
    for name in requested:
        if name not in old_index:
            errors.append({'code': 'P2_MOVE', 'detail': 'Move target does not exist in accepted map: '+str(name)})
    # Any explicitly introduced entities/connections are a compound edit, not
    # safe to drop while honoring only the displacement portion.
    if set(new_index) != set(old_index):
        errors.append({'code': 'P2_COMPOUND', 'detail': 'Move response also creates/deletes regions; split into separate turns'})
    for name, old_room in old_index.items():
        current = new_index.get(name)
        if current is None:
            continue
        old_objects = {x.get('object_id') for x in old_room.get('objects') or [] if isinstance(x, dict)}
        new_objects = {x.get('object_id') for x in current.get('objects') or [] if isinstance(x, dict)}
        if old_objects != new_objects:
            errors.append({'code': 'P2_COMPOUND', 'detail': 'Move response also creates/deletes objects in '+name})
    for key in ('connections', 'pending_rooms', 'pending_connections', 'blocked_connections'):
        # Connection changes resulting from a move are resolved downstream;
        # user-authored connection changes need a separate explicit operation.
        if incoming.get(key, []) != old.get(key, []):
            errors.append({'code': 'P2_COMPOUND', 'detail': 'Move response also edits '+key})
    if incoming.get('global_space') != old.get('global_space'):
        errors.append({'code': 'P2_COMPOUND', 'detail': 'Move response also edits global_space'})
    return old, errors
