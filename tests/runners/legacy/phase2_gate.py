"""Conservative pilot gate for M3 error recovery; NOT a paper metric.

Checks deliberate invalid moves still reject, while valid correction turns
can proceed. Does not verify semantic fidelity or independently certify maps.
"""
import argparse
import json
from pathlib import Path


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--run',required=True,type=Path,help='Output directory containing M3/turn_XX.json')
    a=p.parse_args()
    expected={11:'reject',12:'accept',13:'reject',14:'accept',15:'reject',16:'accept'}
    bad=[]
    for t,outcome in expected.items():
        target=a.run/'M3'/f'turn_{t:02d}.json'
        if not target.is_file():
            bad.append(f'{target} missing')
            continue
        data=json.loads(target.read_text(encoding='utf-8'))
        got=data.get('guard_decision')
        if got!=outcome:
            bad.append(f'M3 turn {t}: expected {outcome}, observed {got}')
        if (data.get('backend_audit') or {}).get('issue_count',99):
            bad.append(f'M3 turn {t}: backend geometry audit issues')
    if bad:
        print('PILOT GATE FAILED (not proof of a defective algorithm by itself):')
        for item in bad:print(' - '+item)
        raise SystemExit(2)
    print('M3 pilot gate passed: selected observed decisions match protocol hypotheses.')
    print('This is NOT independent evidence of instruction fidelity; inspect turn JSON manually.')


if __name__=='__main__':main()
