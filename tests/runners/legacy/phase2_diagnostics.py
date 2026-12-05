"""Offline-only Phase 2 audit. Does not score instruction correctness.

Example: python scripts/phase2_diagnostics.py --runs ../NAREL_Experiments/Phase2
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path


def audit(root):
    rows=[]
    for f in sorted(root.glob('run_*/M*/turn_*.json')):
        d=json.loads(f.read_text(encoding='utf-8'))
        b=d.get('prior_state') or {}; a=d.get('backend_state') or {}
        before={r['name']:r for r in b.get('rooms') or []}
        after={r['name']:r for r in a.get('rooms') or []}
        changed=[name for name in before if before[name]!=after.get(name)]
        omitted=[name for name in before if name not in after]
        issues=d.get('backend_audit',{}).get('issue_count')
        rows.append({'run':f.parents[1].name,'scenario':f.parent.name,'turn':d.get('t'),
                     'decision':d.get('guard_decision'),'expected_hypothesis':d.get('intended_outcome_hypothesis'),
                     'expected_match': d.get('guard_decision')==d.get('intended_outcome_hypothesis'),
                     'backend_issue_count':issues,'rooms_changed':';'.join(changed),
                     'rooms_deleted':';'.join(omitted),
                     'time_seconds':d.get('seconds'),
                     'needs_manual_intent_review':True})
    return rows


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--runs',required=True,type=Path)
    p.add_argument('--out',type=Path)
    a=p.parse_args()
    root=a.runs.resolve()
    if not root.is_dir():p.error('No runs folder: '+str(root))
    rows=audit(root)
    if not rows:p.error('No turn JSON found; expected run_XX/MX/turn_YY.json')
    dest=a.out or root/'phase2_diagnostics.csv'
    with dest.open('w',newline='',encoding='utf-8') as fd:
        w=csv.DictWriter(fd,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
    counts=Counter(r['decision'] for r in rows)
    print('Turns:',len(rows),'Decisions:',dict(counts))
    print('Expected-hypothesis mismatches:',sum(not r['expected_match'] for r in rows))
    print('Important: expected_hypothesis is NOT independent ground truth.')
    print('Saved:',dest)


if __name__=='__main__':main()
