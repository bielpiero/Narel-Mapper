#!/usr/bin/env python3
"""Run M5-M10 one scenario at a time; refuse to overwrite existing output."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil

VALID={f'M{i}' for i in range(5,11)}

def main():
    p=argparse.ArgumentParser(description='NAREL-Mapper prospective full-system scenario runner')
    p.add_argument('--scenario',required=True,choices=['M5','M6','M7','M8','M9','M10','all'])
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--no-images',action='store_true')
    p.add_argument('--list',action='store_true')
    a=p.parse_args()
    root=Path.cwd().resolve()
    if not (root/'graph/map_graph.py').is_file() or not (root/'tests/runners/iros_mapper_runner.py').is_file():p.error('Run from repository root')
    names=[f'M{i}' for i in range(5,11)] if a.scenario=='all' else [a.scenario]
    for name in names:
        path=root/'tests/scenarios'/f'{name}.json'
        if not path.is_file():p.error(f'Missing installed scenario: {path}')
        data=json.loads(path.read_text(encoding='utf-8'))
        if data['id']!=name:p.error(f'Wrong scenario ID: {path}')
        print(f'{name}: {len(data["turns"])} turns / {data["type"]}',flush=True)
    if a.list:return
    out=a.out.expanduser().resolve()
    if root==out or root in out.parents:p.error('Choose an output outside the repository')
    out.mkdir(parents=True,exist_ok=True)
    if any((out/name).exists() for name in names):
        p.error('At least one scenario output already exists. Choose a new --out or run only missing scenarios; no overwriting.')
    env=os.environ.copy();env['MAPPER_MODE']='legacy'
    for name in names:
        cmd=[sys.executable,str(root/'tests/runners/iros_mapper_runner.py'),'--scenario',name,'--out',str(out)]
        if a.no_images:cmd.append('--no-images')
        print('Starting',name,flush=True)
        subprocess.run(cmd,cwd=root,env=env,check=True)
        for shared, dedicated in [('run_metadata.json', 'run_metadata.json'), ('summary.csv', 'scenario_summary.csv')]:
            source=out/shared
            if source.is_file():shutil.copy2(source,out/name/dedicated)
    print('Saved outputs in',out)

if __name__=='__main__':main()
