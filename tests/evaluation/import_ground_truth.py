"""Import human-adjudicated CSV decisions into Phase 3.0's oracle schema.

Run from the repository root. Never infers fidelity from the model output.
"""
from __future__ import annotations
import argparse
import csv
import json
from pathlib import Path

ALLOWED = {'fulfilled', 'not_fulfilled', 'not_applicable'}


def import_reviews(draft: dict, rows: list[dict]) -> dict:
    result = json.loads(json.dumps(draft))
    by_key = {(r['scenario'], str(r['turn'])): r for r in result['turns']}
    if len(by_key) != 40:
        raise ValueError('Expected exactly 40 distinct scenario/turn entries in the draft')
    seen = set()
    for r in rows:
        key = (r['scenario'].strip(), str(int(r['turn'])))
        if key in seen or key not in by_key:
            raise ValueError(f'Duplicate or unknown scenario/turn: {key}')
        seen.add(key)
        target = by_key[key]
        if r['instruction'].strip() != target['instruction']:
            raise ValueError(f'Instruction mismatch: {key}')
        status = (r.get('review_status') or '').strip().lower()
        fidelity = (r.get('fidelity') or '').strip().lower()
        reviewer = (r.get('reviewer') or '').strip()
        evidence = (r.get('evidence') or '').strip()
        if status not in ('', 'unverified', 'verified'):
            raise ValueError(f'Invalid review_status: {key}')
        if status == 'verified':
            if fidelity not in ALLOWED or len(reviewer) < 2 or len(evidence) < 12:
                raise ValueError(f'{key}: verified requires a fidelity label, reviewer and meaningful evidence')
            # Never silently change reference interpretation on import.
            if (r.get('expected_decision') or '').strip() != str(target['expected_decision']):
                raise ValueError(f'{key}: draft expected_decision changed. Edit and adjudicate the JSON independently first.')
            target.update(review_status='verified', fidelity=fidelity, reviewer=reviewer, evidence=evidence)
        elif any((fidelity, reviewer, evidence)):
            raise ValueError(f'{key}: review information given without review_status=verified')
    result['source'] = 'Human-reviewed scenario oracle; only verified entries scored'
    result['verified_count'] = sum(x['review_status'] == 'verified' for x in result['turns'])
    return result


def main():
    p = argparse.ArgumentParser(description='Import reviewed fidelity labels; offline, no LLM')
    p.add_argument('--csv', type=Path, default=Path('tests/evaluation/ground_truth/M1_M4_REVIEW.csv'))
    p.add_argument('--draft', type=Path, default=Path('tests/evaluation/ground_truth/M1_M4_REVIEW.json'))
    p.add_argument('--out', type=Path, default=Path('tests/evaluation/ground_truth/M1_M4_VERIFIED.json'))
    a = p.parse_args()
    if a.out.resolve() == a.draft.resolve():
        p.error('Do not overwrite the source draft')
    with a.csv.open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    draft = json.loads(a.draft.read_text(encoding='utf-8'))
    result = import_reviews(draft, rows)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    if a.out.exists():
        p.error(f'Refusing to overwrite an existing oracle: {a.out}')
    a.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f"Imported {result['verified_count']}/40 verified annotations -> {a.out}")


if __name__ == '__main__':
    main()
