"""Pure offline checks of the named-state assertion and audit engine."""
import importlib.util
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / 'evaluation' / 'audit_traces.py'
spec = importlib.util.spec_from_file_location('audit_traces', MODULE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def state(x=1):
    return {'global_space': {'name':'test','width':12,'height':12},
            'rooms':[{'name':'A','position_x':x,'width':2,'nested_rooms':[{'name':'B','position_x':0,'width':1,'nested_rooms':[]}]}],
            'connections':[{'origin_room':'A','destination_room':'B','wall_offset':2.0}]}


def test_named_room_and_nested_parent():
    assert module.assess_assertion(state(),{'kind':'room','name':'B','field':'parent','op':'equals','value':'A'})
    assert module.assess_assertion(state(),{'kind':'room','name':'A','field':'position_x','op':'equals','value':1})
    assert not module.assess_assertion(state(),{'kind':'room','name':'A','field':'position_x','op':'equals','value':3})


def test_named_connection_and_absence():
    assert module.assess_assertion(state(),{'kind':'connection','rooms':['B','A'],'op':'exists'})
    assert module.assess_assertion(state(),{'kind':'connection','rooms':['B','C'],'op':'absent'})


def test_structured_changes():
    changed, connections=module.state_changes(state(1),state(2))
    assert list(changed)==['A']
    assert not connections


def test_digest_is_order_independent_for_dicts():
    assert module.digest({'a':1,'b':2})==module.digest({'b':2,'a':1})


def test_summary_does_not_infer_verified_state_from_reviewer():
    row={'scenario':'M1','reviewer_fidelity':'fulfilled','decision':'accept','decision_matches_draft':True,
         'atomic_rejection':None,'backend_issue_count':0,'assertion_reference_status':'draft','state_assertions_checked':1,
         'state_assertions_pass':True,'scope_review_required':False}
    summary=module.summarize([row])['total']
    assert summary['reviewer_fulfilled']==1
    assert summary['independently_verified_assertion_turns']==0
    assert summary['provisional_assertion_turns']==1
