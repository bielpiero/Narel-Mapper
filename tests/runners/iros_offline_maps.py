"""Create deterministic, reproducible M4 test maps without Ollama.

Outputs are fixture-based backend results, *not* LLM-experiment observations.
"""
from __future__ import annotations
import copy
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE))
from services.commit_guard import apply_guard, validate_map


def room(name,x,y,w,h,nested=None):
    return {"name":name,"position_x":x,"position_y":y,"width":w,"height":h,
            "orientation":0,"objects":[],"nested_rooms":nested or [],"spatial_relation":None}


def con(a,b,wall,offset,width=1):
    return {"origin_room":a,"destination_room":b,"connection_type":"door","width":width,"wall_position":wall,"wall_offset":offset}


def render(m:dict, filename:Path, title:str, invalid:bool=False):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    fig,ax=plt.subplots(figsize=(5,5),dpi=180)
    gs=m["global_space"]
    ax.add_patch(Rectangle((0,0),gs["width"],gs["height"],facecolor="none",edgecolor="#565656",linewidth=1.4,linestyle="--"))
    def walk(rooms,ox=0.,oy=0.,depth=0):
        for r in rooms:
            x,y=ox+r["position_x"],oy+r["position_y"]
            color="#E7EEF2" if depth==0 else "#B9CBCF"
            edge="#B82020" if invalid and r["name"]=="room_1" else "#213D54"
            ax.add_patch(Rectangle((x,y),r["width"],r["height"],facecolor=color,edgecolor=edge,linewidth=1.7,alpha=.8))
            ax.text(x+r["width"]/2,y+r["height"]/2,r["name"].replace("_"," "),ha="center",va="center",fontsize=8,weight="medium")
            walk(r.get("nested_rooms") or [],x,y,depth+1)
    walk(m.get("rooms") or [])
    ax.set_xlim(-.4,gs["width"]+.4);ax.set_ylim(-.4,gs["height"]+.4)
    ax.set_aspect("equal",adjustable="box")
    ax.set_xticks(range(0,int(gs["width"])+1,2));ax.set_yticks(range(0,int(gs["height"])+1,2))
    ax.grid(linewidth=.35,alpha=.4,color="#777777")
    ax.set_xlabel("X (m)");ax.set_ylabel("Y (m)");ax.set_title(title,fontsize=10)
    fig.tight_layout(pad=1);fig.savefig(filename,facecolor="white");plt.close(fig)


def main():
    out=HERE/"offline_maps";out.mkdir(parents=True,exist_ok=True)
    base={"global_space":{"name":"M4","width":16,"height":16},"rooms":[],"connections":[],"pending_rooms":[],"pending_connections":[],"blocked_connections":[]}
    stages=[]
    def stage(name,candidate,render_candidate=False):
        nonlocal base
        r=apply_guard(base,candidate)
        record={"step":name,"decision":r["decision"],"issues":r["validation_errors"],"rooms_before":len(base["rooms"]),"rooms_after":len(r["committed_map"]["rooms"])}
        stages.append(record)
        (out/(name+"_result.json")).write_text(json.dumps({"record":record,"committed_map":r["committed_map"],"candidate_map":candidate},ensure_ascii=False,indent=2))
        if render_candidate:
            render(candidate,out/(name+"_candidate.png"),name+" (proposed)",invalid=bool(r["validation_errors"]))
        base=r["committed_map"]
        render(base,out/(name+"_committed.png"),name+" (committed)")
        return r
    proposal=copy.deepcopy(base)
    proposal["pending_rooms"].append({"name":"living_room","width":None,"height":None,"spatial_relation":None})
    stage("01_deferred_room",proposal)
    proposal=copy.deepcopy(base);proposal["pending_rooms"]=[];proposal["rooms"].append(room("living_room",5.5,5,5,6))
    stage("02_resolved_room",proposal)
    proposal=copy.deepcopy(base);proposal["rooms"].append(room("kitchen",5.5,11,4,4));proposal["connections"].append(con("living_room","kitchen","north",2))
    stage("03_kitchen",proposal)
    proposal=copy.deepcopy(base);proposal["rooms"].append(room("room_1",4,12,3,3))
    assert stage("04_overlap_rejected",proposal,True)["decision"]=="reject"
    proposal=copy.deepcopy(base);proposal["rooms"].append(room("room_1",1.5,11,4,4));proposal["connections"].append(con("room_1","kitchen","east",2))
    stage("05_room_corrected",proposal)
    proposal=copy.deepcopy(base);proposal["rooms"][2]["nested_rooms"].append(room("bathroom",0,0,2,2))
    stage("06_nested_bathroom",proposal)
    proposal=copy.deepcopy(base);proposal["connections"].append(con("bathroom","kitchen","east",.5))
    assert stage("07_invalid_door_rejected",proposal)["decision"]=="reject"
    proposal=copy.deepcopy(base);proposal["connections"].append(con("bathroom","room_1","north",0.8,width=.9))
    stage("08_valid_nested_door",proposal)
    assert not validate_map(base)
    summary={"type":"OFFLINE synthetic fixtures; no LLM inference","number_stages":len(stages),"stages":stages}
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__=="__main__":main()
