"""Offline audit of NAREL-Mapper traces; never imports mapper or a language model.

All metrics are separated by evidence type. Reviewer labels are reported, not
converted into state-proof. Draft expectations cannot become verified automatically.
Run from the repository root, no --repo argument.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path


VALID_DECISIONS = {'accept', 'defer', 'reject'}


def load_json(path):
    with Path(path).open(encoding='utf-8-sig') as file:
        return json.load(file)


def digest(value):
    blob = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()


def find_traces(root):
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f'Trace directory not found: {root}')
    files = sorted(p for p in root.rglob('turn_*.json') if p.parent.name in {f'M{i}' for i in range(1, 13)})
    if not files:
        raise ValueError(f'No scenario turn JSON files found in {root}')
    return files


def room_index(state):
    indexed = {}
    def walk(children, parent=None):
        for room in children or []:
            if not isinstance(room, dict) or not isinstance(room.get('name'), str):
                continue
            name = room['name']
            if name in indexed:
                raise ValueError(f'Duplicate room name in trace state: {name}')
            indexed[name] = (room, parent)
            walk(room.get('nested_rooms'), name)
    walk((state or {}).get('rooms'))
    return indexed


def room_signature(entry):
    room, parent = entry
    return {'parent': parent, **{k: v for k, v in room.items() if k != 'nested_rooms'}}


def connection_index(state):
    indexed = defaultdict(list)
    for conn in (state or {}).get('connections') or []:
        if not isinstance(conn, dict):
            continue
        a, b = conn.get('origin_room'), conn.get('destination_room')
        if not isinstance(a, str) or not isinstance(b, str):
            continue
        indexed['|'.join(sorted((a, b)))].append(conn)
    return {k: sorted(v, key=lambda x: digest(x)) for k, v in indexed.items()}


def state_changes(before, after):
    br, ar = room_index(before), room_index(after)
    cr = {n: {'before': room_signature(br[n]) if n in br else None,
              'after': room_signature(ar[n]) if n in ar else None}
          for n in sorted(set(br) | set(ar))
          if (room_signature(br[n]) if n in br else None) != (room_signature(ar[n]) if n in ar else None)}
    bc, ac = connection_index(before), connection_index(after)
    cc = {k: {'before': bc.get(k), 'after': ac.get(k)}
          for k in sorted(set(bc) | set(ac)) if bc.get(k) != ac.get(k)}
    return cr, cc


def assess_assertion(state, assertion):
    """Explicit independent assertion, with named-room paths rather than list indices.

    Supported: {kind:global,field:width,op:equals,value:12},
    {kind:room,name:salón,field:position_x,op:equals,value:1},
    {kind:room,name:salón,op:exists}, {kind:room,name:baño,op:absent},
    {kind:connection,rooms:[a,b],op:exists}, and inverse absent.
    """
    kind, op = assertion['kind'], assertion['op']
    if kind == 'global':
        target = (state or {}).get('global_space') or {}
    elif kind == 'room':
        matched = room_index(state).get(assertion['name'])
        target = room_signature(matched) if matched else None
    elif kind == 'connection':
        a, b = assertion['rooms']
        target = connection_index(state).get('|'.join(sorted((a, b))))
    else:
        raise ValueError(f'Unsupported assertion kind: {kind}')
    if op == 'exists':
        return target is not None and (kind != 'connection' or bool(target))
    if op == 'absent':
        return target is None or (kind == 'connection' and not target)
    if op != 'equals':
        raise ValueError(f'Unsupported assertion operator: {op}')
    if not isinstance(target, dict):
        return False
    field = assertion['field']
    actual = target.get(field)
    expected = assertion['value']
    if isinstance(actual, (int, float)) and not isinstance(actual, bool) and isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return abs(actual-expected) <= float(assertion.get('tolerance', 1e-6))
    return actual == expected


def oracle_rows(path):
    if not Path(path).is_file():
        raise ValueError(f'Oracle not found: {path}')
    doc = load_json(path)
    if not isinstance(doc.get('turns'), list):
        raise ValueError('Oracle must contain a turns array')
    indexed = {}
    for row in doc['turns']:
        key = (row['scenario'], int(row['turn']))
        if key in indexed:
            raise ValueError(f'Duplicate oracle key: {key}')
        indexed[key] = row
    return indexed


def reference_rows(path):
    if path is None:
        return {}
    if not Path(path).is_file():
        raise ValueError(f'Assertion reference not found: {path}')
    doc = load_json(path)
    indexed = {}
    for row in doc.get('turns', []):
        key = (row['scenario'], int(row['turn']))
        if key in indexed:
            raise ValueError(f'Duplicate assertion reference: {key}')
        if row.get('status') not in ('draft', 'verified'):
            raise ValueError(f'Assertion status must be draft or verified: {key}')
        if row.get('status') == 'verified' and not row.get('reviewer'):
            raise ValueError(f'Verified assertion must identify a reviewer: {key}')
        indexed[key] = row
    return indexed


def audit(trace_paths, oracle, references=None):
    references = references or {}
    rows = []
    details = []
    seen = set()
    for path in trace_paths:
        log = load_json(path)
        key = (path.parent.name, int(log['t']))
        if key in seen:
            raise ValueError(f'Duplicate trace for {key}; specify one campaign directory')
        seen.add(key)
        if key not in oracle:
            raise ValueError(f'Missing oracle annotation for {key}')
        ann = oracle[key]
        if ann.get('review_status') != 'verified':
            raise ValueError(f'Oracle annotation is not verified: {key}')
        if not ann.get('reviewer') or not ann.get('evidence'):
            raise ValueError(f'Incomplete verified review: {key}')
        before, after = log.get('prior_state'), log.get('backend_state')
        if not isinstance(before, dict) or not isinstance(after, dict):
            raise ValueError(f'Missing prior/backend state: {key}')
        decision = log.get('guard_decision')
        if decision not in VALID_DECISIONS:
            raise ValueError(f'Unrecognized decision for {key}: {decision}')
        changed_rooms, changed_connections = state_changes(before, after)
        global_changed = before.get('global_space') != after.get('global_space')
        atomic = digest(before) == digest(after) if decision == 'reject' else None
        allowed_rooms = set(ann.get('authorized_room_edits') or [])
        allowed_connections = {'|'.join(sorted(s.split('|'))) for s in ann.get('authorized_connection_edits') or []}
        unapproved_rooms = sorted(set(changed_rooms) - allowed_rooms)
        unapproved_connections = sorted(set(changed_connections) - allowed_connections)
        # Scope annotations are proposals, not verified permissions. Missing permissions
        # produce a warning, not a scientifically validated preservation failure.
        scope_warning = bool(unapproved_rooms or unapproved_connections or (global_changed and key[1] != 1))
        expected = ann.get('expected_decision')
        draft_decision_match = (decision == expected) if expected in VALID_DECISIONS else None
        ref = references.get(key)
        assertions = (ref or {}).get('assertions') or []
        check_results = [{'assertion':a, 'passed':assess_assertion(after, a)} for a in assertions]
        assertions_pass = all(item['passed'] for item in check_results) if check_results else None
        metadata_path = path.parent.parent / 'run_metadata.json'
        metadata = load_json(metadata_path) if metadata_path.is_file() else {}
        revision = metadata.get('git_revision') or 'unknown'
        issue_count = (log.get('backend_audit') or {}).get('issue_count')
        if issue_count is None and isinstance((log.get('backend_audit') or {}).get('issues'), list):
            issue_count = len(log['backend_audit']['issues'])
        row = dict(
            scenario=key[0], turn=key[1], decision=decision,
            reviewer=ann['reviewer'], reviewer_fidelity=ann['fidelity'],
            expected_decision_draft=expected, decision_matches_draft=draft_decision_match,
            atomic_rejection=atomic, backend_issue_count=issue_count,
            changed_room_names=';'.join(changed_rooms),
            changed_connection_pairs=';'.join(changed_connections),
            global_changed=global_changed,
            unapproved_room_changes=';'.join(unapproved_rooms),
            unapproved_connection_changes=';'.join(unapproved_connections),
            scope_review_required=scope_warning,
            assertion_reference_status=(ref or {}).get('status', 'missing'),
            state_assertions_checked=len(check_results), state_assertions_pass=assertions_pass,
            git_revision=revision, source_file=str(path),
        )
        rows.append(row)
        details.append(dict(scenario=key[0], turn=key[1],
                            reviewer_evidence=ann['evidence'],
                            changed_rooms=changed_rooms, changed_connections=changed_connections,
                            unapproved_rooms=unapproved_rooms,
                            unapproved_connections=unapproved_connections,
                            assertion_results=check_results,
                            notes=(ref or {}).get('notes'),
                            flags=[flag for flag, yes in (
                                ('DRAFT_DECISION_MISMATCH', draft_decision_match is False),
                                ('SCOPE_REVIEW_REQUIRED', scope_warning),
                                ('STATE_ASSERTIONS_FAILED', assertions_pass is False),
                                ('ASSERTIONS_NOT_AUTHORED', not check_results),
                                ('REFERENCE_NOT_INDEPENDENTLY_VERIFIED', (ref or {}).get('status') != 'verified'),
                            ) if yes]))
    unused = sorted(set(oracle)-seen)
    if unused:
        raise ValueError(f'Oracle has annotations not found in traces: {unused}')
    return rows, details


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row['scenario']].append(row)
    def stat(items):
        assessed = [r for r in items if r['reviewer_fidelity'] in ('fulfilled','not_fulfilled')]
        atomic = [r for r in items if r['decision']=='reject']
        audited = [r for r in items if r['backend_issue_count'] is not None]
        refs = [r for r in items if r['assertion_reference_status']=='verified' and r['state_assertions_checked']>0]
        return dict(turns=len(items),reviewer_fulfilled=sum(r['reviewer_fidelity']=='fulfilled' for r in assessed),
                    reviewer_evaluable=len(assessed),
                    reviewer_fidelity_rate=round(sum(r['reviewer_fidelity']=='fulfilled' for r in assessed)/len(assessed),6) if assessed else None,
                    draft_decision_matches=sum(r['decision_matches_draft'] is True for r in items),
                    draft_decision_compared=sum(r['decision_matches_draft'] is not None for r in items),
                    atomic_rejections_preserved=sum(r['atomic_rejection'] is True for r in atomic),
                    atomic_rejections_total=len(atomic),
                    backend_consistent=sum(r['backend_issue_count']==0 for r in audited),
                    backend_audited=len(audited),
                    provisional_assertion_turns=sum(r['state_assertions_checked']>0 and r['assertion_reference_status']=='draft' for r in items),
                    independently_verified_assertion_turns=len(refs),
                    independently_verified_assertion_pass=sum(r['state_assertions_pass'] is True for r in refs),
                    scope_review_required=sum(r['scope_review_required'] for r in items))
    revisions=sorted({r.get('git_revision', 'unknown') for r in rows})
    return dict(total=stat(rows), by_scenario={k:stat(v) for k,v in sorted(groups.items())},
                git_revisions=revisions,
                warnings=['MIXED_GIT_REVISIONS: do not pool as a single frozen-code campaign.'] if len(revisions)>1 else [],
                limitations=['Reviewer fidelity labels are not automatic state validation.',
                             'Proposed decision outcomes and scope permissions are drafts, not an independently adjudicated oracle.',
                             'Only reviewer-approved independent assertions may contribute to verified state fulfillment.',
                             'Mixed Git revisions require provenance checks before pooling benchmark results.'])


def write_csv(path, rows):
    with path.open('w', encoding='utf-8', newline='') as file:
        writer=csv.DictWriter(file, fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)


def main(argv=None):
    parser=argparse.ArgumentParser(description='Offline semantic decision, state and preservation audit (run from repository root)')
    parser.add_argument('--runs',required=True,type=Path)
    parser.add_argument('--oracle',required=True,type=Path)
    parser.add_argument('--assertions',type=Path,default=None)
    parser.add_argument('--out',required=True,type=Path)
    args=parser.parse_args(argv)
    try:
        rows,details = audit(find_traces(args.runs), oracle_rows(args.oracle), reference_rows(args.assertions))
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as err:
        parser.error(str(err))
    args.out.mkdir(parents=True,exist_ok=True)
    write_csv(args.out/'semantic_turn_metrics.csv',rows)
    summary=summarize(rows)
    (args.out/'semantic_audit_summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf-8')
    (args.out/'semantic_audit_details.json').write_text(json.dumps(details,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(summary['total'],indent=2,ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
