"""Evaluation-contract tests: commit status is not a semantic success metric."""

from services.phase25_semantics import assess_turn


def test_changed_state_without_ground_truth_is_unverified():
    before={'global_space':{'name':'X','width':10,'height':10},'rooms':[], 'connections':[]}
    after={**before,'rooms':[{'name':'x','position_x':1,'position_y':1,'width':2,'height':2}]}
    output,status,msg=assess_turn({'pre_turn_map':before,'user_input':'Crea habitación x'},
                                  {'decision':'accept','committed_map':after,'validation_errors':[]})
    assert output['decision']=='accept'
    assert status=='state_changed_unverified'
    assert msg is None


def test_clarification_does_not_claim_creation():
    before={'rooms':[],'connections':[]}
    output,status,_=assess_turn({'pre_turn_map':before,'user_input':'Crea sofá'},
                                {'decision':'defer','committed_map':before,'validation_errors':[{'code':'P24_CLARIFICATION','detail':'Missing dimensions'}]})
    assert status=='needs_clarification'
    assert output['committed_map']==before
