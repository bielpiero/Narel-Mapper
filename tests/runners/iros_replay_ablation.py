"""Offline B0 (commit schema-valid post-layout candidate) vs B1 (guarded commit).

Reuses the same captured candidate and prior map. Not a whole-dialogue baseline.
Requires human annotations for intended decisions and protected entities.
"""
from __future__ import annotations
from pathlib import Path
import argparse,csv,json,sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from services.commit_guard import apply_guard,validate_map


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--runs",required=True,type=Path,help="The folder containing M1/M2/M3/M4 outputs from iros_mapper_runner.py")
    p.add_argument("--out",default=None,type=Path)
    a=p.parse_args()
    rows=[]
    for f in sorted(a.runs.glob("M*/turn_*.json")):
        turn=json.loads(f.read_text(encoding="utf-8"))
        before=turn.get("recorded_pre_turn_map") or turn.get("prior_state") or {}
        candidate=turn.get("post_layout_candidate")
        if candidate is None:
            continue
        b1=apply_guard(before,candidate)
        # If the original graph flagged a clamped movement, the result log's
        # guard outcome takes precedence over the pure geometry re-evaluation.
        measured_decision=turn.get("guard_decision")
        b0_issues=validate_map(candidate)
        b1_issues=turn.get("guard_validation_errors",[]) or b1["validation_errors"]
        rows.append({"trace":f.parent.name,"turn":turn.get("t"),
                     "b0_schema_only_commit":"yes", "b0_geometric_issues":len(b0_issues),
                     "b1_decision":measured_decision or b1["decision"],
                     "b1_validation_issues":len(b1_issues),
                     "expected_outcome_UNVERIFIED":turn.get("intended_outcome_hypothesis"),
                     "candidate_has_issues":"yes" if b0_issues else "no"})
    if not rows:
        raise SystemExit("No post-layout candidate recordings found. Run iros_mapper_runner.py after applying patch.")
    dest=a.out or (a.runs/"paired_ablation.csv")
    with dest.open("w",encoding="utf-8",newline="") as fh:
        w=csv.DictWriter(fh,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    print("Saved",dest,"with",len(rows),"paired candidates")
    print("WARNING: This is only a policy ablation, not end-to-end performance; annotate expected outcomes independently.")

if __name__=="__main__":main()
