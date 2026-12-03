#!/usr/bin/env python3
"""Check complete first-turn metric compilation WITHOUT calling Ollama or changing files."""
from __future__ import annotations

import os
import sys

os.environ['MAPPER_METRIC_COMPILER'] = '1'

from services import incremental_mapper as mapper
import stress_test


def refuse_llm(*args, **kwargs):
    raise RuntimeError('The explicit metric verification must not call Ollama')


def main():
    original=mapper._plan
    mapper._plan=refuse_llm
    try:
        _, result=mapper.process_incremental_message(
            {'semantic_map':None,'messages':[], 'event_log':[]},stress_test.TURN_1)
    finally:
        mapper._plan=original
    data=result['semantic_map']
    counts=mapper._count_entities(data)
    audited=stress_test.audit(data,1)
    print('Decision:',result['commit_decision'])
    print('Regions:',counts['rooms'],'/ 8')
    print('Objects:',counts['objects'],'/ 16')
    print('Object geometry match:',audited['object_geometry_match'])
    print('Independent geometry issues:',audited['independent_issue_count'])
    print('Model calls:',result.get('last_llm_calls'))
    if result['validation_errors']:
        print('Errors:',result['validation_errors'])
    ok=(result['commit_decision']=='accept' and counts=={'rooms':8,'objects':16}
        and audited['room_geometry_match']==1.0 and audited['object_geometry_match']==1.0
        and audited['independent_issue_count']==0 and result['last_llm_calls']==0)
    print('V4 OFFLINE CHECK:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1

if __name__=='__main__':
    sys.exit(main())
