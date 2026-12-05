"""Lightweight NAREL-Mapper LangGraph smoke test, WITHOUT Ollama or API calls.

Run from the root of your checked-out Narel-Mapper repository after installing
requirements: python path/to/iros_graph_smoke_no_llm.py
This checks the INTEGRATION of graph state, not language understanding.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys

# Prefer the working directory: the user should run this from the repository root.
repo = Path.cwd()
if not (repo / 'graph' / 'map_graph.py').exists():
    raise SystemExit('Ejecuta este script desde la carpeta raíz del repositorio Narel-Mapper.')
sys.path.insert(0, str(repo))

from models.semantic_models import AgentResponse
from graph import map_graph
from services import map_generator


def room(name, x, y, w, h):
    return {'name': name, 'position_x': x, 'position_y': y,
            'width': w, 'height': h, 'orientation': 0.0,
            'objects': [], 'nested_rooms': [], 'spatial_relation': None}


class DeterministicFakeChain:
    def invoke(self, variables):
        previous = variables.get('current_map') or {}
        state = copy.deepcopy(previous)
        prompt = variables['message']
        if prompt == '00:init':
            state = {'global_space': {'name':'SmokeTest', 'width':16, 'height':16},
                     'rooms':[], 'connections':[], 'pending_rooms':[],
                     'pending_connections':[], 'blocked_connections':[]}
        elif prompt == '01:living':
            state['rooms'].append(room('living', 5.5, 5, 5, 6))
        elif prompt == '02:kitchen':
            state['rooms'].append(room('kitchen', 5.5, 11, 4, 4))
        elif prompt == '03:overlap':
            state['rooms'].append(room('room_1', 4, 12, 3, 3))
        elif prompt == '04:repair':
            # room_1 was REJECTED, so it must be recreated as a corrected proposal.
            assert not any(r['name'] == 'room_1' for r in state['rooms'])
            state['rooms'].append(room('room_1', 1.5, 12, 3, 3))
        elif prompt == '05:defer':
            state['pending_rooms'].append({'name': 'hall', 'width': None, 'height': None})
        elif prompt == '06:bad-door':
            state['connections'].append({'origin_room': 'room_1',
                  'destination_room': 'kitchen', 'connection_type': 'door',
                  'width': 1.0, 'wall_position': 'east', 'wall_offset': 1.0})
        else:
            raise AssertionError(f'Unexpected prompt: {prompt}')
        return AgentResponse.model_validate({'agent_response': 'Synthetic response.',
                                             'updated_map': state, 'move_intents': None})


# No model is downloaded or queried. This replaces ONLY the LLM invocation.
map_graph._get_llm_chain = lambda: DeterministicFakeChain()
map_generator.reset_state()

steps = [('00:init', 'accept'), ('01:living', 'accept'),
         ('02:kitchen', 'accept'), ('03:overlap', 'reject'),
         ('04:repair', 'accept'), ('05:defer', 'defer'),
         ('06:bad-door', 'reject')]

print('NAREL-Mapper: LangGraph mock integration smoke (NO LLM)')
for prompt, expected in steps:
    before = copy.deepcopy(map_generator.get_runtime_snapshot()['graph_state'].get('semantic_map'))
    r = map_generator.process_message(prompt)
    actual = r.get('commit_decision')
    after = r.get('semantic_map')
    errors = r.get('validation_errors') or []
    print(f'{prompt:12s} expected={expected:6s} got={actual!s:6s} issues={len(errors)}')
    assert actual == expected, f'{prompt}: expected {expected}, got {actual}; response={r.get("agent_response")}'
    assert r.get('last_candidate_map') is not None, f'{prompt}: post-layout candidate not captured'
    assert r.get('last_pre_turn_map') is not None, f'{prompt}: pre-turn state not captured'
    if expected == 'reject':
        assert after == (before or {}), f'{prompt}: rejected update corrupted accepted map'
    if prompt == '03:overlap':
        assert any(z.get('code') == 'C3' for z in errors), f'Overlap not reported: {errors}'
    if prompt == '05:defer':
        assert len(after.get('pending_rooms', [])) == 1, 'Pending room not retained'
    if prompt == '06:bad-door':
        assert any(z.get('code') == 'C4' for z in errors), f'Bad door not reported: {errors}'
print('PASS: 7/7 state transitions; this does NOT evaluate Ollama or the baseline.')
