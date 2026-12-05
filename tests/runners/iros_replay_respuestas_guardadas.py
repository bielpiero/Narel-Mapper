"""Replay deterministicamente respuestas YA grabadas de Ollama con el backend actual.

No llama a Ollama ni a ningun servicio remoto. Se ejecuta desde la raiz del
repositorio Narel-Mapper. Los prompts y AgentResponse proceden de iros_runs.

IMPORTANTE: Es una prueba de politica de commit sobre una secuencia fija de
candidatos, NO una nueva conversacion LLM ni una ablation end-to-end.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
from pathlib import Path
import subprocess
import sys

REPO = Path.cwd()
if not (REPO / "graph" / "map_graph.py").is_file():
    raise SystemExit("Ejecuta este script desde la raiz del repositorio Narel-Mapper.")
sys.path.insert(0, str(REPO))

from models.semantic_models import AgentResponse
from graph import map_graph
from services import map_generator
from services.commit_guard import validate_map


def as_json(x):
    if hasattr(x, "model_dump"):
        return x.model_dump(mode="json")
    return copy.deepcopy(x)


def to_list(issues):
    return [x.as_dict() if hasattr(x, "as_dict") else x for x in issues]


def revision():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=REPO).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main():
    p = argparse.ArgumentParser(description="Replay sin Ollama de los 40 candidatos existentes.")
    p.add_argument("--runs", type=Path, default=Path("tests/outputs/legacy/iros_runs"), help="Carpeta con M1/full_trace.json, etc.")
    p.add_argument("--out", type=Path, default=Path("tests/outputs/replays"))
    p.add_argument("--images", action="store_true", help="Renderizar un PNG de cada estado aceptado")
    args = p.parse_args()
    source = args.runs.resolve()
    out = args.out.resolve()
    if not source.is_dir():
        p.error(f"No existe la carpeta {source}.")
    out.mkdir(parents=True, exist_ok=True)
    files = sorted(source.glob("M*/full_trace.json"))
    if not files:
        p.error(f"No encuentro full_trace.json en {source}/M*/. Comprueba --runs.")

    if args.images:
        from tests.runners.iros_mapper_runner import render_map

    replay = {"trace": None}

    class RecordedChain:
        def invoke(self, variables):
            record = replay["trace"]
            if record is None:
                raise RuntimeError("No se ha seleccionado el turno que debe reproducirse")
            raw = record.get("raw_llm_output")
            if not isinstance(raw, dict):
                raise RuntimeError(f"Turno {record.get('t')} sin raw_llm_output utilizable")
            if variables.get("message") != record.get("prompt"):
                raise RuntimeError(f"El prompt no coincide en turno {record.get('t')}")
            return AgentResponse.model_validate(copy.deepcopy(raw))

    map_graph._get_llm_chain = lambda: RecordedChain()
    rows = []
    all_outcomes = []

    for trace_path in files:
        scenario = trace_path.parent.name
        records = json.loads(trace_path.read_text(encoding="utf-8"))
        map_generator.reset_state()
        scenario_dir = out / scenario
        scenario_dir.mkdir(parents=True, exist_ok=True)
        n_with_decision = 0
        n_reject_preserved = 0
        for record in records:
            replay["trace"] = record
            t = record["t"]
            prompt = record["prompt"]
            before = as_json(map_generator.get_runtime_snapshot()["graph_state"].get("semantic_map") or {})
            original_before = record.get("prior_state") or {}
            context_changed = before != original_before
            result = map_generator.process_message(prompt)
            if result.get("commit_decision") is None:
                raise RuntimeError(
                    f"{scenario}/turn_{t:02}: el backend no ha devuelto commit_decision. "
                    f"Respuesta: {result.get('agent_response')}"
                )
            decision = result["commit_decision"]
            n_with_decision += 1
            after = as_json(result.get("semantic_map") or {})
            post_candidate = as_json(result.get("last_candidate_map"))
            if not isinstance(post_candidate, dict):
                raise RuntimeError(f"{scenario}/turn_{t:02}: last_candidate_map no disponible")
            if decision == "reject":
                if after != before:
                    raise AssertionError(f"{scenario}/turn_{t:02}: reject MODIFICO el estado aceptado")
                n_reject_preserved += 1
            final_issues = to_list(validate_map(after))
            candidate_issues = to_list(validate_map(post_candidate))
            # B0: mismo candidato ya procesado geometricamente, comprometido sin guard.
            # B1: estado de salida real al pasar por guard.
            result_row = {
                "scenario": scenario,
                "turn": t,
                "decision_B1": decision,
                "b0_candidate_valid": len(candidate_issues) == 0,
                "b0_candidate_issue_count": len(candidate_issues),
                "b1_committed_valid": len(final_issues) == 0,
                "b1_committed_issue_count": len(final_issues),
                "b1_reject_preserved_state": decision != "reject" or after == before,
                "original_context_changed": context_changed,
                "original_raw_issue_count": record.get("candidate_audit", {}).get("issue_count"),
                "num_rooms_B1": len(after.get("rooms") or []),
            }
            rows.append(result_row)
            details = {
                "scenario": scenario,
                "turn": t,
                "prompt": prompt,
                "original_context": original_before,
                "replayed_previous_map": before,
                "context_changed_from_original": context_changed,
                "raw_recorded_response": record.get("raw_llm_output"),
                "post_layout_candidate_B0": post_candidate,
                "decision_B1": decision,
                "guard_issues": as_json(result.get("validation_errors") or []),
                "B0_candidate_issues": candidate_issues,
                "committed_map_B1": after,
                "B1_committed_issues": final_issues,
                "reported_agent_response": result.get("agent_response"),
                "interpretation": "Offline fixed-response replay. Not a real LLM conversation under corrected backend.",
            }
            (scenario_dir / f"turn_{t:02}.json").write_text(json.dumps(details, indent=2, ensure_ascii=False), encoding="utf-8")
            if args.images and after.get("global_space"):
                render_map(after, scenario_dir / "maps" / f"turn_{t:02}.png", f"{scenario} | turn {t:02} | {decision}")
            print(f"{scenario} t={t:02} decision={decision:6} candidate_issues={len(candidate_issues):2} accepted_issues={len(final_issues):2} context_changed={context_changed}", flush=True)
        all_outcomes.append({"scenario": scenario, "turns": len(records), "decisions_captured": n_with_decision, "rejects_preserved": n_reject_preserved})

    if not rows:
        raise SystemExit("No se procesaron turnos.")
    with (out / "paired_replay.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    meta = {
        "kind": "offline fixed-response replay, NOT new Ollama inference",
        "replay_backend_revision": revision(),
        "original_run_metadata": json.loads((source / "run_metadata.json").read_text(encoding="utf-8")) if (source / "run_metadata.json").is_file() else None,
        "scenarios": all_outcomes,
        "count": len(rows),
        "warnings": [
            "Original responses were generated under an older state trajectory. If original_context_changed=True, the response may no longer correspond to the replayed state.",
            "Expected outcomes annotated in scenario JSON are hypotheses, not adjudicated ground truth.",
            "B0 here means post-layout fixed candidate committed without the additional guard, not a fully independent unguarded dialogue."
        ],
    }
    (out / "replay_metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nTerminado SIN Ollama. Resultado:", out)
    print("CSV:", out / "paired_replay.csv")
    print("NOTA: Los turnos con original_context_changed=True no deben presentarse como una nueva conversacion del LLM.")


if __name__ == "__main__":
    main()
