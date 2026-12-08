"""Post-layout contract for explicitly specified local additions.

This validator does not change candidate state. It prevents accepting a
geometrically valid but semantically different position or parent. It only
covers the narrow, fully specified grammar in grounded_edit_integrity.
"""
from __future__ import annotations

from services.grounded_edit_integrity import _spec, norm, walk


def _near(actual, expected):
    try:
        return abs(float(actual) - float(expected)) <= 1e-8
    except (TypeError, ValueError, OverflowError):
        return False


def check_local_edit(instruction: str, candidate: dict) -> list[tuple[str, str]]:
    spec = _spec(instruction)
    if spec is None or spec['op'] not in ('add_nested', 'add_object'):
        return []
    rooms = list(walk((candidate or {}).get('rooms') or []))
    parents = [r for r in rooms if norm(r.get('name')) == norm(spec['parent'])]
    if len(parents) != 1:
        return [('LOCAL_EDIT_TARGET', 'Requested container is not uniquely present in the candidate')]
    parent = parents[0]
    if spec['op'] == 'add_nested':
        children = [r for r in rooms if norm(r.get('name')) == norm(spec['name'])]
        expected = [r for r in parent.get('nested_rooms') or []
                    if norm(r.get('name')) == norm(spec['name'])]
        if len(children) != 1 or len(expected) != 1 or children[0] is not expected[0]:
            return [('LOCAL_EDIT_PARENT', 'Nested room is absent, duplicated, or attached to the wrong parent')]
        entity = expected[0]
    else:
        # Do not silently relocate objects: compare exact footprint in the specified parent.
        expected = [o for o in parent.get('objects') or []
                    if norm(o.get('object_class')) == norm(spec['class'])
                    and all(_near(o.get(field), spec[key]) for field, key in
                            (('width', 'w'), ('height', 'h'), ('position_x', 'x'), ('position_y', 'y')))]
        if len(expected) != 1:
            return [('LOCAL_EDIT_OBJECT', 'Requested object footprint or local coordinates were not preserved')]
        # Reject duplicates at that exact placement in other rooms.
        identical = [o for r in rooms for o in r.get('objects') or []
                     if norm(o.get('object_class')) == norm(spec['class'])
                     and all(_near(o.get(field), spec[key]) for field, key in
                             (('width', 'w'), ('height', 'h'), ('position_x', 'x'), ('position_y', 'y')))]
        if len(identical) != 1:
            return [('LOCAL_EDIT_OBJECT', 'Explicit object placement was duplicated')]
        return []
    if any(not _near(entity.get(field), spec[key]) for field, key in
           (('width', 'w'), ('height', 'h'), ('position_x', 'x'), ('position_y', 'y'))):
        return [('LOCAL_EDIT_GEOMETRY', 'Nested room dimensions or local coordinates differ from the instruction')]
    return []
