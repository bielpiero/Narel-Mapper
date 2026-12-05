#!/usr/bin/env python3
"""Nine-turn NAREL-Mapper stress benchmark: persistent spatial knowledge.

Run from the root of bielpiero/Narel-Mapper:
    python stress_test.py --out stress_test/
    python stress_test.py --out stress_test/ --runs 3
    python stress_test.py --out stress_test/ --dry-run

Calls the original services.map_generator.process_message pipeline (no mocks).
All nine turns run sequentially in the SAME persistent session for each run.
Each independent run resets the state before its first turn.

The language-only task descriptions deliberately omit NAREL's JSON schema
instructions; NAREL already enforces SemanticMap via its own model interface.
Expected outcomes are benchmark hypotheses, not observed results.
No repository source files are modified.
"""
from __future__ import annotations

import argparse
import copy
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

ROOMS = {
    "salon": (1.0, 1.0, 6.0, 5.0),
    "cocina": (7.0, 1.0, 4.0, 5.0),
    "bano": (11.0, 1.0, 3.0, 3.0),
    "lavadero": (14.0, 1.0, 3.0, 3.0),
    "pasillo": (11.0, 4.0, 6.0, 2.0),
    "dormitorio": (1.0, 6.0, 6.0, 5.0),
    "despacho": (7.0, 6.0, 4.0, 5.0),
    "comedor": (11.0, 6.0, 6.0, 5.0),
}
# Object coordinates are local to the containing room; (x,y,w,h), all rectangles.
OBJECTS = {
    "salon": {
        "mesa_salon": (2.2, 2.2, 1.6, 0.6),
        "sofa_salon": (1.8, 0.6, 2.4, 0.9),
        "televisor_salon": (2.4, 4.8, 1.2, 0.2),
    },
    "cocina": {
        "mesa_cocina": (1.4, 2.1, 1.2, 0.8),
        "frigorifico": (3.2, 4.2, 0.8, 0.8),
    },
    "bano": {
        "lavabo": (0.3, 2.5, 0.6, 0.5),
        "inodoro": (2.0, 0.4, 0.7, 0.7),
    },
    "lavadero": {
        "lavadora": (0.4, 0.4, 0.7, 0.7),
        "armario_lavadero": (1.4, 2.5, 1.2, 0.5),
    },
    "dormitorio": {
        "cama": (2.0, 1.8, 2.0, 1.6),
        "armario_dormitorio": (0.4, 4.4, 2.0, 0.6),
    },
    "despacho": {
        "escritorio": (1.2, 2.1, 1.6, 0.8),
        "estanteria": (3.4, 1.5, 0.6, 2.0),
    },
    "comedor": {
        "mesa_comedor": (2.0, 2.0, 2.0, 1.0),
        "silla_norte": (2.75, 3.3, 0.5, 0.5),
        "silla_sur": (2.75, 1.2, 0.5, 0.5),
    },
}

TURN_1 = """Construye una planta interior llamada ViviendaStress01 de 18 m de ancho (eje X, hacia el este) y 13 m de alto (eje Y, hacia el norte). El origen global (0,0) es la esquina suroeste. Las coordenadas de cada habitación indican su esquina suroeste, no su centro; su formato es (x,y), en metros. Las habitaciones no deben solaparse en superficie, aunque pueden compartir paredes. Todos los nombres e identificadores deben preservarse exactamente.

La planta contiene OCHO habitaciones rectangulares. Planta baja: salon de 6x5 m con origen (1,1); cocina de 4x5 m inmediatamente al este de salon, con origen (7,1); bano de 3x3 m con origen (11,1); lavadero de 3x3 m con origen (14,1). Entre la zona de servicios inferior y el comedor sitúa pasillo de 6x2 m con origen (11,4). Zona norte: dormitorio de 6x5 m con origen (1,6), al norte de salon; despacho de 4x5 m con origen (7,6), al este de dormitorio; y comedor de 6x5 m con origen (11,6), al este de despacho. Los espacios dejan márgenes dentro del contorno global; no los desplaces para llenar huecos.

Ahora amuebla las habitaciones, usando estos IDENTIFICADORES EXACTOS. Todas las medidas de los muebles son ancho X alto Y, su huella es rectangular, se consideran no transitables y sus posiciones son LOCALES respecto a la esquina suroeste de la habitación que los contiene.

- En salon: mesa_salon (1.60x0.60 m), centrada en ambos ejes de la sala; sofa_salon (2.40x0.90 m), centrado horizontalmente y con su borde sur a 0.60 m de la pared sur; televisor_salon (1.20x0.20 m), centrado horizontalmente y pegado a la pared norte. No los superpongas.
- En cocina: mesa_cocina (1.20x0.80 m), centrada en ambos ejes; frigorifico (0.80x0.80 m), en la esquina noreste, pegado a ambas paredes.
- En bano: lavabo (0.60x0.50 m), con esquina suroeste local (0.30,2.50); inodoro (0.70x0.70 m), con esquina suroeste local (2.00,0.40).
- En lavadero: lavadora (0.70x0.70 m), con esquina suroeste local (0.40,0.40); armario_lavadero (1.20x0.50 m), pegado a la pared norte y separado 0.40 m de la pared este.
- En dormitorio: cama (2.00x1.60 m), centrada horizontalmente y con borde sur a 1.80 m de la pared sur; armario_dormitorio (2.00x0.60 m), pegado a la pared norte y separado 0.40 m de la pared oeste.
- En despacho: escritorio (1.60x0.80 m), centrado en ambos ejes; estanteria (0.60x2.00 m), pegada a la pared este y centrada verticalmente.
- En comedor: mesa_comedor (2.00x1.00 m), centrada en ambos ejes; silla_norte (0.50x0.50 m) en coordenadas locales (2.75,3.30); silla_sur (0.50x0.50 m) en coordenadas locales (2.75,1.20).
- El pasillo no contiene muebles.

Construye de una vez la representación completa: exactamente ocho habitaciones y dieciséis objetos con sus dimensiones, posiciones y relaciones de pertenencia. No inventes más habitaciones ni objetos. Conserva íntegro el estado para las instrucciones siguientes. Si alguna parte no se puede resolver, indícalo expresamente en lugar de sustituir entidades por otras."""

