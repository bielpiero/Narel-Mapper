"""Tests for the trace integrity auditor, independent of any LLM backend."""
import json
from pathlib import Path
from tests.evaluation.trace_audit import audit,describe_scenario

def make_turn(n,before,after,decision):
    return {'t':n,'prior_state':before,'backend_state':after,'guard_decision':decision,
            'backend_audit':{'issue_count':0},'seconds':1.0}

def test_reject_rollback_is_checked(tmp_path):
    p=tmp_path/'M3';p.mkdir()
    (p/'turn_01.json').write_text(json.dumps(make_turn(1,{'rooms':[]},{'rooms':[{'name':'bad'}]},'reject')))
    r=describe_scenario(p)
    assert any('rejected turn changed' in d for d in r['diagnostics'])

def test_no_change_accept_is_flagged_for_review_not_called_failure(tmp_path):
    p=tmp_path/'M4';p.mkdir()
    (p/'turn_01.json').write_text(json.dumps(make_turn(1,{'rooms':[]},{'rooms':[]},'accept')))
    r=audit(tmp_path)
    assert any('semantic review' in d for d in r['scenario_runs'][0]['diagnostics'])

def test_missing_turn_number_is_reported(tmp_path):
    p=tmp_path/'M1';p.mkdir()
    (p/'turn_02.json').write_text(json.dumps(make_turn(2,{},{} ,'defer')))
    assert any('Missing or duplicated' in d for d in describe_scenario(p)['diagnostics'])
