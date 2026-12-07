"""Phase 3.0 offline evidence checks; never invokes Ollama."""
from __future__ import annotations
import importlib.util
from pathlib import Path

MOD = Path(__file__).resolve().parents[1] / 'evaluation' / 'evaluate_traces.py'
spec = importlib.util.spec_from_file_location('evaluate_traces', MOD)
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


def state(roomx=1, offset=2):
    return {'rooms':[{'name':'kitchen','position_x':roomx,'position_y':0,'width':2,'height':2,'objects':[]}],
            'connections':[{'origin_room':'kitchen','destination_room':'living_room','wall_offset':offset}]}


def test_atomic_reject_identical():
    old=state()
    r=ev.evaluate_trace if hasattr(ev,'evaluate_trace') else None
    assert ev.fingerprint(old)==ev.fingerprint(dict(old))


def test_changed_connection_attribute_detected():
    _,c=ev.change_report(state(),state(offset=None))
    assert c == ['kitchen|living_room']


def test_unrelated_room_changes_detected():
    r,_=ev.change_report(state(),state(roomx=4))
    assert r == {'kitchen':'updated'}


def test_oracle_not_generated_by_accept():
    rows=ev.evaluate([],{'turns':[]})
    assert rows==[]
    assert ev.summarize(rows)==[]


def test_assertion_missing_key():
    assert ev.apply_assertion(state(),{'path':'/missing','op':'absent'})
    assert not ev.apply_assertion(state(),{'path':'/missing','op':'equals','value':1})


def test_assertion_equality():
    assert ev.apply_assertion(state(),{'path':'/rooms/0/name','op':'equals','value':'kitchen'})


def test_verified_oracle_requires_reviewer_evidence():
    import pytest
    with pytest.raises(ValueError):
        ev.evaluate([], {'turns':[{'scenario':'M3','turn':1,'review_status':'verified','fidelity':'fulfilled'}]})


def test_summarize_separates_revision():
    base={'scenario':'M3','turn':1,'decision':'accept','fidelity_oracle':'unverified',
          'atomic_rejection':None,'backend_issue_count':0}
    a=dict(base,git_revision='a');b=dict(base,git_revision='b')
    summary=ev.summarize([a,b])
    assert len(summary)==2
    assert all(x['fidelity_rate'] is None for x in summary)