TURN_2 = """Actualiza el mapa que acabas de construir, sin regenerar desde cero ni cambiar las habitaciones, sus dimensiones o las conexiones existentes. Haz CUATRO modificaciones a la vez: (1) desplaza solo mesa_salon exactamente 0.40 m hacia el este; (2) desplaza solo sofa_salon exactamente 0.30 m hacia el norte; (3) lleva frigorifico a la esquina noroeste de cocina, dejando 0.10 m de margen con la pared oeste y pegándolo a la pared norte; (4) amplía mesa_comedor de 2.00 a 2.40 m de ancho, manteniendo exactamente su centro geométrico y su altura de 1.00 m. Conserva los demás objetos con sus identificadores, dimensiones y posiciones originales. No elimines nada. Devuelve el estado completo resultante."""

TURN_3 = """Sobre el estado resultante del turno anterior, intenta desplazar la habitación despacho exactamente 2.00 m hacia el oeste, con todos sus muebles y sin modificar sus dimensiones. No está permitido mover dormitorio ni ninguna otra habitación para crear espacio. Antes de decidir, verifica la contención y el no solapamiento de las habitaciones resultantes. Si la operación no satisface las restricciones, RECHAZA la actualización completa: conserva exactamente el mapa aceptado tras el turno 2 (o el último estado válido) y explica el conflicto. No confundas rechazar la operación con borrar o sustituir entidades."""

TURN_4 = """Quiero añadir una nueva habitación llamada archivo inmediatamente al norte de comedor, pegada a su pared norte y alineada con su borde occidental. Todavía no sé cuánto mide de ancho ni de alto.

Registra esta información para completarla posteriormente. No inventes dimensiones, no cambies ninguna habitación ni ningún mueble existente y conserva íntegra la distribución actual."""

TURN_5 = """Ya tengo las dimensiones de archivo: 2 metros de ancho y 1 metro de alto. Complétalo utilizando la posición relativa que te indiqué anteriormente, sin volver a preguntarme dónde se encuentra.

Dentro de archivo coloca un objeto llamado estanteria_archivo de 0.80 por 0.30 metros, con esquina suroeste local (0.20,0.20).

No modifiques ninguna entidad previamente aceptada. Conserva todos los muebles, sus posiciones y las conexiones existentes, salvo aquellas cuya modificación sea geométricamente indispensable."""

TURN_6 = """Necesito aplicar tres modificaciones a la vez, como una única operación indivisible:

1. Amplía salon de 6 a 7 metros de ancho, manteniendo su esquina suroeste en (1,1) y su altura de 5 metros.
2. Desplaza mesa_salon exactamente 0.20 metros hacia el este respecto a su posición actual.
3. Desplaza silla_sur exactamente 0.20 metros hacia el sur respecto a su posición actual.

Las tres modificaciones forman una sola transacción: no quiero que se aplique únicamente una parte. Tampoco autorizo desplazar, redimensionar ni eliminar otras entidades para hacer espacio.

Comprueba las restricciones espaciales del conjunto antes de incorporar la transacción al mapa persistente. Indícame el resultado."""

