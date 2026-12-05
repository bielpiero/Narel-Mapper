"""Unified NAREL-Mapper test orchestration. Launch from repository root.

No expensive model calls unless --suite pilot/full/heavy/stress/baselines is selected.
Original captures and metadata are retained for reproducibility.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

HERE=Path(__file__).resolve().parent
TESTS=HERE.parent

def execute(command, cwd, env=None):
    print('>',' '.join(map(str,command)),flush=True)
    subprocess.run([str(s) for s in command],cwd=str(cwd),env=env,check=True)

def main():
    ap=argparse.ArgumentParser(description='NAREL-Mapper consolidated validation and experimental suites')
    ap.add_argument('--repo',required=True,type=Path)
    ap.add_argument('--suite',required=True,choices=('quick','unit','integration','regression','robustness','pilot','full','heavy','stress','ablations','scaling','audit','baselines'))
    ap.add_argument('--runs',type=int,default=None,help='Independent repeats, defaults: pilot=1, full=1, heavy=3, stress=3')
    ap.add_argument('--out',type=Path,default=None)
    ap.add_argument('--scenario',choices=('M1','M2','M3','M4','all'),default=None)
    ap.add_argument('--no-images',action='store_true')
    ap.add_argument('--sizes',nargs='+',type=int,default=[3,5,8,15,30,60,120])
    ap.add_argument('--model',default=None,help='Optional Ollama model override (requires provider=ollama); model must already be installed')
    args=ap.parse_args()
    root=args.repo.resolve()
    if not (root/'graph/map_graph.py').is_file():ap.error('Invalid --repo: graph/map_graph.py not found')
    if args.runs is not None and args.runs<1:ap.error('--runs must be positive')
    default_out=root/'tests'/'outputs'/args.suite
    output=(args.out or default_out).resolve()
    env=os.environ.copy()
    env['PYTHONPATH']=str(root)+os.pathsep+env.get('PYTHONPATH','')
    if args.model:
        if env.get('LLM_PROVIDER','ollama').lower()!='ollama':ap.error('--model only supported for Ollama')
        env['OLLAMA_MODEL']=args.model
    py=sys.executable
    if args.suite in ('quick','unit','integration','regression','robustness'):
        cmd=[py,'-m','pytest','tests','-q']
        if args.suite=='quick':cmd += ['-m','not slow and not llm']
        else:cmd += ['-m',args.suite]
        execute(cmd,root,env)
        return
    output.mkdir(parents=True,exist_ok=True)
    if args.suite=='scaling':
        execute([py,TESTS/'scalability'/'benchmark_validation.py','--sizes',*map(str,args.sizes),'--out',output/'validator_scaling.csv'],root,env)
        return
    if args.suite in ('audit','ablations'):
        if args.suite=='audit':
            execute([py,TESTS/'evaluation'/'trace_audit.py','--runs',output,'--out',output/'trace_audit.json'],root,env)
            execute([py,TESTS/'evaluation'/'make_annotation_template.py','--runs',output,'--out',output/'human_annotations_UNVERIFIED.csv'],root,env)
        else:
            execute_ablations(py,root,env,output)
        return
    if args.suite=='baselines':
        execute([py,TESTS/'baselines'/'run_baselines.py','--repo',root,'--out',output],root,env)
        return
    if args.suite=='stress':
        n=args.runs or 3
        # The stress runner is now located under tests/runners; several
        # existing tests import its fixed fixtures through the tests package.
        execute([py,TESTS/'runners'/'stress_test.py','--out',output/'stress_test','--runs',n],root,env)
        return
    n=args.runs or (3 if args.suite=='heavy' else 1)
    scenarios=[args.scenario] if args.scenario else (['M3','M4'] if args.suite=='pilot' else ['all'])
    env['MAPPER_MODE']='legacy'
    manifest={'timestamp_utc':datetime.now(timezone.utc).isoformat(),'suite':args.suite,
              'repeat_count':n,'scenarios':scenarios,'model_override':args.model,
              'note':'Do not infer instruction accuracy from guard acceptance alone.'}
    (output/'orchestration.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    for i in range(1,n+1):
        runroot=output/f'run_{i:02d}'
        for scenario in scenarios:
            destination=runroot
            scenario_target=runroot if scenario=='all' else runroot/scenario
            if scenario_target.exists() and any(scenario_target.iterdir()):
                raise SystemExit(f'Output already exists and is not empty: {scenario_target}. Choose a new --out to avoid overwriting runs.')
            command=[py,HERE/'iros_mapper_runner.py','--repo',root,'--scenario',scenario,'--out',destination]
            if args.no_images:command.append('--no-images')
            execute(command,root,env)
        if args.suite in ('full','heavy'):
            execute_ablations(py,root,env,runroot)
    execute([py,TESTS/'evaluation'/'trace_audit.py','--runs',output,'--out',output/'trace_audit.json'],root,env)
    execute([py,TESTS/'evaluation'/'make_annotation_template.py','--runs',output,'--out',output/'human_annotations_UNVERIFIED.csv'],root,env)
    if args.suite=='heavy':
        execute([py,TESTS/'scalability'/'benchmark_validation.py','--out',output/'validator_scaling.csv'],root,env)
    print('Completed suite:',args.suite,'results:',output)

def execute_ablations(py,root,env,runs):
    found=0
    for folder in ([runs] if list(runs.glob('M*/turn_*.json')) else sorted(x for x in runs.glob('run_*') if x.is_dir())):
        if not list(folder.glob('M*/turn_*.json')):continue
        execute([py,HERE/'iros_replay_ablation.py','--runs',folder,'--out',folder/'paired_ablation.csv'],root,env)
        found+=1
    if not found: raise SystemExit(f'No complete scenario trace directories found in {runs}')

if __name__=='__main__':main()
