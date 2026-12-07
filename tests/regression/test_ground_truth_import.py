import csv
import importlib.util
import json
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / 'evaluation' / 'import_ground_truth.py'
spec = importlib.util.spec_from_file_location('import_ground_truth', TARGET)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def sample():
    draft={'turns':[{'scenario':'M1','turn':i,'instruction':f'Instruction {i}', 'expected_decision':'accept', 'review_status':'unverified', 'fidelity':None} for i in range(1,41)]}
    rows=[{'scenario':'M1','turn':str(i),'instruction':f'Instruction {i}', 'expected_decision':'accept', 'review_status':'unverified', 'fidelity':'', 'reviewer':'', 'evidence':''} for i in range(1,41)]
    return draft,rows


def test_no_hallucinated_verified_labels():
    draft, rows=sample()
    out=module.import_reviews(draft,rows)
    assert out['verified_count']==0
    assert all(r['fidelity'] is None for r in out['turns'])


def test_human_verified_label_imports():
    draft, rows=sample()
    rows[0].update(review_status='verified',fidelity='not_fulfilled',reviewer='Independent Reviewer',evidence='Compared instruction with trace and checked missing object')
    out=module.import_reviews(draft,rows)
    assert out['verified_count']==1
    assert out['turns'][0]['fidelity']=='not_fulfilled'


def test_missing_evidence_rejected():
    draft, rows=sample()
    rows[0].update(review_status='verified',fidelity='fulfilled',reviewer='Reviewer',evidence='')
    try:
        module.import_reviews(draft,rows)
    except ValueError:
        return
    assert False


def test_changed_instruction_rejected():
    draft, rows=sample()
    rows[0]['instruction']='Mismatched'
    try:
        module.import_reviews(draft,rows)
    except ValueError:
        return
    assert False
