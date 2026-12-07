"""Create explicitly unverified annotation templates from existing traces.

Never copies expected decisions from the runner into ground truth labels.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from evaluate_traces import trace_files, load_json


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--runs',required=True,type=Path)
    ap.add_argument('--out',required=True,type=Path)
    a=ap.parse_args()
    rows=[]
    for p in trace_files(a.runs):
        record=load_json(p)
        rows.append({'scenario':p.parent.name,'turn':record['t'],'instruction':record.get('prompt'),
                     'review_status':'unverified','fidelity':None,'reviewer':None,'evidence':None,
                     'authorized_room_edits':[], 'authorized_connection_edits':[],
                     'expected_decision':None,'state_assertions':[],
                     'annotation_notes':'Manually establish intended changes and justified dependencies before marking verified.'})
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps({'schema_version':'phase30-v1','source':'human-review-required',
                                 'warning':'No ground truth is inferred from model decisions or hypotheses.',
                                 'turns':rows},ensure_ascii=False,indent=2),encoding='utf-8')
    print('Created',len(rows),'UNVERIFIED annotations:',a.out)

if __name__=='__main__':main()
