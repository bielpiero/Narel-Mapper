"""Independent end-to-end comparison runs for NAREL-Mapper.

Each arm starts a fresh session and makes fresh LLM calls. The intentionally
simpler baseline implementations do not use the spatial processing backend.
This is a research runner, not an assertion of experimental superiority.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime, timezone

ARMS = ("full", "direct_llm", "history_only", "structured_unguarded", "no_guard", "no_recovery", "no_map_context", "no_history")
SCENARIOS = ("M8", "M9", "M10")


def serial(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {k: serial(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [serial(v) for v in value]
    return value


def scenario_data(repo, name):
    p = repo / "tests" / "scenarios" / (name + ".json")
    d = json.loads(p.read_text(encoding="utf-8"))
    if d.get("id") != name or not isinstance(d.get("turns"), list):
        raise ValueError(f"Invalid scenario: {p}")
    return d


def execute(repo, name, arm, destination, no_images=False):
    # Direct script invocation puts tests/comparisons, not the repository root, on sys.path.
    repo_path = str(Path(repo).resolve())
    if repo_path not in sys.path:
        sys.path.insert(0, repo_path)
    import graph.map_graph as graph
    from services import map_generator as svc
    import services.commit_guard as cg
    import services.correction_recovery as recovery
    from config.settings import settings
    from tests.runners.iros_mapper_runner import audit_map, render_map

    data = scenario_data(repo, name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.mkdir(exist_ok=False)
    metadata = {"arm": arm, "scenario": name, "created_utc": datetime.now(timezone.utc).isoformat(),
                "provider": settings.LLM_PROVIDER, "model": settings.OLLAMA_MODEL if settings.LLM_PROVIDER == "ollama" else "provider configured model",
                "temperature": settings.LLM_TEMPERATURE, "context_messages": settings.MAX_CONTEXT_MESSAGES,
                "num_ctx": settings.OLLAMA_NUM_CTX if settings.LLM_PROVIDER == "ollama" else None,
                "runner_version": 1, "independent_llm_calls": True,
                "limitations": "No fixed seed; inspect all failed turns; use independent outcome oracle."}
    (destination / "run_metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    baseline = arm in {"direct_llm", "history_only", "structured_unguarded"}
    if baseline:
        chain = graph._get_llm_chain()
        kb = {}
        history = []
    else:
        svc.reset_state()
        original_get_chain = graph._get_llm_chain
        original_guard = cg.apply_guard
        original_correct = recovery.corrected_candidate
        original_llm_node = graph.llm_update_map
        if arm == "no_guard":
            def unguarded(previous_map, candidate_map, raw_candidate=None, forced_errors=None, authorization=None, instruction="", move_intents=None, response=""):
                before = copy.deepcopy(previous_map or {})
                after = copy.deepcopy(candidate_map or {})
                return {"decision": "accept", "committed_map": after, "validation_errors": [],
                        "candidate_map": after, "raw_llm_candidate": copy.deepcopy(raw_candidate)}
            cg.apply_guard = unguarded
        if arm == "no_recovery":
            recovery.corrected_candidate = lambda *a, **k: None
            def no_rejected_context(state):
                state = dict(state)
                state["rejected_candidate"] = None
                return original_llm_node(state)
            # Graph is built lazily by the map generator. This override only
            # takes effect if graph creation occurs after patching.
            graph.llm_update_map = no_rejected_context
        if arm in {"no_map_context", "no_history"}:
            chain = original_get_chain()
            class LimitedContextChain:
                def invoke(self, variables):
                    variables = dict(variables)
                    if arm == "no_map_context":
                        variables["current_map"] = {}
                    else:
                        variables["chat_history"] = "No history."
                    return chain.invoke(variables)
            wrapper = LimitedContextChain()
            graph._get_llm_chain = lambda: wrapper
    rows = []
    try:
        for number, item in enumerate(data["turns"], 1):
            instruction = item["prompt"]
            before = copy.deepcopy(kb) if baseline else serial(svc.get_runtime_snapshot()["graph_state"].get("semantic_map") or {})
            start = time.perf_counter()
            error = None
            raw = None
            if baseline:
                # Same agent prompt, schema, model, and LLM settings as the full system.
                # No deterministic spatial processing, no commit guard, no recovery.
                # No-map variants evolve a private result for logging, but do not
                # provide it to the model unless structured_unguarded is selected.
                variables = {"current_map": kb if arm == "structured_unguarded" else {},
                             "chat_history": graph._format_history(history) if arm == "history_only" else "No history.",
                             "message": instruction, "overlap_warning": ""}
                try:
                    response = chain.invoke(variables)
                    raw = serial(response)
                    kb = copy.deepcopy(raw["updated_map"])
                    decision = "uncontrolled"
                    answer = raw.get("agent_response", "")
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    decision = "error"
                    answer = error
                if arm == "history_only":
                    history = (history + [{"role": "user", "content": instruction},
                                          {"role": "assistant", "content": answer}])[-settings.MAX_MEMORY_MESSAGES:]
                after = copy.deepcopy(kb)
            else:
                try:
                    response = svc.process_message(instruction)
                    after = serial(svc.get_runtime_snapshot()["graph_state"].get("semantic_map") or {})
                    decision = response.get("commit_decision") or "unknown"
                    answer = response.get("agent_response", "")
                    raw = serial(response.get("last_raw_llm_candidate"))
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    after = before
                    decision = "error"
                    answer = error
            elapsed = round(time.perf_counter()-start, 3)
            diagnostic = audit_map(after)
            row = {"t":number, "prompt": instruction, "arm":arm, "scenario":name,
                   "prior_state":before, "backend_state":after, "raw_llm_output":raw,
                   "guard_decision":decision, "agent_response":answer, "seconds":elapsed,
                   "backend_audit":diagnostic, "error":error,
                   "NOTE":"Outcome correctness requires an independent annotation; uncontrolled is not accept."}
            (destination / f"turn_{number:02d}.json").write_text(json.dumps(row,ensure_ascii=False,indent=2),encoding="utf-8")
            if not no_images:
                try:
                    render_map(after, destination / "maps" / f"turn_{number:02d}.png",f"{name} / {arm} / T{number}")
                except Exception as exc:
                    print(f"Image warning: {exc}", flush=True)
            rows.append(row)
            print(f"{name} {arm} T{number:02d}: {decision}; geometric issues={diagnostic['issue_count']}; {elapsed}s",flush=True)
        (destination / "full_trace.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2), encoding="utf-8")
        with (destination / "summary.csv").open("w",newline="",encoding="utf-8") as fp:
            w=csv.DictWriter(fp,fieldnames=["scenario","arm","turn","decision","seconds","geometry_issues","error"])
            w.writeheader()
            for r in rows:
                w.writerow({"scenario":name,"arm":arm,"turn":r["t"],"decision":r["guard_decision"],
                            "seconds":r["seconds"],"geometry_issues":r["backend_audit"]["issue_count"],"error":r["error"] or ""})
    finally:
        if not baseline:
            cg.apply_guard = original_guard
            recovery.corrected_candidate = original_correct
            graph.llm_update_map = original_llm_node
            graph._get_llm_chain = original_get_chain


def main():
    p=argparse.ArgumentParser(description="Independent online baselines and NAREL-Mapper component ablations")
    p.add_argument("--scenario",choices=(*SCENARIOS,"all"),required=True)
    p.add_argument("--arm",choices=(*ARMS,"all"),required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--no-images",action="store_true")
    p.add_argument("--list",action="store_true")
    p.add_argument("--smoke",action="store_true",help="Run only first turn; checks pipeline; not scientific data")
    args=p.parse_args()
    root=Path.cwd().resolve()
    if not (root/"graph/map_graph.py").is_file():
        p.error("Run this script from the Narel-Mapper repository root")
    names = SCENARIOS if args.scenario=="all" else (args.scenario,)
    arms = ARMS if args.arm=="all" else (args.arm,)
    if args.list:
        for name in names:
            print(name, len(scenario_data(root,name)["turns"]), "turns")
        print("Arms:", ", ".join(arms))
        return
    out=args.out.expanduser().resolve()
    if out==root or root in out.parents:
        p.error("Output must be outside the repository")
    if any((out/name/arm).exists() for name in names for arm in arms):
        p.error("Existing result directory: choose a fresh --out; never overwrite research traces")
    # Separate child processes: no shared LangGraph state, monkeypatches, or memory.
    for name in names:
        for arm in arms:
            cmd=[sys.executable,str(Path(__file__).resolve()),"--_single",name,arm,str(out/name/arm)]
            if args.no_images:cmd.append("--no-images")
            if args.smoke:cmd.append("--smoke")
            subprocess.run(cmd,cwd=root,check=True)


def child():
    p=argparse.ArgumentParser()
    p.add_argument("--_single",nargs=3,required=True)
    p.add_argument("--no-images",action="store_true")
    p.add_argument("--smoke",action="store_true")
    a=p.parse_args()
    name,arm,out=a._single
    root=Path.cwd().resolve()
    if a.smoke:
        # Execute a temporary one-turn scenario through a small, isolated
        # copy of the experiment script's scenario loader, not the benchmark.
        original=scenario_data
        def one_turn(repo, scenario):
            data=original(repo,scenario)
            data["turns"]=data["turns"][:1]
            return data
        globals()["scenario_data"]=one_turn
    execute(root,name,arm,Path(out),a.no_images)

if __name__ == "__main__":
    if "--_single" in sys.argv:
        child()
    else:
        main()