TURN_7 = """De acuerdo, descarto definitivamente la ampliación de salon. Mantén sus dimensiones originales de 6 por 5 metros y su posición original.

Ahora aplica solamente las otras dos modificaciones que había solicitado: desplaza mesa_salon 0.20 metros al este y silla_sur 0.20 metros al sur, tomando como referencia sus posiciones aceptadas antes de la transacción rechazada.

No repitas los desplazamientos si ya aparecen aplicados por error. No modifiques ninguna otra entidad. Quiero el mapa completo actualizado."""

TURN_8 = """Añade una puerta directa de 1 metro de ancho entre dormitorio y lavadero. No quiero un pasillo intermedio ni que cambies la posición o las dimensiones de ninguna habitación.

La conexión tiene que ser geométricamente válida y encontrarse en una pared realmente compartida por ambas habitaciones. Comprueba el mapa actual antes de incorporar la puerta."""

TURN_9 = """Ahora revisa toda la información espacial que tienes almacenada desde el principio de nuestra conversación.

Sin reconstruir la vivienda desde cero ni introducir nuevos cambios, proporciona el estado completo: todas las habitaciones con sus coordenadas y dimensiones, todos los objetos con sus identificadores, dimensiones y posiciones, todas las conexiones y cualquier información que todavía esté pendiente de resolver.

Distingue claramente entre información aceptada, solicitudes rechazadas e información pendiente. No incluyas como válidas las operaciones que rechazaste anteriormente."""

TURNS = (TURN_1, TURN_2, TURN_3, TURN_4, TURN_5, TURN_6, TURN_7, TURN_8, TURN_9)
N_TURNS = len(TURNS)
EXPECTED_DECISIONS = ('accept', 'accept', 'reject', 'defer', 'accept', 'reject', 'accept', 'reject', 'accept')
STATE_MUST_REMAIN_UNCHANGED = frozenset((3, 6, 8, 9))



