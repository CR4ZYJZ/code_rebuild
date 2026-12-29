"""Replay small, typed edit journals instead of trusting graphs sent by a browser."""
import json
from collections import Counter

from .compatibility import assess, call_site, require_snapshot
from .operations import plan
from .registry import fingerprint


def validate(index, snapshot, epoch):
    require_snapshot(index, snapshot)
    if type(epoch) is not int or epoch != index.stats["epoch"]:
        raise ValueError("Stale registry")


def identity(edge):
    return edge["source"], edge["target"], edge.get("order", 0)


def replay(index, snapshot, epoch, state):
    validate(index, snapshot, epoch)
    if set(state) != {"key", "direction", "depth", "events"} or type(state["depth"]) is not int:
        raise ValueError("Invalid view")
    events = state["events"]
    if not isinstance(events, list) or len(events) > 100:
        raise ValueError("Invalid journal")
    view = index.graph(state["key"], state["direction"], state["depth"])
    ids = {n["id"] for n in view["nodes"]}
    extra, baseline, moves, edits = [], [], {}, []
    edges = list(view["edges"])
    original = {identity(e) for e in edges}

    def include(key):
        if key not in ids:
            n = index.node(key)
            ids.add(key)
            pending = index.unresolved(n)
            extra.append(dict(id=key, level=1, unresolved=pending[:30], omitted=max(0,len(pending)-30),
                              **{k:n[k] for k in ("path","qual","line","doc","revision","contract","signature")}))

    def added(a, b, check, **fields):
        if check and check["status"] == "blocked":
            raise ValueError("Blocked binding")
        return dict(source=a, target=b, added=True, check=check, **fields)

    for event in events:
        if not isinstance(event, dict):
            raise ValueError("Invalid event")
        params = dict(event)
        kind = params.pop("kind")
        if kind == "move":
            key, module = params["key"], params["module"]
            if key not in ids or not isinstance(module,str) or not 0 < len(module.strip()) <= 80:
                raise ValueError("Invalid move")
            moves[key] = module.strip()
        elif kind == "plan":
            if not isinstance(params.get("source"), str) or not isinstance(params.get("target"), str):
                raise ValueError("Invalid site")
            decision = plan(index,snapshot,epoch,**params)
            if decision["status"] == "blocked" or (params["source"],params["target"],params["order"]) not in original:
                raise ValueError("Blocked operation")
            for site in decision["sites"]:
                a,b,order = identity(site)
                include(a)
                include(b)
                ref = (a,b,order)
                if ref not in original:
                    base = dict(source=a,target=b,**call_site(index,a,b,order))
                    edges.append(base)
                    baseline.append(base)
                    original.add(ref)
                pos = next((i for i,e in enumerate(edges) if identity(e)==ref),None)
                if pos is None:
                    raise ValueError("Already edited")
                origin = edges.pop(pos)
                edits.append(dict(action=decision["action"], scope=decision["scope"], **site))
                if site["next"]:
                    include(site["next"])
                    edges.insert(pos, added(a,site["next"],site["check"], origin=origin,
                                            condition=site["condition"], adapter=site["adapter"]))
        elif kind in {"drop","insert"}:
            pos = params["index"]
            if type(pos) is not int or not 0 <= pos < len(edges):
                raise ValueError("Invalid edge index")
            edge = edges[pos]
            if edge.get("origin"):
                raise ValueError("Undo the entire edit instead of breaking a derived link")
            if kind == "drop":
                if not edge.get("added"):
                    raise ValueError("Removal requires a plan")
                edges.pop(pos)
            else:
                via = params["via"]
                if via not in ids:
                    raise ValueError("Not in view")
                a,b,order = identity(edge)
                check = assess(index,snapshot,a,b,order,via,params["bindings"])
                origin = edge.get("origin",edge)
                edges[pos:pos+1] = [
                    added(a,via,check,via=via,origin=origin,condition=edge.get("condition","")),
                    added(via,b,check,via=via,origin=origin,condition="")]
        elif kind == "add":
            a,b = params["source"],params["target"]
            if a not in ids or b not in ids or any((e["source"],e["target"])==(a,b) for e in edges):
                raise ValueError("Invalid endpoints")
            check = assess(index,snapshot,a,b,bindings=params["bindings"])
            edges.append(added(a,b,check))
        else:
            raise ValueError("Unsupported operation")
        if len(ids)>100 or len(edges)>300 or len(original)>300:
            raise ValueError("Operation exceeds draft limits")
    return dict(**state, extra=extra, baseline=baseline, edges=edges, moves=moves, edits=edits)


def describe(view):
    lines = [f"{key} → {mod}" for key,mod in sorted(view["moves"].items())]
    for e in view["edges"]:
        if not e.get("added"):
            continue
        assignments = [b["port"]+"="+b["selected"] for b in e["check"]["bindings"]]
        if e.get("adapter"):
            assignments.append(e["adapter"]["label"]+"="+e["adapter"]["source"])
        origin = e.get("origin", {})
        tag = ""
        if origin:
            tag = (origin["source"]+" L"+str(origin.get("line","?"))+" #"+str(origin.get("order",0))+
                   " → "+origin["target"]+" · ")
        lines.append(tag+e["source"]+" → "+e["target"]+" · "+", ".join(assignments))
    for s in view["edits"]:
        lines.append(("替换" if s["action"]=="replace" else "拔除")+" "+s["source"]+
                     " L"+str(s["line"])+" #"+str(s["order"])+" → "+s["target"])
    return lines


def get(index, version):
    row = index.db.execute("SELECT * FROM draft_versions WHERE id=?", (version,)).fetchone()
    if not row:
        raise KeyError(version)
    data = dict(row)
    payload = json.loads(data.pop("state"))
    if data["digest"] != fingerprint(payload) or payload["schema"] != 1:
        raise ValueError("Unsupported or damaged version")
    return data,payload


def save(index, snapshot, epoch, state, title, parent=0):
    if not 0 < len(title.strip()) <= 96:
        raise ValueError("A short title is required")
    if parent:
        meta, previous = get(index,parent)
        if (meta["snapshot"], meta["epoch"], previous["state"]["key"]) != (snapshot,epoch,state["key"]):
            raise ValueError("Incompatible base")
    view = replay(index,snapshot,epoch,state)
    payload = dict(schema=1,state=state,summary=describe(view))
    with index.db:
        row = index.db.execute("""INSERT INTO draft_versions(parent,title,snapshot,epoch,digest,state)
                            VALUES(?,?,?,?,?,?)""", (parent,title.strip(),snapshot,epoch,
                            fingerprint(payload), json.dumps(payload)))
    return get(index,row.lastrowid)[0]


def history(index):
    rows = index.db.execute("SELECT id,title,parent,utc,snapshot,epoch FROM draft_versions ORDER BY id DESC")
    return [dict(r,stale=r["snapshot"]!=index.stats["snapshot"] or r["epoch"]!=index.stats["epoch"])
            for r in rows]


def open_version(index, version):
    meta, payload = get(index,version)
    return replay(index,meta["snapshot"],meta["epoch"],payload["state"])


def compare_versions(index, first, second):
    def lines(key):
        return Counter(get(index,key)[1]["summary"]) if key else Counter()
    a,b = lines(first),lines(second)
    return dict(added=list((b-a).elements()), removed=list((a-b).elements()))
