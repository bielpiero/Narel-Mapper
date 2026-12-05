"""Offline trace integrity and descriptive diagnostics. No LLM required.

Do not equate 'accept' with instruction success. Human-verified labels are needed.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path


def load_turns(path: Path):
    if path.is_file() and path.name == 'full_trace.json':
        return json.loads(path.read_text(encoding='utf-8'))
    return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(path.glob('turn_*.json'))]


def find_scenarios(root: Path):
    return sorted({p.parent for p in root.rglob('turn_*.json') if p.parent.name in {'M1','M2','M3','M4'}})


def canonical_state(m):
    return json.dumps(m or {}, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def describe_scenario(path: Path):
    turns = load_turns(path)
    observed = [int(x.get('t', -1)) for x in turns]
    errors = []
    if observed != list(range(1, len(turns) + 1)):
        errors.append('Missing or duplicated turn numbers')
    for t in turns:
        index = t.get('t')
        before = t.get('prior_state') or {}
        after = t.get('backend_state') or {}
        decision = t.get('guard_decision') or 'unknown'
        if decision == 'reject' and canonical_state(before) != canonical_state(after):
            errors.append(f'T{index}: rejected turn changed accepted state')
        if decision == 'accept' and canonical_state(before) == canonical_state(after):
            # Some read-only operations are deliberately no-ops; never call these
            # semantic errors without independent human annotation.
            errors.append(f'T{index}: accept without state change (needs semantic review)')
        nissues = (t.get('backend_audit') or {}).get('issue_count')
        if nissues is not None and nissues > 0:
            errors.append(f'T{index}: backend independent audit reports {nissues} issues')
    checksum = hashlib.sha256('\n'.join(canonical_state(t.get('backend_state')) for t in turns).encode('utf-8')).hexdigest()
    return {'path': str(path), 'scenario': path.name, 'turns': len(turns),
            'accept': sum(t.get('guard_decision') == 'accept' for t in turns),
            'defer': sum(t.get('guard_decision') == 'defer' for t in turns),
            'reject': sum(t.get('guard_decision') == 'reject' for t in turns),
            'seconds': round(sum(float(t.get('seconds') or 0) for t in turns), 3),
            'state_sha256': checksum, 'diagnostics': errors}


def audit(root: Path):
    results = [describe_scenario(x) for x in find_scenarios(root)]
    groups = {}
    for r in results:
        groups.setdefault(r['scenario'], []).append(r['state_sha256'])
    repeated_identical = {k: len(v) > 1 and len(set(v)) == 1 for k,v in groups.items()}
    return {'scenario_runs': results, 'identical_repetitions': repeated_identical,
            'note': 'Integrity diagnostics are not independent semantic ground truth. Repeated deterministic outputs are not independent successes.'}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--runs', required=True, type=Path)
    ap.add_argument('--out', type=Path)
    args=ap.parse_args()
    report=audit(args.runs.resolve())
    target=args.out or args.runs / 'trace_audit.json'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    for r in report['scenario_runs']:
        print(f"{r['scenario']}: {r['turns']} turns, {r['accept']} accept, {r['defer']} defer, {r['reject']} reject, {len(r['diagnostics'])} diagnostics")
    print('Saved:',target)

if __name__ == '__main__':
    main()
