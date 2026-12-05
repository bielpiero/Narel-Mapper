"""Offline validator scaling study, synthetic grid worlds (no inference calls)."""
from __future__ import annotations
import argparse
import csv
from math import ceil, sqrt
from pathlib import Path
from statistics import median
from time import perf_counter


def make_grid_map(count):
    side = ceil(sqrt(count))
    rooms=[]
    for i in range(count):
        x,y = i%side, i//side
        rooms.append({'name':f'r{i:05d}', 'position_x':float(x*4), 'position_y':float(y*4),
                      'width':3.0,'height':3.0,'orientation':0.,'objects':[],
                      'nested_rooms':[],'spatial_relation':None})
    return {'global_space':{'name':'synthetic_scaling','width':float(side*4+1),'height':float(side*4+1)},
            'rooms':rooms,'connections':[],'pending_rooms':[], 'pending_connections':[], 'blocked_connections':[]}


def benchmark(sizes, repeats=5):
    from services.commit_guard import validate_map
    output=[]
    for n in sizes:
        world=make_grid_map(n)
        measurements=[]
        for _ in range(repeats):
            start=perf_counter()
            issues=validate_map(world)
            measurements.append((perf_counter()-start)*1000.)
            if issues:
                raise RuntimeError(f'Grid of {n} rooms should be valid: {issues[:3]}')
        output.append({'rooms':n,'median_validation_ms':round(median(measurements),5),
                       'min_validation_ms':round(min(measurements),5),'max_validation_ms':round(max(measurements),5),
                       'repetitions':repeats})
    return output


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--sizes',nargs='+',type=int,default=[3,5,8,15,30,60,120])
    p.add_argument('--repeats',type=int,default=5)
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    if any(n<1 for n in args.sizes) or args.repeats<1: p.error('Positive sizes/repetitions required')
    data=benchmark(args.sizes,args.repeats)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f, fieldnames=data[0].keys());writer.writeheader();writer.writerows(data)
    for record in data:print(record)

if __name__=='__main__':main()
