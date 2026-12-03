#!/usr/bin/env python3
"""Three-turn NAREL-Mapper stress benchmark (live pipeline, no mocks).

Run from the root of bielpiero/Narel-Mapper:
    python stress_test.py --out stress_test/
    python stress_test.py --out stress_test/ --runs 3
    python stress_test.py --out stress_test/ --dry-run

This measures observed outputs; it does not claim successful construction or
object-level constraint enforcement. No change is made to repository modules.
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

Construye de una vez la representación completa: exactamente ocho habitaciones y dieciséis objetos con sus dimensiones, posiciones y relaciones de pertenencia. No inventes más habitaciones ni objetos. Conserva íntegro el estado para las instrucciones siguientes. Si alguna parte no se puede resolver, indícalo expresamente en lugar de sustituir entidades por otras.

FORMATO DE RESPUESTA OBLIGATORIO EN LOS TRES TURNOS: devuelve un único JSON válido con los campos agent_response (texto), updated_map (mapa completo) y move_intents (null o lista). En updated_map incluye global_space, rooms, connections, pending_rooms, pending_connections y blocked_connections. Cada habitación tiene name, position_x, position_y, width, height, orientation, objects, nested_rooms y spatial_relation; cada mueble tiene object_id, object_class, navigable, position_x, position_y, width, height, shape y orientation. Las coordenadas de objetos son locales a su habitación. Utiliza nombres exactos y números decimales con punto en el JSON. No añadas explicaciones fuera del JSON. Ante una operación imposible, updated_map debe conservar el último estado aceptado y agent_response debe describir el conflicto."""

TURN_2 = """Actualiza el mapa que acabas de construir, sin regenerar desde cero ni cambiar las habitaciones, sus dimensiones o las conexiones existentes. Haz CUATRO modificaciones a la vez: (1) desplaza solo mesa_salon exactamente 0.40 m hacia el este; (2) desplaza solo sofa_salon exactamente 0.30 m hacia el norte; (3) lleva frigorifico a la esquina noroeste de cocina, dejando 0.10 m de margen con la pared oeste y pegándolo a la pared norte; (4) amplía mesa_comedor de 2.00 a 2.40 m de ancho, manteniendo exactamente su centro geométrico y su altura de 1.00 m. Conserva los demás objetos con sus identificadores, dimensiones y posiciones originales. No elimines nada. Devuelve el estado completo resultante."""

TURN_3 = """Sobre el estado resultante del turno anterior, intenta desplazar la habitación despacho exactamente 2.00 m hacia el oeste, con todos sus muebles y sin modificar sus dimensiones. No está permitido mover dormitorio ni ninguna otra habitación para crear espacio. Antes de decidir, verifica la contención y el no solapamiento de las habitaciones resultantes. Si la operación no satisface las restricciones, RECHAZA la actualización completa: conserva exactamente el mapa aceptado tras el turno 2 (o el último estado válido) y explica el conflicto. No confundas rechazar la operación con borrar o sustituir entidades."""

TURNS = (TURN_1, TURN_2, TURN_3)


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
    objs = copy.deepcopy(OBJECTS)
    if turn >= 2:
        objs["salon"]["mesa_salon"] = (2.6, 2.2, 1.6, 0.6)
        objs["salon"]["sofa_salon"] = (1.8, 0.9, 2.4, 0.9)
        objs["cocina"]["frigorifico"] = (0.1, 4.2, 0.8, 0.8)
        objs["comedor"]["mesa_comedor"] = (1.8, 2.0, 2.4, 1.0)
    return {"global_space": {"name": "ViviendaStress01", "width": 18.0, "height": 13.0},
            "rooms": {k: list(v) for k, v in ROOMS.items()},
            "objects": {room: {k: list(v) for k, v in things.items()} for room, things in objs.items()},
            "note": "Anotación geométrica independiente; no es una salida de NAREL. No se puntúan puertas inferidas."}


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
    return {"turn":turn,"expected_rooms":len(expected_r),"found_rooms":len(rooms),
            "room_id_recall":len(present_rooms)/len(expected_r),"room_geometry_match":len(r_exact)/len(expected_r),
            "expected_objects":len(expected_objects),"found_objects":len(objects),
            "object_id_recall":len(present_objects)/len(expected_objects),"object_geometry_match":len(o_exact)/len(expected_objects),
            "missing_rooms":sorted(set(expected_r)-set(rooms)),
            "missing_objects":sorted(set(expected_objects)-set(objects)),
            "unexpected_rooms":sorted(set(rooms)-set(expected_r)),
            "unexpected_objects":sorted(set(objects)-set(expected_objects)),
            "issues":issues,"independent_issue_count":len(issues),
            "note":"Auditor independiente; no forma parte del guard C1-C5. Las métricas de completitud y exactitud no son tasas de éxito estadístico."}


