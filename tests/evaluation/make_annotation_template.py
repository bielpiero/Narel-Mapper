"""Create a human-labeling CSV; no ground truth is automatically inferred."""
from __future__ import annotations
import argparse,csv,json
from pathlib import Path
from trace_audit import find_scenarios,load_turns
FIELDS=['source','scenario','turn','instruction','system_decision','scenario_expected_UNVERIFIED',
        'human_expected_decision','instruction_fulfilled_0_1','unrelated_entities_preserved_0_1',
        'reference_map_file','reviewer','notes']

def main():
    p=argparse.ArgumentParser();p.add_argument('--runs',required=True,type=Path);p.add_argument('--out',required=True,type=Path);a=p.parse_args()
    rows=[]
    for scenario in find_scenarios(a.runs):
        for t in load_turns(scenario):
            rows.append(dict(source=str(scenario.parent),scenario=scenario.name,turn=t.get('t'),
                instruction=t.get('prompt'),system_decision=t.get('guard_decision'),
                scenario_expected_UNVERIFIED=t.get('intended_outcome_hypothesis'),
                human_expected_decision='',instruction_fulfilled_0_1='',
                unrelated_entities_preserved_0_1='',reference_map_file='',reviewer='',notes=''))
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,FIELDS);w.writeheader();w.writerows(rows)
    print(f'{len(rows)} rows; independent human annotation required: {a.out}')
if __name__=='__main__':main()
