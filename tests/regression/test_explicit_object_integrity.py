from copy import deepcopy
from services.explicit_object_integrity import (
    guard_explicit_object, parse_explicit_object, preserve_unrelated_relations,
    repair_explicit_object,
)

PROMPT = "Coloca una mesa rectangular de 2 por 1 metros dentro de la sala de reuniones, en posición local (1,1)."


def _previous():
    return {"global_space": {"name": "Centro", "width": 30, "height": 30},
            "rooms": [
                {"name": "sala de reuniones", "position_x": 4, "position_y": 17, "width": 5,
                 "height": 4, "objects": [], "spatial_relation": None},
                {"name": "sala de espera", "position_x": 8, "position_y": 2,
                 "width": 5, "height": 5, "objects": [],
                 "spatial_relation": {"reference_room": "recepción", "direction": "east", "gap": 0}},
                {"name": "oficina", "position_x": 2, "position_y": 7,
                 "width": 4, "height": 4, "objects": [],
                 "spatial_relation": {"reference_room": "recepción", "direction": "north", "gap": 0}},
            ], "connections": [], "pending_rooms": [], "pending_connections": []}


def test_repairs_missing_table_and_preserves_unrelated_relations():
    before = _previous()
    generated = deepcopy(before)
    generated["rooms"][1]["spatial_relation"] = None
    generated["rooms"][2]["spatial_relation"] = None
    reconstructed = preserve_unrelated_relations(before, generated, PROMPT)
    corrected, status = repair_explicit_object(before, reconstructed, PROMPT)
    assert status["status"] == "applied"
    assert corrected["rooms"][1]["spatial_relation"] == before["rooms"][1]["spatial_relation"]
    assert corrected["rooms"][2]["spatial_relation"] == before["rooms"][2]["spatial_relation"]
    assert corrected["rooms"][0]["objects"] == [{
        "object_id": "mesa_1", "object_class": "mesa", "navigable": False,
        "position_x": 1., "position_y": 1., "width": 2., "height": 1.,
        "shape": "rectangle", "orientation": 0.0,
    }]
    assert guard_explicit_object(PROMPT, corrected) == []
    assert guard_explicit_object(PROMPT, generated)
    assert before["rooms"][0]["objects"] == []


def test_idempotent_when_object_already_present():
    before = _previous()
    first, _ = repair_explicit_object(before, before, PROMPT)
    second, status = repair_explicit_object(first, first, PROMPT)
    assert status["status"] == "already_present"
    assert first == second


def test_never_invents_missing_dimensions_or_coordinates():
    assert parse_explicit_object("Añade una mesa a la sala de reuniones") is None
    before = _previous()
    after, status = repair_explicit_object(before, before, "Añade una mesa a la sala de reuniones")
    assert status["status"] == "not_applicable"
    assert after == before


def test_out_of_bounds_is_not_forged_as_valid():
    prompt = "Coloca una mesa rectangular de 9 por 1 metros dentro de la sala de reuniones, en posición local (1,1)."
    before = _previous()
    after, status = repair_explicit_object(before, before, prompt)
    assert status["status"] == "outside_room"
    assert guard_explicit_object(prompt, after)


def test_explicit_room_changes_are_not_undone():
    before = _previous()
    changed = deepcopy(before)
    changed["rooms"][1]["spatial_relation"] = None
    out = preserve_unrelated_relations(before, changed, "Desvincula la sala de espera de recepción")
    assert out["rooms"][1]["spatial_relation"] is None


def test_changed_coordinates_dont_restore_stale_relations():
    before = _previous()
    changed = deepcopy(before)
    changed["rooms"][1]["spatial_relation"] = None
    changed["rooms"][1]["position_x"] += 2
    out = preserve_unrelated_relations(before, changed, "Coloca una mesa en otra sala")
    assert out["rooms"][1]["spatial_relation"] is None