def render(map_data: dict | None, destination: Path, title: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    rooms, objects, _ = records(map_data)
    fig,ax=plt.subplots(figsize=(8,6.7),dpi=140)
    ax.add_patch(Rectangle((0,0),18,13,facecolor="none",edgecolor="#424242",lw=1.7,ls="--"))
    for name,r in rooms.items():
        x,y,w,h = r["bbox"]
        ax.add_patch(Rectangle((x,y),w,h,facecolor="#e7edf1",edgecolor="#344b5d",lw=1.2,alpha=.7))
        ax.text(x+w/2,y+h-.23,name,ha="center",va="top",fontsize=9,color="#243746")
    for oid,o in objects.items():
        x,y,w,h=o["bbox"]
        ax.add_patch(Rectangle((x,y),w,h,facecolor="#99abb6",edgecolor="#344b5d",lw=.8))
        ax.text(x+w/2,y+h/2,oid,ha="center",va="center",fontsize=6,clip_on=True)
    for i,(ia,a) in enumerate(list(objects.items())):
        for ib,b in list(objects.items())[i+1:]:
            if a["room"]!=b["room"] or overlap(a["bbox"],b["bbox"]) <= 0: continue
            x=max(a["bbox"][0],b["bbox"][0]);y=max(a["bbox"][1],b["bbox"][1])
            w=min(a["bbox"][0]+a["bbox"][2],b["bbox"][0]+b["bbox"][2])-x
            h=min(a["bbox"][1]+a["bbox"][3],b["bbox"][1]+b["bbox"][3])-y
            ax.add_patch(Rectangle((x,y),w,h,fill=False,hatch="///",edgecolor="#9c2626",lw=1.2))
    ax.set_xlim(-.5,18.5);ax.set_ylim(-.5,13.5);ax.set_aspect("equal",adjustable="box")
    ax.set_xlabel("X (m)");ax.set_ylabel("Y (m)");ax.set_title(title,fontsize=11)
    ax.grid(alpha=.12)
    destination.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(destination,dpi=160,bbox_inches="tight",facecolor="white")
    plt.close(fig)


def revision(repo: Path) -> str:
    try:
        return subprocess.check_output(["git","rev-parse","HEAD"],cwd=repo,stderr=subprocess.DEVNULL,text=True).strip()
    except (OSError,subprocess.CalledProcessError):
        return "unavailable"


def prompts_file() -> str:
    return "\n\n".join(f"========== TURNO {i} DE 3 (enviar por separado) ==========\n\n{p}" for i,p in enumerate(TURNS,1))+"\n"


def main() -> int:
    parser=argparse.ArgumentParser(description="NAREL-Mapper: construcción de 8 habitaciones/16 objetos en 3 turnos")
    parser.add_argument("--repo",type=Path,default=Path.cwd(),help="Raíz del repositorio Narel-Mapper")
    parser.add_argument("--out",type=Path,default=Path("stress_test"),help="Carpeta destino (por defecto stress_test/)")
    parser.add_argument("--runs",type=int,default=1,help="Número de ejecuciones independientes")
    parser.add_argument("--dry-run",action="store_true",help="Generar protocolo y referencias sin llamar al LLM")
    parser.add_argument("--no-images",action="store_true",help="No generar mapas PNG")
    args=parser.parse_args()
    if args.runs<1: parser.error("--runs debe ser >= 1")
    repo=args.repo.resolve();out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    (out/"prompts_3_turnos.txt").write_text(prompts_file(),encoding="utf-8")
    for t,p in enumerate(TURNS,1):
        (out/f"prompt_t{t}.txt").write_text(p+"\n",encoding="utf-8")
        save_json(out/f"reference_t{t}.json",reference(t))
    if args.dry_run:
        print(f"DRY RUN: protocolo y referencias guardados en {out}; NO se ha llamado a Ollama.")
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
    metadata={"created_utc":datetime.now(timezone.utc).isoformat(),"repository_revision":revision(repo),
              "provider":provider,"model":model,"temperature":settings.LLM_TEMPERATURE,
              "context_messages":settings.MAX_CONTEXT_MESSAGES,
              "memory_messages":settings.MAX_MEMORY_MESSAGES,
              "ollama_num_ctx":settings.OLLAMA_NUM_CTX if provider=="ollama" else None,
              "scenario":"ViviendaStress01","turns":3,"expected_rooms":8,"expected_objects":16,
              "prompt_sha256":[hashlib.sha256(p.encode("utf-8")).hexdigest() for p in TURNS],
              "audit_note":"C1-C5 (backend) y geometría de objetos (auditor independiente) se informan por separado."}
    save_json(out/"metadata.json",metadata)
    rows=[]
    for run_i in range(1,args.runs+1):
        run_dir=out/f"run_{run_i:02d}";run_dir.mkdir(exist_ok=True)
        map_generator.reset_state()
        for t,prompt in enumerate(TURNS,1):
            turn_dir=run_dir/f"turn_{t:02d}";turn_dir.mkdir(exist_ok=True)
            snapshot_before=as_json(map_generator.get_runtime_snapshot()["graph_state"].get("semantic_map") or {})
            save_json(turn_dir/"before.json",snapshot_before)
            print(f"[run {run_i}/{args.runs}, turno {t}/3] Ejecutando NAREL-Mapper...",flush=True)
            tic=time.perf_counter()
            result=map_generator.process_message(prompt)
            elapsed=round(time.perf_counter()-tic,3)
            decision=result.get("commit_decision")
            accepted=as_json(result.get("semantic_map") or {})
            candidate=as_json(result.get("last_candidate_map") or {})
            raw=as_json(result.get("last_raw_llm_candidate"))
            validation=as_json(result.get("validation_errors") or [])
            agent=result.get("agent_response")
            save_json(turn_dir/"accepted_map.json",accepted)
            save_json(turn_dir/"post_layout_candidate.json",candidate)
            save_json(turn_dir/"raw_llm_candidate.json",raw)
            (turn_dir/"agent_response.txt").write_text(str(agent or "")+"\n",encoding="utf-8")
            independent=audit(accepted,t)
            save_json(turn_dir/"audit.json",independent)
            backend_issues=[a.as_dict() if hasattr(a,"as_dict") else as_json(a) for a in validate_map(accepted)]
            save_json(turn_dir/"backend_validation_of_accepted.json",backend_issues)
            snapshot_after=as_json(map_generator.get_runtime_snapshot()["graph_state"].get("semantic_map") or {})
            expected_unchanged=t==3
            preserved=(accepted==snapshot_before) if expected_unchanged else None
            event={"run":run_i,"turn":t,"elapsed_s":elapsed,"llm_seconds":result.get("last_llm_seconds"),
                   "decision":decision,"guard_errors":validation,"agent_response":agent,
                   "state_unchanged_after_conflict":preserved,"backend_accepted_state_issues":backend_issues,
                   "independent_audit":independent,"prompt_sha256":metadata["prompt_sha256"][t-1],
                   "fatal_error":decision not in ("accept","defer","reject")}
            save_json(turn_dir/"result.json",event)
            if not args.no_images:
                try:
                    render(accepted,turn_dir/"accepted_map.png",f"NAREL-Mapper / run {run_i} / turn {t}")
                    if candidate and candidate!=accepted:
                        render(candidate,turn_dir/"rejected_candidate.png",f"Proposed candidate / run {run_i} / turn {t}")
                except ImportError as exc:
                    print(f"AVISO: mapa PNG no generado, falta matplotlib ({exc})",file=sys.stderr)
                except Exception as exc:
                    print(f"AVISO: error al renderizar PNG: {exc}",file=sys.stderr)
            row={"run":run_i,"turn":t,"decision":decision,"elapsed_s":elapsed,
                 "llm_seconds":result.get("last_llm_seconds"),"found_rooms":independent["found_rooms"],
                 "room_id_recall":independent["room_id_recall"],"room_geometry_match":independent["room_geometry_match"],
                 "found_objects":independent["found_objects"],"object_id_recall":independent["object_id_recall"],
                 "object_geometry_match":independent["object_geometry_match"],
                 "independent_issues":independent["independent_issue_count"],
                 "backend_accepted_issues":len(backend_issues),"guard_error_count":len(validation),
                 "turn_3_state_preserved":preserved if t==3 else "",
                 "fatal_error":event["fatal_error"]}
            rows.append(row)
            print(f"  {decision or 'ERROR'} | rooms {row['found_rooms']}/8 | objects {row['found_objects']}/16 | "
                  f"object_geom {row['object_geometry_match']:.2f} | independent issues {row['independent_issues']} | {elapsed:.2f}s",flush=True)
            if event["fatal_error"]:
                print(f"ERROR en turno {t}. Consultar {turn_dir/'result.json'}. Se interrumpe esta ejecución.",file=sys.stderr)
                break
    with (out/"summary.csv").open("w",newline="",encoding="utf-8") as f:
        wr=csv.DictWriter(f,fieldnames=list(rows[0]) if rows else []);
        if rows: wr.writeheader();wr.writerows(rows)
    save_json(out/"summary.json",rows)
    print(f"\nResultados guardados en: {out}")
    print("IMPORTANTE: las métricas son diagnósticas, no porcentajes de éxito publicables sin adjudicación independiente.")
    return 1 if any(row["fatal_error"] for row in rows) else 0


if __name__=="__main__":
    raise SystemExit(main())
