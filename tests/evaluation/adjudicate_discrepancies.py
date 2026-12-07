#!/usr/bin/env python3
"""Produce an offline, non-destructive adjudication worksheet from audit evidence."""
from __future__ import annotations
import argparse
import csv
import json
from pathlib import Path

FLAGS = {'SCOPE_REVIEW_REQUIRED', 'DRAFT_DECISION_MISMATCH'}
FIELDNAMES = ['scenario','turn','review_reason','original_instruction','reviewer_evidence','observed_room_changes','observed_connection_changes','unapproved_rooms','unapproved_connections','proposed_decision','observed_decision','adjudicator','adjudicated_decision','scope_decision','justification','status']

def run(details_path:Path,oracle_path:Path,out:Path,metrics_path:Path|None=None):
    details=json.loads(details_path.read_text(encoding='utf-8-sig'))
    oracle=json.loads(oracle_path.read_text(encoding='utf-8-sig'))
    if not isinstance(details,list) or not isinstance(oracle.get('turns'),list):
        raise ValueError('Expected audit details list and oracle object with turns list')
    refs={(str(x['scenario']),int(x['turn'])):x for x in oracle['turns']}
    metric_index={}
    if metrics_path:
        with metrics_path.open(newline='',encoding='utf-8-sig') as f:
            for x in csv.DictReader(f): metric_index[(str(x['scenario']),int(x['turn']))]=x
    rows=[]
    for item in details:
        flags=sorted(FLAGS.intersection(item.get('flags',[])))
        if not flags:continue
        key=(str(item['scenario']),int(item['turn']))
        ref=refs.get(key)
        if not ref:raise ValueError(f'No ground-truth annotation for {key}')
        metric=metric_index.get(key,{})
        rows.append({'scenario':key[0],'turn':key[1], 'review_reason':'; '.join(flags),
          'original_instruction':ref.get('instruction',''), 'reviewer_evidence':item.get('reviewer_evidence',''),
          'observed_room_changes':json.dumps(item.get('changed_rooms',{}),ensure_ascii=False),
          'observed_connection_changes':json.dumps(item.get('changed_connections',{}),ensure_ascii=False),
          'unapproved_rooms':json.dumps(item.get('unapproved_rooms',[]),ensure_ascii=False),
          'unapproved_connections':json.dumps(item.get('unapproved_connections',[]),ensure_ascii=False),
          'proposed_decision':ref.get('expected_decision',''),
          'observed_decision':metric.get('guard_decision',metric.get('decision','')),
          'adjudicator':'','adjudicated_decision':'','scope_decision':'','justification':'','status':'pending_review'})
    out.mkdir(parents=True,exist_ok=True)
    csv_path=out/'discrepancy_review.csv'
    if csv_path.exists():raise FileExistsError(f'Existing annotations will not be overwritten: {csv_path}')
    with csv_path.open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=FIELDNAMES);writer.writeheader();writer.writerows(rows)
    report={'total_flags':len(rows),'review_required':rows,'important':'No discrepancy is automatically classified as a system failure or as independently validated. Human adjudication required.'}
    (out/'discrepancy_report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(f'Created {csv_path} with {len(rows)} adjudication cases. No prior annotations modified.')
    for x in rows:print(f" {x['scenario']}-T{x['turn']}: {x['review_reason']}")
    return rows

def main():
    p=argparse.ArgumentParser(description='Generate adjudication worksheet from existing offline trace audit')
    p.add_argument('--details',type=Path,required=True)
    p.add_argument('--oracle',type=Path,required=True)
    p.add_argument('--turn-metrics',type=Path)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();run(a.details,a.oracle,a.out,a.turn_metrics)

if __name__=='__main__':main()
