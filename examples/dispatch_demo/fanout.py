"""Bounded nested fan-out for pure handlers from the standalone example."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from time import perf_counter_ns
import uuid

from . import engine

MAX={"depth":16,"width":64,"nodes":1024,"workers":16}


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def resolve(value,limits):
    spec=json.loads(Path(__file__).with_name("template.json").read_text(encoding="utf8"))
    cap=spec["limits"]={**spec["limits"],**limits}
    if set(cap)!=set(MAX) or any(type(v)!=int or not 1<=v<=MAX[k] for k,v in cap.items()):
        raise ValueError("Invalid limits")
    if (spec["schema"]!="integer-tree/1" or spec["join"]!="sum"
            or not set(spec["allowed"])<={"double","finish"}):
        raise ValueError("Unknown template")
    steps={}
    def build(data,key,level):
        if level>cap["depth"] or len(steps)>=cap["nodes"]:
            raise ValueError("Plan budget exhausted")
        if type(data)==list:
            if len(data)>cap["width"]:
                raise ValueError("Too many branches")
            children=[key+"."+str(i) for i in range(len(data))]
            steps[key]=dict(kind="sum",children=children)
            for path,item in zip(children,data):
                build(item,path,level+1)
        else:
            if type(data)==int:
                kind=spec["routes"]["odd" if data%2 else "even"]
            elif isinstance(data,dict) and set(data)=={"kind","value"}:
                kind,data=data["kind"],data["value"]
            else:
                raise ValueError("Unknown input")
            if type(data)!=int or kind not in spec["allowed"]:
                raise ValueError("Node not allowed")
            steps[key]=dict(kind=kind,children=[],value=data)
    build(value,"0",0)
    return dict(template=spec,steps=steps)


def execute(task):
    key,node,values,fail=task
    started=perf_counter_ns()
    try:
        if fail:
            raise TimeoutError("Demonstration failure")
        result=sum(values) if node["kind"]=="sum" else engine.HANDLERS[node["kind"]](node["value"])
        if type(result)!=int:
            raise TypeError
        return key,dict(status="done",result=result,inputs=values,elapsed_ns=perf_counter_ns()-started)
    except Exception as exc:
        return key,dict(status="failed",error=type(exc).__name__,elapsed_ns=perf_counter_ns()-started)


class Fanout:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS trees(id TEXT PRIMARY KEY, state TEXT)")
        self.version=hashlib.sha256(Path(__file__).read_bytes()+Path(engine.__file__).read_bytes()).hexdigest()

    def close(self):
        self.db.close()

    def start(self,data,limits=None,fail_once=()):
        plan=resolve(data,{} if limits is None else limits)
        fail_once=list(fail_once)
        if not set(fail_once)<=plan["steps"].keys():
            raise ValueError("Invalid fault location")
        key=uuid.uuid4().hex
        state=dict(id=key,plan=plan,version=self.version,fingerprint=digest(plan),status="ready",
                   steps={k:dict(status="pending",attempt=0) for k in plan["steps"]},
                   fail_once=list(fail_once),events=[],wave=0)
        with self.db:
            self.db.execute("INSERT INTO trees VALUES(?,?)",(key,json.dumps(state)))
        return key

    def get(self,key):
        row=self.db.execute("SELECT state FROM trees WHERE id=?",(key,)).fetchone()
        if not row:
            raise KeyError(key)
        state=json.loads(row[0])
        if state["fingerprint"]!=digest(state["plan"]) or self.version!=state["version"]:
            raise ValueError("Changed plan or engine")
        return state

    def _store(self,state):
        self.db.execute("UPDATE trees SET state=? WHERE id=?",(json.dumps(state),state["id"]))
        return state

    def retry(self,key,branch,actor):
        if actor!="operator":
            raise PermissionError
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            state=self.get(key)
            if state["steps"].get(branch,{}).get("status")!="failed":
                raise ValueError("Only failed branches can be retried")
            state["steps"][branch]["status"]="pending"
            state["status"]="ready"
            state["events"].append(dict(event="retry",node=branch,actor=actor,wave=state["wave"]))
            return self._store(state)

    def advance(self,key):
        # Pure handlers only. Commit a whole wave, including errors, before scheduling joins.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            state=self.get(key)
            if state["status"]!="ready":
                return state
            steps=state["steps"]
            tasks=[]
            width=state["plan"]["template"]["limits"]["workers"]
            for branch,node in state["plan"]["steps"].items():
                if steps[branch]["status"]!="pending":
                    continue
                dependencies=[steps[child] for child in node["children"]]
                if all(d["status"]=="done" for d in dependencies):
                    tasks.append((branch,node,[d["result"] for d in dependencies],
                                  branch in state["fail_once"] and steps[branch]["attempt"]==0))
                    if len(tasks)>=width:
                        break
            if not tasks:
                state["status"]="paused"
                return self._store(state)
            state["wave"]+=1
            with ThreadPoolExecutor(max_workers=width) as pool:
                for branch,result in pool.map(execute,tasks):
                    attempt=steps[branch]["attempt"]+1
                    steps[branch]=dict(result,attempt=attempt)
                    state["events"].append(dict(event=result["status"],node=branch,wave=state["wave"],
                        attempt=attempt,key=key+"/"+branch,elapsed_ns=result["elapsed_ns"]))
            if steps["0"]["status"]=="done":
                state.update(status="completed",output=steps["0"]["result"])
            return self._store(state)

    def run(self,key):
        while True:
            state=self.advance(key)
            if state["status"]!="ready":
                return state


def demonstrate(path):
    with closing(Fanout(path)) as scheduler:
        key=scheduler.start([1,[2,3],4],fail_once=["0.1.0"])
        paused=scheduler.run(key)
    with closing(Fanout(path)) as scheduler:
        scheduler.retry(key,"0.1.0","operator")
        return dict(paused=paused,final=scheduler.run(key))


if __name__=="__main__":
    print(json.dumps(demonstrate(sys.argv[1] if len(sys.argv)>1 else "fanout.sqlite"),indent=2))
