"""Serial demonstration only. Each transition and its audit entries commit together."""
import hashlib
import json
from pathlib import Path
import sqlite3
import uuid


def double(value):
    return value*2


def finish(value):
    return value+1


def log(value):
    return value


HANDLERS = {"double":double,"finish":finish,"log":log}
KINDS = {"double":"task","finish":"task","log":"observer","human":"approval"}
RIGHTS = {"operator":{"insert","remove","retry"},"reviewer":{"decide"}}


def validate(route,nodes):
    for name,spec in nodes.items():
        if (name not in KINDS or spec.get("kind")!=KINDS[name] or spec.get("in")!="int"
                or spec.get("out")!="int" or spec.get("temporary",False) is not (name in ("log","human"))
                or spec.get("safe_retry",False) is not (name=="finish")
                or type(spec.get("retries",0))!=int or not 0<=spec.get("retries",0)<=int(name=="finish")):
            raise ValueError("Implementation contract mismatch")
    if (not route or len(route)!=len(set(route)) or
            any(k not in nodes or k not in {*HANDLERS,"human"} for k in route)):
        raise ValueError("Unknown or repeated node")
    for src,dst in zip(route,route[1:]):
        if nodes[src]["out"]!=nodes[dst]["in"]:
            raise ValueError("Contract mismatch")


class Engine:
    def __init__(self,path):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, instance TEXT, data TEXT,
            utc TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
        self.version = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

    def close(self):
        self.db.close()

    def get(self,instance):
        row = self.db.execute("SELECT state FROM runs WHERE id=?",(instance,)).fetchone()
        if not row:
            raise KeyError(instance)
        return json.loads(row[0])

    def audit(self,instance):
        return [dict(json.loads(data),seq=i,utc=t) for i,data,t in self.db.execute(
            "SELECT seq,data,utc FROM events WHERE instance=? ORDER BY seq",(instance,))]

    def _event(self,s,event,node,actor="engine",**details):
        entry = dict(event=event,node=node,actor=actor,key=s["id"]+"/"+node,
                     attempt=s["attempts"].get(node,0),revision=s["revision"],**details)
        self.db.execute("INSERT INTO events(instance,data) VALUES(?,?)",(s["id"],json.dumps(entry)))

    def start(self,value,failures=0):
        if type(value)!=int or type(failures)!=int or failures<0:
            raise ValueError
        flow = json.loads(Path(__file__).with_name("flow.json").read_text(encoding="utf8"))
        route = [flow["entry"]]
        for a,b in flow["edges"]:
            if route[-1]!=a:
                raise ValueError("Expected serial edges")
            route.append(b)
        validate(route,flow["nodes"])
        key = uuid.uuid4().hex
        s = dict(id=key,flow=flow,version=self.version,revision=1,route=route,cursor=0,value=value,
                 status="ready",failures=failures,attempts={})
        with self.db:
            self.db.execute("INSERT INTO runs VALUES(?,?)",(key,json.dumps(s)))
            self._event(s,"started",route[0],value=value)
        return key

    def _change(self,instance,operation,actor,**args):
        if operation!="step" and operation not in RIGHTS.get(actor,set()):
            raise PermissionError
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            s = self.get(instance)
            if s["version"]!=self.version:
                raise ValueError("Resume with the pinned engine")
            self._transition(s,operation,actor,**args)
            self.db.execute("UPDATE runs SET state=? WHERE id=?",(json.dumps(s),instance))
            return s

    def _transition(self,s,op,actor,node="",after="",allow=None):
        status,i,route = s["status"],s["cursor"],s["route"]
        nodes = s["flow"]["nodes"]
        if op=="step" and status!="ready":
            return
        if status not in ("ready","waiting","failed"):
            raise ValueError("Closed")
        active = route[i]
        if op in ("insert","remove"):
            if not nodes.get(node,{}).get("temporary") or status!="ready":
                raise ValueError("Cannot edit this step")
            if op=="insert":
                pos = route.index(after)+1
                if not i<=pos<len(route) or s["attempts"].get(route[pos]):
                    raise ValueError("Edge already entered")
                route.insert(pos,node)
            else:
                pos = route.index(node)
                if pos<i or s["attempts"].get(node):
                    raise ValueError("Step already entered")
                after = route[pos-1]
                route.pop(pos)
            validate(route,nodes)
            s["revision"]+=1
            self._event(s,"inserted" if op=="insert" else "removed",node,actor,after=after,route=route)
            return
        if op=="decide":
            if status!="waiting" or type(allow)!=bool or nodes[active]["kind"]!="approval":
                raise ValueError
            self._event(s,"approved" if allow else "rejected",active,actor)
            if not allow:
                s["status"]="rejected"
                return
        elif op=="retry":
            if status!="failed" or not nodes[active].get("safe_retry"):
                raise ValueError
            s["status"]="ready"
            self._event(s,"retried",active,actor)
            return
        elif op=="step":
            spec = nodes[active]
            attempt = s["attempts"][active] = s["attempts"].get(active,0)+1
            self._event(s,"attempt",active)
            if spec["kind"]=="approval":
                s["status"]="waiting"
                self._event(s,"waiting",active)
                return
            try:
                if active=="finish" and s["failures"]:
                    s["failures"]-=1
                    raise TimeoutError("Injected failure")
                result = HANDLERS[active](s["value"])
                if type(result)!=int:
                    raise TypeError
            except Exception as err:
                retry = isinstance(err,TimeoutError) and spec.get("safe_retry") and attempt<=spec.get("retries",0)
                s["status"]="ready" if retry else "failed"
                self._event(s,"retry_scheduled" if retry else "failed",active,error=type(err).__name__)
                return
            if spec["kind"]=="observer":
                self._event(s,"logged",active,value=result)
            s["value"]=result
            self._event(s,"completed",active,value=result)
        else:
            raise ValueError
        s["cursor"]+=1
        s["status"]="completed" if s["cursor"]==len(route) else "ready"

    def step(self,key):
        return self._change(key,"step","engine")

    def run(self,key):
        while True:
            state = self.step(key)
            if state["status"]!="ready":
                return state

    def insert(self,key,after,node,actor):
        return self._change(key,"insert",actor,node=node,after=after)

    def remove(self,key,node,actor):
        return self._change(key,"remove",actor,node=node)

    def decide(self,key,allow,actor):
        return self._change(key,"decide",actor,allow=allow)

    def retry(self,key,actor):
        return self._change(key,"retry",actor)
