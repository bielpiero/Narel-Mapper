# NAREL_PHASE26_DIAGNOSTICS_V1
# NAREL_PHASE25_SEMANTIC_CONTRACT_V1
"""NAREL-Mapper / IROS 2027: reproducible conversational pilot runner.

Run inside or beside the checked-out upstream repository. It invokes the ORIGINAL
services.map_generator.process_message pipeline and captures the ORIGINAL LLM
candidate by wrapping the chain at its invocation boundary (no GitHub edits).

These pilot scenarios are newly drafted prompts, NOT replays of the historic
5/8/16/11-turn sessions. No empirical paper result should be inferred from them
until the code, configuration and logs are checked independently.
"""
from __future__ import annotations

import argparse
import copy
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any


def native(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(k): native(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [native(x) for x in value]
    return value


def all_rooms(data: dict):
    """Yield named rooms with global origins; parse existing nested_rooms recursively."""
    def descend(rooms, px, py, parent):
        for room in rooms or []:
            x = px + float(room.get("position_x", 0) or 0)
            y = py + float(room.get("position_y", 0) or 0)
            yield {"name": room["name"], "x": x, "y": y, "width": float(room.get("width", 0) or 0),
                   "height": float(room.get("height", 0) or 0), "parent": parent, "raw": room}
            yield from descend(room.get("nested_rooms", []), x, y, room["name"])
    yield from descend((data or {}).get("rooms", []), 0, 0, None)


def audit_map(map_data: dict | None) -> dict:
    """Independent diagnostic, NOT the repository's current validation policy."""
    issues = []
    data = map_data or {}
    root = data.get("global_space") or {}
    gs_w, gs_h = root.get("width"), root.get("height")
    regions = list(all_rooms(data))
    if root and (float(gs_w or 0) <= 0 or float(gs_h or 0) <= 0):
        issues.append({"type": "nonpositive_global_space"})
    ids = [r["name"] for r in regions]
    if len(ids) != len(set(ids)):
        issues.append({"type": "duplicate_room_names"})
    for r in regions:
        if r["width"] <= 0 or r["height"] <= 0:
            issues.append({"type": "nonpositive_dimensions", "room": r["name"]})
        if root and (r["x"] < -1e-6 or r["y"] < -1e-6 or r["x"]+r["width"] > float(gs_w)+1e-6 or r["y"]+r["height"] > float(gs_h)+1e-6):
            issues.append({"type": "outside_global_space", "room": r["name"]})
        if r["parent"]:
            p = next((p for p in regions if p["name"] == r["parent"]), None)
            if p and (r["x"] < p["x"]-1e-6 or r["y"] < p["y"]-1e-6 or r["x"]+r["width"] > p["x"]+p["width"]+1e-6 or r["y"]+r["height"] > p["y"]+p["height"]+1e-6):
                issues.append({"type": "outside_parent", "room": r["name"], "parent": p["name"]})
    # All siblings (top-level or same immediate parent) must not overlap.
    for i, a in enumerate(regions):
        for b in regions[i+1:]:
            if a["parent"] != b["parent"]:
                continue
            ox = min(a["x"]+a["width"], b["x"]+b["width"]) - max(a["x"], b["x"])
            oy = min(a["y"]+a["height"], b["y"]+b["height"]) - max(a["y"], b["y"])
            if ox > 1e-3 and oy > 1e-3:
                issues.append({"type": "overlap", "room_a": a["name"], "room_b": b["name"], "intersection_m2": round(ox*oy, 5)})
    names = set(ids)
    for c in data.get("connections", []):
        a, b = c.get("origin_room"), c.get("destination_room")
        if not a or not b or a not in names or b not in names or a == b:
            issues.append({"type": "bad_connection_reference", "origin": a, "destination": b})
    return {"room_count": len(regions), "pending_count": len(data.get("pending_rooms", [])),
            "connection_count": len(data.get("connections", [])), "issues": issues, "issue_count": len(issues),
            "geometry_valid_under_independent_checker": not issues}


def render_map(map_data: dict | None, destination: Path, title: str):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    data = map_data or {}
    rooms = list(all_rooms(data))
    root = data.get("global_space") or {}
    w = float(root.get("width") or max([r["x"]+r["width"] for r in rooms] + [10]))
    h = float(root.get("height") or max([r["y"]+r["height"] for r in rooms] + [10]))
    w, h = max(1, w), max(1, h)
    fig, ax = plt.subplots(figsize=(7.2, 6.5), dpi=140)
    ax.add_patch(Rectangle((0,0), w,h, fill=False, edgecolor="#4a4a4a", lw=2, linestyle="--"))
    for i, r in enumerate(rooms):
        color = "#294b68" if r["parent"] is None else "#3d6b48"
        ax.add_patch(Rectangle((r["x"],r["y"]), r["width"], r["height"],
                               fill=False, edgecolor=color, lw=1.7, linestyle="-" if r["parent"] is None else ":"))
        ax.text(r["x"]+r["width"]/2, r["y"]+r["height"]/2, r["name"], ha="center",va="center",fontsize=9)
        for obj in r["raw"].get("objects", []):
            ox = r["x"]+float(obj.get("position_x",0)); oy = r["y"]+float(obj.get("position_y",0))
            ow = float(obj.get("width",0)); oh = float(obj.get("height",0))
            ax.add_patch(Rectangle((ox,oy),ow,oh,fill=True,facecolor="#d4d4d4",edgecolor="#444444",lw=.9))
            ax.text(ox+ow/2,oy+oh/2,obj.get("object_id","object"),ha="center",va="center",fontsize=6)
    # Highlight sibling overlaps with a red hatched rectangle.
    for issue in audit_map(data)["issues"]:
        if issue["type"] != "overlap": continue
        a=next(r for r in rooms if r["name"]==issue["room_a"])
        b=next(r for r in rooms if r["name"]==issue["room_b"])
        x=max(a["x"],b["x"]); y=max(a["y"],b["y"])
        dx=min(a["x"]+a["width"],b["x"]+b["width"])-x
        dy=min(a["y"]+a["height"],b["y"]+b["height"])-y
        ax.add_patch(Rectangle((x,y),dx,dy,fill=False,edgecolor="#b02d2a",hatch="///",lw=1.5))
    ax.set_xlim(-1, w+1);ax.set_ylim(-1,h+1);ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("X (m)");ax.set_ylabel("Y (m)");ax.set_title(title,fontsize=11)
    ax.grid(alpha=0.15, linewidth=0.5)
    destination.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(destination, bbox_inches="tight",facecolor="white")
    plt.close(fig)


def room_snapshots(map_data: dict | None):
    return {r["name"]: copy.deepcopy(r["raw"]) for r in all_rooms(map_data or {})}


def get_git_revision(path: Path):
    try:
        return subprocess.check_output(["git","rev-parse","HEAD"],cwd=str(path),stderr=subprocess.DEVNULL, text=True).strip()
    except Exception:
        return "unknown"


def main():
    ap=argparse.ArgumentParser(description="Run NAREL-Mapper turn sequences and capture LLM candidates, backend states, audit and PNGs")
    ap.add_argument("--scenario",default="M4",help="M1, M2, M3, M4 or all")
    ap.add_argument("--out",type=Path,default=Path(__file__).resolve().parent / "iros_mapper_runs")
    ap.add_argument("--no-images",action="store_true")
    args=ap.parse_args()
    root=Path(__file__).resolve().parents[1]
    repo=Path.cwd().resolve()
    if not (repo/"graph/map_graph.py").is_file() or not (repo/"services/map_generator.py").is_file():
        ap.error(f"Run this script from the Narel-Mapper repository root: {repo}")
    os.chdir(repo)
    sys.path.insert(0,str(repo))
    from services import map_generator as svc
    from graph import map_graph as graph
    from config.settings import settings

    manifest = sorted((root/"scenarios").glob("M*.json")) if args.scenario.lower()=="all" else [root/"scenarios"/f"{args.scenario}.json"]
    if not manifest or any(not m.is_file() for m in manifest):
        ap.error("Scenario not found; choose M1, M2, M3, M4 or all.")

    output = args.out.resolve()
    output.mkdir(parents=True,exist_ok=True)

    # Wrap the genuine LLM chain to capture exactly what the model emitted before
    # auto_place_node() or move_room_node() changes it. No changes to repository.
    original_get_chain = graph._get_llm_chain
    capture={"candidate":None, "request":None}
    class CapturingChain:
        def invoke(self, variables):
            capture["request"] = native(variables)
            model_output = original_get_chain().invoke(variables)
            capture["candidate"] = native(model_output)
            return model_output
    wrapper=CapturingChain()
    graph._get_llm_chain=lambda: wrapper

    metadata={"created_utc":datetime.now(timezone.utc).isoformat(), "git_revision":get_git_revision(repo),
              "settings":{"provider":settings.LLM_PROVIDER,
                          "model":getattr(settings,{"ollama":"OLLAMA_MODEL","openai":"OPENAI_MODEL","gemini":"GEMINI_MODEL"}.get(settings.LLM_PROVIDER,"OLLAMA_MODEL"),"unknown"),
                          "temperature":settings.LLM_TEMPERATURE,"max_context_messages":settings.MAX_CONTEXT_MESSAGES,
                          "num_ctx":settings.OLLAMA_NUM_CTX if settings.LLM_PROVIDER=="ollama" else None},
              "note":"Pilot prompts; not historically recorded sessions. Independent auditor is not the backend validation."}
    (output/"run_metadata.json").write_text(json.dumps(metadata,indent=2,ensure_ascii=False),encoding="utf-8")

    summary=[]
    for scenario_path in manifest:
        scenario=json.loads(scenario_path.read_text(encoding="utf-8"))
        sid=scenario["id"]
        out=output/sid
        out.mkdir(parents=True,exist_ok=True)
        svc.reset_state()
        logs=[]
        print(f"\n=== {sid}: {scenario['title']} ===",flush=True)
        for t,item in enumerate(scenario["turns"],1):
            capture["candidate"]=None;capture["request"]=None
            before=native(svc.get_runtime_snapshot()["graph_state"])
            tic=time.perf_counter()
            result=svc.process_message(item["prompt"])
            elapsed=round(time.perf_counter()-tic,3)
            if result.get("commit_decision") is not None and result.get("semantic_outcome") is None:
                raise RuntimeError(f"Phase 2.6: {sid}/turn {t} lacks semantic_outcome. Check MapState typing and Phase 2.5 installation.")
            after=native(svc.get_runtime_snapshot()["graph_state"])
            raw=capture["candidate"]
            candidate_map=raw.get("updated_map") if raw else None
            actual_map=after.get("semantic_map") or result.get("semantic_map")
            before_map=before.get("semantic_map") or {}
            before_rooms=room_snapshots(before_map)
            after_rooms=room_snapshots(actual_map)
            protected=[name for name in before_rooms if name not in item.get("allowed_changes",[])]
            modified_unrelated=[name for name in protected if name not in after_rooms or before_rooms[name]!=after_rooms[name]]
            log={"t":t,"prompt":item["prompt"],"intended_outcome_hypothesis":item.get("expected"),
                 "allowed_changes_annotation":item.get("allowed_changes",[]), "seconds":elapsed,
                 "prior_state":before_map,"llm_input":capture["request"],"raw_llm_output":raw,
                 "candidate_audit":audit_map(candidate_map),"backend_state":actual_map,
                 "post_layout_candidate":result.get("last_candidate_map"),
                 "recorded_pre_turn_map":result.get("last_pre_turn_map"),
                 "semantic_outcome":result.get("semantic_outcome"), "guard_decision":result.get("commit_decision"),
                 "guard_validation_errors":result.get("validation_errors",[]),
                 "backend_audit":audit_map(actual_map),"agent_response":result.get("agent_response"),
                 "unrelated_rooms_modified":modified_unrelated,
                 "NOTE":"Expected outcome is protocol design, not verified ground truth. Backend output is not guaranteed valid."}
            logs.append(log)
            (out/f"turn_{t:02d}.json").write_text(json.dumps(log,indent=2,ensure_ascii=False),encoding="utf-8")
            if not args.no_images:
                render_map(actual_map,out/"maps"/f"turn_{t:02d}.png",f"{sid} – backend after turn {t}")
                if candidate_map and (audit_map(candidate_map)["issues"] or item.get("capture_candidate")):
                    render_map(candidate_map,out/"candidate_maps"/f"turn_{t:02d}.png",f"{sid} – raw LLM candidate, turn {t}")
            summary.append({"scenario":sid,"turn":t,"seconds":elapsed,"candidate_issues":audit_map(candidate_map)["issue_count"],
                            "backend_issues":audit_map(actual_map)["issue_count"],"placed_rooms":audit_map(actual_map)["room_count"],
                            "pending_rooms":audit_map(actual_map)["pending_count"],"unrelated_room_changes":len(modified_unrelated),
                            "llm_output_recorded":bool(raw),
                            "semantic_outcome":result.get("semantic_outcome"), "guard_decision":result.get("commit_decision")})
            print(f" {t:02d} | rooms={audit_map(actual_map)['room_count']} | decision={result.get('commit_decision')} | backend issues={audit_map(actual_map)['issue_count']} | {elapsed}s",flush=True)
        (out/"full_trace.json").write_text(json.dumps(logs,indent=2,ensure_ascii=False),encoding="utf-8")
    with open(output/"summary.csv","w",newline="",encoding="utf-8") as fh:
        writer=csv.DictWriter(fh,fieldnames=list(summary[0]));writer.writeheader();writer.writerows(summary)
    print(f"\nSaved in {output}")
    print("WARNING: This is a pilot. Independently annotate outcomes, verify actual guard semantics and separate candidate from backend state before computing paper metrics.")


if __name__ == "__main__": main()
