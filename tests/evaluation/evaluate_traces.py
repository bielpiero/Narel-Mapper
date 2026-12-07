"""Offline, non-circular evaluation of NAREL-Mapper conversation traces.

Does not import the tested mapper or run any LLM. Oracle assertions are external
and reviewed separately; model decisions never become their own ground truth.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path


SCENARIOS = {f'M{i}' for i in range(1, 13)}


def load_json(path: Path):
    with path.open(encoding='utf-8') as fp:
        return json.load(fp)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def trace_files(root: Path):
    if root.is_file() and root.suffix.lower() == '.zip':
        raise ValueError('Extract the ZIP first. The evaluator does not execute or extract untrusted archives.')
    return sorted(p for p in root.rglob('turn_*.json') if p.parent.name in SCENARIOS and p.is_file())


def rooms(map_data):
    result = {}
    def walk(children, parent=None):
        for item in children or []:
            if not isinstance(item, dict):
                continue
            name = item.get('name')
            if not isinstance(name, str) or name in result:
                continue
            result[name] = (item, parent)
            walk(item.get('nested_rooms'), name)
    walk((map_data or {}).get('rooms'))
    return result


def room_snapshot(room):
    return {k: v for k, v in room.items() if k != 'nested_rooms'}


def key_conn(c):
    a, b = c.get('origin_room'), c.get('destination_room')
    if not isinstance(a, str) or not isinstance(b, str):
        return None
    return tuple(sorted((a, b)))


def connections(map_data):
    result = {}
    for c in (map_data or {}).get('connections') or []:
        if isinstance(c, dict):
            key = key_conn(c)
            if key is not None:
                result.setdefault(key, []).append(c)
    return result


def change_report(before, after):
    br, ar = rooms(before), rooms(after)
    changed = {}
    for name in sorted(set(br) | set(ar)):
        if name not in br:
            changed[name] = 'created'
        elif name not in ar:
            changed[name] = 'deleted'
        elif (room_snapshot(br[name][0]), br[name][1]) != (room_snapshot(ar[name][0]), ar[name][1]):
            changed[name] = 'updated'
    bc, ac = connections(before), connections(after)
    conn_changed = []
    for key in sorted(set(bc) | set(ac)):
        if canonical(bc.get(key)) != canonical(ac.get(key)):
            conn_changed.append('|'.join(key))
    return changed, conn_changed


def apply_assertion(state, assertion):
    """Independent, explicitly annotated expected state assertions.

    Supported paths use RFC-6901 style JSON Pointer with exact numeric indices.
    No arbitrary evaluation, wildcards, or predicates.
    """
    pointer = assertion['path']
    if pointer == '':
        value = state
    else:
        if not isinstance(pointer, str) or not pointer.startswith('/'):
            raise ValueError('Expected JSON pointer path starting with /')
        value = state
        try:
            for token in pointer[1:].split('/'):
                token = token.replace('~1', '/').replace('~0', '~')
                value = value[int(token)] if isinstance(value, list) else value[token]
        except (KeyError, IndexError, TypeError, ValueError):
            return assertion['op'] == 'absent'
    op = assertion['op']
    if op == 'absent':
        return False
    if op == 'equals':
        return value == assertion['value']
    if op == 'contains':
        return isinstance(value, list) and assertion['value'] in value
    raise ValueError(f'Unsupported assertion operation: {op}')


def evaluate(traces, oracle):
    by_id = {}
    for row in oracle.get('turns', []):
        if row.get('review_status') == 'verified':
            key = (row['scenario'], int(row['turn']))
            if key in by_id:
                raise ValueError(f'Duplicate verified oracle for {key}')
            if not row.get('reviewer') or not row.get('evidence'):
                raise ValueError(f'Verified annotation requires reviewer and evidence: {key}')
            if row.get('fidelity') not in ('fulfilled','not_fulfilled','not_applicable'):
                raise ValueError(f'Fidelity label missing from verified annotation: {key}')
            by_id[key] = row

    results = []
    for path in traces:
        log = load_json(path)
        scenario = path.parent.name
        t = int(log.get('t', -1))
        before, after = log.get('prior_state') or {}, log.get('backend_state') or {}
        decision = log.get('guard_decision')
        issues = ((log.get('backend_audit') or {}).get('issues'))
        issue_count = ((log.get('backend_audit') or {}).get('issue_count'))
        if issue_count is None and isinstance(issues, list):
            issue_count = len(issues)
        room_changes, conn_changes = change_report(before, after)
        annotation = by_id.get((scenario, t))
        observed_fidelity = 'unverified'
        expected_state_pass = None
        if annotation:
            observed_fidelity = annotation['fidelity']
            assertions = annotation.get('state_assertions') or []
            expected_state_pass = all(apply_assertion(after, a) for a in assertions) if assertions else None
        metadata_path = path.parent.parent / 'run_metadata.json'
        metadata = load_json(metadata_path) if metadata_path.is_file() else {}
        row = {
            'scenario': scenario, 'turn': t, 'decision': decision,
            'semantic_outcome': log.get('semantic_outcome'),
            'seconds': log.get('seconds'),
            'atomic_rejection': (fingerprint(before) == fingerprint(after)) if decision == 'reject' else None,
            'backend_issue_count': issue_count,
            'room_changes': ';'.join(f'{k}:{v}' for k,v in room_changes.items()),
            'connection_changes': ';'.join(conn_changes),
            'fidelity_oracle': observed_fidelity,
            'assertions_pass': expected_state_pass,
            'git_revision': metadata.get('git_revision') or 'unknown',
            'model': (metadata.get('settings') or {}).get('model') or 'unknown',
            'source_file': str(path),
        }
        results.append(row)
    return results


def summarize(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[(r['git_revision'],r['scenario'])].append(r)
    output = []
    for (revision, scenario), items in sorted(groups.items()):
        decisions = Counter(r['decision'] for r in items)
        assessed = [r for r in items if r['fidelity_oracle'] in ('fulfilled','not_fulfilled')]
        rejections = [r for r in items if r['decision'] == 'reject']
        valid = [r for r in items if r['backend_issue_count'] is not None]
        output.append({
            'git_revision':revision, 'scenario':scenario,'turns':len(items),
            'accept':decisions['accept'],'defer':decisions['defer'],'reject':decisions['reject'],
            'atomic_rejection_pass':sum(r['atomic_rejection'] is True for r in rejections),
            'atomic_rejection_total':len(rejections),
            'backend_consistent_pass':sum(r['backend_issue_count'] == 0 for r in valid),
            'backend_audited_total':len(valid),
            'verified_fidelity_fulfilled':sum(r['fidelity_oracle'] == 'fulfilled' for r in assessed),
            'verified_fidelity_total':len(assessed),
            'fidelity_rate':round(sum(r['fidelity_oracle']=='fulfilled' for r in assessed)/len(assessed),6) if assessed else None,
            'note':'Backend consistency and rejection atomicity are not independent semantic fidelity.'
        })
    return output


def write_csv(path, rows):
    if not rows:
        return
    with path.open('w',newline='',encoding='utf-8') as fp:
        writer=csv.DictWriter(fp,fieldnames=list(rows[0]))
        writer.writeheader();writer.writerows(rows)


def main(argv=None):
    p=argparse.ArgumentParser(description='Phase 3.0 offline evidence-only evaluator (run from repository root)')
    p.add_argument('--runs',required=True,type=Path,help='Directory containing extracted run folders')
    p.add_argument('--oracle',type=Path,default=Path('tests/evaluation/ground_truth/M1_M4_UNVERIFIED.json'))
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args(argv)
    found=trace_files(args.runs)
    if not found:p.error(f'No M1–M12 turn_*.json traces found under {args.runs}')
    oracle=load_json(args.oracle) if args.oracle.is_file() else {'turns':[]}
    rows=evaluate(found,oracle); summaries=summarize(rows)
    args.out.mkdir(parents=True,exist_ok=True)
    write_csv(args.out/'turn_metrics.csv',rows)
    write_csv(args.out/'scenario_metrics.csv',summaries)
    revisions=sorted({r['git_revision'] for r in rows})
    warnings=[]
    if len(revisions)>1:warnings.append('MIXED_GIT_REVISIONS: results must not be pooled as a single fixed-code campaign.')
    if any(r['fidelity_oracle']=='unverified' for r in rows):warnings.append('UNVERIFIED_FIDELITY: never infer instruction success from accept/reject.')
    summary={'turn_count':len(rows),'scenario_count':len({r['scenario'] for r in rows}),
             'git_revisions':revisions,'verified_fidelity_turns':sum(r['fidelity_oracle']!='unverified' for r in rows),
             'warnings':warnings,'scenarios_by_revision':summaries}
    (args.out/'evaluation_summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k!='scenarios_by_revision'},indent=2,ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