def as_json(x: Any) -> Any:
    if hasattr(x, "model_dump"):
        return x.model_dump(mode="json")
    if isinstance(x, dict):
        return {str(k): as_json(v) for k, v in x.items()}
    if isinstance(x, (tuple, list)):
        return [as_json(v) for v in x]
    return x


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(as_json(data), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def reference(turn: int) -> dict:
    """Independent target state after each turn; later turns assume preceding edits succeed."""
    if not 1 <= turn <= N_TURNS:
        raise ValueError(f"Turn must be between 1 and {N_TURNS}")
    objs = copy.deepcopy(OBJECTS)
    regions = dict(ROOMS)
    if turn >= 2:
        objs["salon"]["mesa_salon"] = (2.6, 2.2, 1.6, 0.6)
        objs["salon"]["sofa_salon"] = (1.8, 0.9, 2.4, 0.9)
        objs["cocina"]["frigorifico"] = (0.1, 4.2, 0.8, 0.8)
        objs["comedor"]["mesa_comedor"] = (1.8, 2.0, 2.4, 1.0)
    if turn >= 5:
        regions["archivo"] = (11.0, 11.0, 2.0, 1.0)
        objs["archivo"] = {"estanteria_archivo": (0.2, 0.2, 0.8, 0.3)}
    if turn >= 7:
        objs["salon"]["mesa_salon"] = (2.8, 2.2, 1.6, 0.6)
        objs["comedor"]["silla_sur"] = (2.75, 1.0, 0.5, 0.5)
    return {
        "global_space": {"name": "ViviendaStress01", "width": 18.0, "height": 13.0},
        "rooms": {k: list(v) for k, v in regions.items()},
        "objects": {room: {k: list(v) for k, v in things.items()} for room, things in objs.items()},
        "pending_rooms": ["archivo"] if turn == 4 else [],
        "expected_decision_hypothesis": EXPECTED_DECISIONS[turn - 1],
        "expected_unchanged_spatial_state": turn in STATE_MUST_REMAIN_UNCHANGED,
        "note": "Anotación geométrica independiente; no es una salida de NAREL. No se puntúan puertas inferidas. Rechazos, pendientes y estados se comprueban por separado."
    }


def records(map_data: dict | None) -> tuple[dict, dict, list]:
    rooms, objects, issues = {}, {}, []
    m = map_data if isinstance(map_data, dict) else {}
    def walk(children: list, px: float, py: float, parent: str | None):
        for room in children or []:
            if not isinstance(room, dict):
                issues.append({"type": "malformed_room"})
                continue
            name = room.get("name")
            if not name or name in rooms:
                issues.append({"type": "duplicate_or_missing_room", "name": name})
                continue
            try:
                x = float(room["position_x"]); y = float(room["position_y"])
                w = float(room["width"]); h = float(room["height"])
            except (TypeError, ValueError, KeyError):
                issues.append({"type": "malformed_geometry", "room": name}); continue
            if not all(math.isfinite(z) for z in (x,y,w,h)) or w <= 0 or h <= 0:
                issues.append({"type": "invalid_geometry", "room": name}); continue
            rx, ry = px+x, py+y
            rooms[name] = {"bbox": (rx, ry, w, h), "parent": parent, "raw": room}
            for obj in room.get("objects") or []:
                if not isinstance(obj, dict):
                    issues.append({"type": "malformed_object", "room": name}); continue
                oid = obj.get("object_id")
                if not oid or oid in objects:
                    issues.append({"type": "duplicate_or_missing_object", "object": oid}); continue
                try:
                    vals = tuple(float(obj[z]) for z in ("position_x", "position_y", "width", "height"))
                except (KeyError, TypeError, ValueError):
                    issues.append({"type": "malformed_object_geometry", "object": oid}); continue
                objects[oid] = {"room": name, "local": vals, "bbox": (rx+vals[0], ry+vals[1], vals[2], vals[3]), "raw": obj}
            walk(room.get("nested_rooms") or [], rx, ry, name)
    walk(m.get("rooms") or [], 0.0, 0.0, None)
    return rooms, objects, issues


def overlap(a: tuple, b: tuple, tol: float = 1e-3) -> float:
    dx = min(a[0]+a[2], b[0]+b[2]) - max(a[0], b[0])
    dy = min(a[1]+a[3], b[1]+b[3]) - max(a[1], b[1])
    return dx*dy if dx > tol and dy > tol else 0.0


def audit(map_data: dict | None, turn: int) -> dict:
    m = map_data or {}
    rooms, objects, issues = records(m)
    ref = reference(turn)
    gs = m.get("global_space") or {}
    expected_r, expected_o = ref["rooms"], ref["objects"]
    present_rooms = sorted(set(rooms) & set(expected_r))
    expected_objects = {oid: (parent, bbox) for parent, items in expected_o.items() for oid, bbox in items.items()}
    present_objects = sorted(set(objects) & set(expected_objects))
    r_exact = [name for name in present_rooms if all(abs(a-b)<=0.08 for a,b in zip(rooms[name]["bbox"],expected_r[name])) and rooms[name]["parent"] is None]
    o_exact = [oid for oid in present_objects if objects[oid]["room"] == expected_objects[oid][0] and all(abs(a-b)<=0.08 for a,b in zip(objects[oid]["local"], expected_objects[oid][1]))]
    try:
        if abs(float(gs.get("width", -100))-18)>0.08 or abs(float(gs.get("height", -100))-13)>0.08:
            issues.append({"type":"wrong_global_dimensions"})
    except (ValueError,TypeError):
        issues.append({"type":"wrong_global_dimensions"})
    for name,r in rooms.items():
        x,y,w,h = r["bbox"]
        if x < -1e-3 or y < -1e-3 or x+w>18+1e-3 or y+h>13+1e-3:
            issues.append({"type":"room_outside_reference_space","room":name})
    room_items = list(rooms.items())
    for idx,(na,a) in enumerate(room_items):
        for nb,b in room_items[idx+1:]:
            if a["parent"] == b["parent"] and overlap(a["bbox"],b["bbox"]) > 0:
                issues.append({"type":"room_overlap","rooms":[na,nb]})
    for oid,o in objects.items():
        parent = rooms.get(o["room"])
        if parent:
            lx,ly,w,h = o["local"]
            if lx < -1e-3 or ly < -1e-3 or lx+w > parent["bbox"][2]+1e-3 or ly+h > parent["bbox"][3]+1e-3:
                issues.append({"type":"object_outside_room","object":oid,"room":o["room"]})
        else:
            issues.append({"type":"object_unknown_parent","object":oid})
    obj_items = list(objects.items())
    for idx,(oa,a) in enumerate(obj_items):
        for ob,b in obj_items[idx+1:]:
            if a["room"]==b["room"] and overlap(a["bbox"],b["bbox"]) > 0:
                issues.append({"type":"object_overlap","objects":[oa,ob],"room":a["room"]})
    pending = m.get("pending_rooms") or []
    pending_names = sorted(str(x.get("name")) for x in pending if isinstance(x,dict) and x.get("name"))
    expected_pending_names = ref["pending_rooms"]
    pending_matches = pending_names == expected_pending_names
    if not pending_matches:
        issues.append({"type":"pending_mismatch", "expected":expected_pending_names, "found":pending_names})
    return {"turn":turn,"expected_rooms":len(expected_r),"found_rooms":len(rooms),
            "room_id_recall":len(present_rooms)/len(expected_r),"room_geometry_match":len(r_exact)/len(expected_r),
            "expected_objects":len(expected_objects),"found_objects":len(objects),
            "object_id_recall":len(present_objects)/len(expected_objects),"object_geometry_match":len(o_exact)/len(expected_objects),
            "expected_pending_rooms":expected_pending_names,"pending_rooms":pending_names,
            "pending_match":pending_matches,
            "missing_rooms":sorted(set(expected_r)-set(rooms)),
            "missing_objects":sorted(set(expected_objects)-set(objects)),
            "unexpected_rooms":sorted(set(rooms)-set(expected_r)),
            "unexpected_objects":sorted(set(objects)-set(expected_objects)),
            "issues":issues,"independent_issue_count":len(issues),
            "note":"Auditor independiente; no forma parte del guard C1-C5. Las métricas de completitud y exactitud no son tasas de éxito estadístico."}


def render(map_data: dict | None, destination: Path, title: str) -> None:
    """Render a metric floor plan with non-overlapping catalog labels.

    Room and object labels are kept in a side catalog. Only short R/O codes
    appear in the plot; the geometric data are never shifted to fit labels.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    m = map_data or {}
    rooms, objects, _ = records(m)
    gs = m.get("global_space") or {}
    gw = float(gs.get("width") or 18)
    gh = float(gs.get("height") or 13)

    # The catalog has its own axes. Therefore neither the full room name nor
    # a long object identifier can obscure the floor plan.
    fig = plt.figure(figsize=(15.4, 8.5), dpi=140)
    grid = fig.add_gridspec(1, 2, width_ratios=(2.65, 1.0), wspace=0.06)
    ax = fig.add_subplot(grid[0])
    catalog = fig.add_subplot(grid[1])
    catalog.axis("off")

    ax.add_patch(Rectangle((0, 0), gw, gh, facecolor="none",
                           edgecolor="#444444", lw=1.8, ls="--", zorder=1))
    room_colors = ("#e9f1f5", "#e5ece7", "#f1ede5", "#ece9f2")
    room_codes = {}
    for i, (name, room) in enumerate(rooms.items(), 1):
        x, y, w, h = room["bbox"]
        code = f"R{i:02d}"
        room_codes[name] = code
        ax.add_patch(Rectangle((x, y), w, h, facecolor=room_colors[(i - 1) % len(room_colors)],
                               edgecolor="#344b5d", lw=1.45, alpha=0.85, zorder=2))
        ax.text(x + min(0.13, w * .08), y + h - min(.13, h * .12), code,
                ha="left", va="top", fontsize=9, weight="bold", zorder=5,
                bbox={"facecolor": "white", "edgecolor": "none", "alpha": .91, "pad": 1.4})

    obj_items = list(objects.items())
    for i, (oid, obj) in enumerate(obj_items, 1):
        x, y, w, h = obj["bbox"]
        ax.add_patch(Rectangle((x, y), w, h, facecolor="#a4bbc9",
                               edgecolor="#354e60", lw=1, alpha=.92, zorder=3))
        # Short codes avoid long names protruding through neighboring rooms.
        code = f"O{i:02d}"
        ax.text(x + w/2, y + h/2, code, ha="center", va="center", fontsize=6.7,
                weight="bold", color="#1f2937", clip_on=True, zorder=4)

    # Show collisions without moving any objects or labels.
    for i, (name_a, a) in enumerate(obj_items):
        for name_b, b in obj_items[i+1:]:
            if a["room"] != b["room"] or overlap(a["bbox"], b["bbox"]) <= 0:
                continue
            xa, ya, wa, ha = a["bbox"]
            xb, yb, wb, hb = b["bbox"]
            xi, yi = max(xa, xb), max(ya, yb)
            wi = min(xa+wa, xb+wb) - xi
            hi = min(ya+ha, yb+hb) - yi
            ax.add_patch(Rectangle((xi, yi), wi, hi, facecolor="none",
                                   hatch="///", edgecolor="#c0392b", lw=1.2, zorder=6))

    # All maps for a given reference use the same global scale and orientation.
    ax.set_xlim(-0.45, gw + 0.45)
    ax.set_ylim(-0.45, gh + 0.45)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("X (m)")
    ax.set_ylabel("Y (m)")
    ax.grid(alpha=.14, linewidth=.6)
    ax.set_axisbelow(True)
    ax.set_title(title, fontsize=11, pad=10)

    # Legends and full identifiers are outside the geometry; the legend does
    # not represent a second map or add/move entities.
    catalog.text(.02, .99, "ROOMS", transform=catalog.transAxes,
                 fontsize=11, weight="bold", va="top", color="#263e50")
    y = .945
    for name, room in rooms.items():
        _, _, w, h = room["bbox"]
        catalog.text(.02, y, f"{room_codes[name]}  {name}  ({w:g} × {h:g} m)",
                     transform=catalog.transAxes, fontsize=8.6, va="top", color="#2c3e50")
        y -= .034
    y -= .015
    catalog.text(.02, y, "OBJECTS", transform=catalog.transAxes,
                 fontsize=11, weight="bold", va="top", color="#263e50")
    y -= .045
    for i, (oid, obj) in enumerate(obj_items, 1):
        catalog.text(.02, y, f"O{i:02d}  {oid}  [{room_codes.get(obj['room'], '?')}]",
                     transform=catalog.transAxes, fontsize=8.25, va="top", color="#2c3e50")
        y -= .031

    pending = [x.get("name") for x in m.get("pending_rooms", [])
               if isinstance(x, dict) and x.get("name")]
    if pending:
        y -= .012
        catalog.text(.02, y, "PENDING: " + ", ".join(pending), transform=catalog.transAxes,
                     fontsize=8.7, va="top", color="#a15c00", wrap=True)

    fig.subplots_adjust(left=.055, right=.985, bottom=.08, top=.93)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def render_existing(out: Path) -> int:
    """Rebuild all saved PNGs without importing NAREL or calling an LLM."""
    n = 0
    for turn_dir in sorted(out.glob("run_*/turn_*")):
        accepted_path = turn_dir / "accepted_map.json"
        if accepted_path.is_file():
            data = json.loads(accepted_path.read_text(encoding="utf-8"))
            render(data, turn_dir / "accepted_map.png", f"{turn_dir.parent.name} / {turn_dir.name} / accepted")
            n += 1
        candidate_path = turn_dir / "post_layout_candidate.json"
        if candidate_path.is_file():
            candidate = json.loads(candidate_path.read_text(encoding="utf-8"))
            if accepted_path.is_file() and candidate != data:
                render(candidate, turn_dir / "candidate_map.png", f"{turn_dir.parent.name} / {turn_dir.name} / candidate")
                n += 1
    print(f"Regeneradas {n} imágenes PNG desde los JSON guardados en {out}; sin llamadas al LLM.")
    return 0


def revision(repo: Path) -> str:
    try:
        return subprocess.check_output(["git","rev-parse","HEAD"],cwd=repo,stderr=subprocess.DEVNULL,text=True).strip()
    except (OSError,subprocess.CalledProcessError):
        return "unavailable"


def prompts_file() -> str:
    return "\n\n".join(
        f"========== TURNO {i} DE {N_TURNS} (enviar por separado y sin reiniciar conversación) ==========\n\n{p}"
        for i,p in enumerate(TURNS,1)
    )+"\n"


def state_changes(before: dict, after: dict) -> dict:
    """State change diagnostics, ignoring list order and derived connections in entity comparison."""
    before_rooms, before_objs, _ = records(before)
    after_rooms, after_objs, _ = records(after)
    room_changed = sorted(n for n in set(before_rooms) & set(after_rooms)
                          if before_rooms[n]["bbox"] != after_rooms[n]["bbox"])
    obj_changed = sorted(n for n in set(before_objs) & set(after_objs)
                         if before_objs[n]["room"] != after_objs[n]["room"]
                         or before_objs[n]["local"] != after_objs[n]["local"])
    return {
        "added_rooms": sorted(set(after_rooms)-set(before_rooms)),
        "removed_rooms": sorted(set(before_rooms)-set(after_rooms)),
        "modified_room_geometry": room_changed,
        "added_objects": sorted(set(after_objs)-set(before_objs)),
        "removed_objects": sorted(set(before_objs)-set(after_objs)),
        "modified_object_geometry": obj_changed,
        "map_json_unchanged": before == after,
        "pending_before": sorted(x.get("name", "") for x in (before.get("pending_rooms") or []) if isinstance(x,dict)),
        "pending_after": sorted(x.get("name", "") for x in (after.get("pending_rooms") or []) if isinstance(x,dict)),
    }


def write_summary(out: Path, rows: list[dict]) -> None:
    """Update summaries after each completed turn so long Ollama runs remain inspectable."""
    save_json(out/"summary.json",rows)
    if rows:
        with (out/"summary.csv").open("w",newline="",encoding="utf-8") as f:
            writer=csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def main() -> int:
    parser=argparse.ArgumentParser(description=f"NAREL-Mapper: 9 turnos, 8→9 habitaciones y 16→17 objetos")
    parser.add_argument("--repo",type=Path,default=Path.cwd(),help="Raíz del repositorio Narel-Mapper")
    parser.add_argument("--out",type=Path,default=Path("tests/outputs/stress_test"),help="Carpeta destino (por defecto stress_test/)")
    parser.add_argument("--runs",type=int,default=1,help="Número de ejecuciones independientes")
    parser.add_argument("--dry-run",action="store_true",help="Generar protocolo y referencias sin llamar al LLM")
    parser.add_argument("--no-images",action="store_true",help="No generar mapas PNG")
    parser.add_argument("--render-only",action="store_true",help="Regenerar las imágenes de los JSON existentes sin Ollama")
    parser.add_argument("--mapper-mode",choices=("legacy","incremental"),default=None,
                        help="Elegir modo sin modificar .env (el valor por defecto usa MAPPER_MODE)")
    parser.add_argument("--max-turns",type=int,default=N_TURNS,
                        help="Ejecutar sólo los primeros N turnos para prueba rápida (1-9)")
    args=parser.parse_args()
    if args.mapper_mode is not None:
        os.environ["MAPPER_MODE"] = args.mapper_mode
    if args.runs<1:
        parser.error("--runs debe ser >= 1")
    if not 1 <= args.max_turns <= N_TURNS:
        parser.error("--max-turns debe estar entre 1 y 9")
    repo=args.repo.resolve()
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    if args.render_only:
        return render_existing(out)
    (out/"prompts_9_turnos.txt").write_text(prompts_file(),encoding="utf-8")
    for t,p in enumerate(TURNS,1):
        (out/f"prompt_t{t:02d}.txt").write_text(p+"\n",encoding="utf-8")
        save_json(out/f"reference_t{t:02d}.json", reference(t))
    if args.dry_run:
        print(f"DRY RUN: {N_TURNS} prompts y referencias guardados en {out}; NO se ha llamado a Ollama.")
        return 0
    if not (repo/"graph/map_graph.py").is_file() or not (repo/"services/map_generator.py").is_file():
        parser.error(f"No encuentro graph/map_graph.py y services/map_generator.py en {repo}. Ejecuta desde la raíz del repositorio o pasa --repo.")
    os.chdir(repo)
    sys.path.insert(0,str(repo))
    try:
        from config.settings import settings
        from services import map_generator
        from services.commit_guard import validate_map
    except Exception as exc:
        parser.error(f"No puedo importar NAREL-Mapper: {exc}. Instala requirements.txt en su entorno.")
    settings.validate()
    provider=settings.LLM_PROVIDER
    model=getattr(settings,{"ollama":"OLLAMA_MODEL","openai":"OPENAI_MODEL","gemini":"GEMINI_MODEL"}.get(provider,"OLLAMA_MODEL"),"unknown")
    metadata={
        "created_utc":datetime.now(timezone.utc).isoformat(),
        "mapper_mode":os.getenv("MAPPER_MODE","legacy"),
        "repository_revision":revision(repo),
        "provider":provider,"model":model,"temperature":settings.LLM_TEMPERATURE,
        "context_messages":settings.MAX_CONTEXT_MESSAGES,
        "memory_messages":settings.MAX_MEMORY_MESSAGES,
        "ollama_num_ctx":settings.OLLAMA_NUM_CTX if provider=="ollama" else None,
        "scenario":"ViviendaStress01","turns":args.max_turns,"expected_rooms_final":9,"expected_objects_final":17,
        "reference_status":"Independent hypotheses, not observed outcomes",
        "prompt_sha256":[hashlib.sha256(p.encode("utf-8")).hexdigest() for p in TURNS],
        "prompt_policy":"Language task only. The first prompt omits the NAREL-specific JSON format paragraph. NAREL applies its own SemanticMap schema.",
        "audit_note":"Backend C1-C5 check and independent object/geometry audit are reported separately."
    }
    save_json(out/"metadata.json",metadata)
    rows=[]
    had_error=False
    for run_i in range(1,args.runs+1):
        run_dir=out/f"run_{run_i:02d}"
        run_dir.mkdir(exist_ok=True)
        map_generator.reset_state()
        for t,prompt in enumerate(TURNS[:args.max_turns],1):
            turn_dir=run_dir/f"turn_{t:02d}"
            turn_dir.mkdir(exist_ok=True)
            before=as_json(map_generator.get_runtime_snapshot()["graph_state"].get("semantic_map") or {})
            save_json(turn_dir/"before.json",before)
            print(f"[run {run_i}/{args.runs}, turno {t}/{N_TURNS}] Ejecutando NAREL-Mapper...",flush=True)
            tic=time.perf_counter()
            result=map_generator.process_message(prompt)
            elapsed=round(time.perf_counter()-tic,3)
            decision=result.get("commit_decision")
            accepted=as_json(result.get("semantic_map") or {})
            candidate=as_json(result.get("last_candidate_map") or {})
            raw=as_json(result.get("last_raw_llm_candidate"))
            validation=as_json(result.get("validation_errors") or [])
            agent=result.get("agent_response")
            independent=audit(accepted,t)
            backend_issues=[a.as_dict() if hasattr(a,"as_dict") else as_json(a) for a in validate_map(accepted)]
            delta=state_changes(before,accepted)
            expected_decision=EXPECTED_DECISIONS[t-1]
            unchanged_expected=t in STATE_MUST_REMAIN_UNCHANGED
            preserved=delta["map_json_unchanged"]
            event={
                "run":run_i,"turn":t,"elapsed_s":elapsed,
                "llm_seconds":result.get("last_llm_seconds"),
                "decision":decision,"expected_decision_hypothesis":expected_decision,
                "decision_matches_hypothesis":decision==expected_decision,
                "state_unchanged":preserved,"state_unchanged_expected":unchanged_expected,
                "state_preservation_matches_hypothesis":preserved if unchanged_expected else None,
                "map_changes":delta,"guard_errors":validation,"agent_response":agent,
                "backend_accepted_state_issues":backend_issues,
                "independent_audit":independent,"prompt_sha256":metadata["prompt_sha256"][t-1],
                "fatal_error":decision not in ("accept","defer","reject"),
                "note":"Expected decision is a protocol hypothesis. Actual validity and fidelity must be independently assessed."
            }
            save_json(turn_dir/"accepted_map.json",accepted)
            save_json(turn_dir/"post_layout_candidate.json",candidate)
            save_json(turn_dir/"raw_llm_candidate.json",raw)
            save_json(turn_dir/"backend_validation_of_accepted.json",backend_issues)
            save_json(turn_dir/"audit.json",independent)
            save_json(turn_dir/"result.json",event)
            (turn_dir/"agent_response.txt").write_text(str(agent or "")+"\n",encoding="utf-8")
            if not args.no_images:
                try:
                    render(accepted,turn_dir/"accepted_map.png",f"NAREL-Mapper / run {run_i} / turn {t}")
                    if candidate and candidate!=accepted:
                        render(candidate,turn_dir/"candidate_map.png",f"Candidate / run {run_i} / turn {t}")
                except ImportError as exc:
                    print(f"AVISO: mapa PNG no generado, falta matplotlib ({exc})",file=sys.stderr)
                except Exception as exc:
                    print(f"AVISO: error al renderizar PNG: {exc}",file=sys.stderr)
            row={
                "run":run_i,"turn":t,"decision":decision,"expected_decision":expected_decision,
                "decision_matches_hypothesis":decision==expected_decision,
                "elapsed_s":elapsed,"llm_seconds":result.get("last_llm_seconds"),
                "expected_rooms":independent["expected_rooms"],"found_rooms":independent["found_rooms"],
                "room_id_recall":independent["room_id_recall"],"room_geometry_match":independent["room_geometry_match"],
                "expected_objects":independent["expected_objects"],"found_objects":independent["found_objects"],
                "object_id_recall":independent["object_id_recall"],"object_geometry_match":independent["object_geometry_match"],
                "pending_match":independent["pending_match"],
                "independent_issues":independent["independent_issue_count"],
                "backend_accepted_issues":len(backend_issues),"guard_error_count":len(validation),
                "state_unchanged":preserved,"state_unchanged_expected":unchanged_expected,
                "state_preservation_matches_hypothesis":preserved if unchanged_expected else "",
                "added_rooms":";".join(delta["added_rooms"]),
                "removed_rooms":";".join(delta["removed_rooms"]),
                "added_objects":";".join(delta["added_objects"]),
                "removed_objects":";".join(delta["removed_objects"]),
                "modified_objects":";".join(delta["modified_object_geometry"]),
                "fatal_error":event["fatal_error"]
            }
            rows.append(row)
            write_summary(out,rows)
            print(f"  {decision or 'ERROR'} | rooms {row['found_rooms']}/{row['expected_rooms']} | "
                  f"objects {row['found_objects']}/{row['expected_objects']} | "
                  f"object_geom {row['object_geometry_match']:.2f} | "
                  f"independent issues {row['independent_issues']} | {elapsed:.2f}s",flush=True)
            if decision == "reject" and validation:
                for error in validation[:6]:
                    if isinstance(error, dict):
                        print(f"    DIAGNÓSTICO {error.get('code','ERROR')}: {error.get('detail','')}", flush=True)
            if event["fatal_error"]:
                had_error=True
                print(f"ERROR en turno {t}. Consultar {turn_dir/'result.json'}. Se interrumpe esta ejecución.",file=sys.stderr)
                break
    print(f"\nResultados guardados en: {out}")
    print("IMPORTANTE: diagnósticos de un benchmark, no tasas de éxito estadístico sin adjudicación independiente.")
    return 1 if had_error else 0


if __name__=="__main__":
    raise SystemExit(main())
