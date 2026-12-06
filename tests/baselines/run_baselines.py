# NAREL_PHASE26_DIAGNOSTICS_V1
"""Execute separately implemented, explicitly registered end-to-end baselines.

Will fail rather than fabricating a baseline from a guarded replay.
Each baseline must be a command producing a genuine independent conversation trace.
"""
from __future__ import annotations
import argparse,json,subprocess
from pathlib import Path

REQUIRED={'direct_llm','llm_with_history','llm_with_structured_memory'}

def main():
    p=argparse.ArgumentParser();    p.add_argument('--config',type=Path,default=Path(__file__).with_name('baseline_commands.json'))
    p.add_argument('--out',required=True,type=Path);a=p.parse_args()
    root=Path.cwd().resolve()
    if not (root/'graph/map_graph.py').is_file():
        p.error('Run from Narel-Mapper repository root')
    config=json.loads(a.config.read_text(encoding='utf-8'))
    baselines=config.get('baselines') or {}
    missing=REQUIRED-set(baselines)
    if missing:raise SystemExit('Not implemented/configured: '+', '.join(sorted(missing))+
        '. This is intentional: offline replay is NOT an end-to-end baseline.')
    a.out.mkdir(parents=True,exist_ok=True)
    for name in sorted(REQUIRED):
        cmd=baselines[name].get('command')
        if not isinstance(cmd,list) or not cmd or any(not isinstance(x,str) or not x for x in cmd):
            raise SystemExit(f'Baseline {name}: command must be a nonempty string list; no placeholder claims permitted')
        replace={'{repo}':str(root),'{out}':str((a.out/name).resolve())}
        parsed=[replace.get(x,x) for x in cmd]
        (a.out/name).mkdir(parents=True,exist_ok=True)
        print('Baseline:',name,parsed,flush=True)
        subprocess.run(parsed,cwd=root,check=True)
        if not list((a.out/name).rglob('turn_*.json')):
            raise SystemExit(f'Baseline {name}: no independent turn traces produced')
if __name__=='__main__': main()
