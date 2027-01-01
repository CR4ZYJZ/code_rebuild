"""Project-local view drafts with optimistic versions, separate from business approvals."""
import json
from . import curation,insight,focus
from .registry import fingerprint
from .snapshot import consistent

TABLES="""
CREATE TABLE IF NOT EXISTS engineering.sheets(
 scope TEXT, revision INTEGER, evidence TEXT, snapshot TEXT, drawing TEXT,
 created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(scope,revision));
"""


def _scope(index,keys,stamp):
    graph,view=insight.partition(index,stamp)
    if (not stamp or not 1<=len(keys)<=48 or not all(type(k)==str and k in graph.nodes for k in keys)
            or len(set(keys))!=len(keys)):
        raise ValueError("Bad selection")
    level=graph.nodes[keys[0]]["level"]
    if level not in ("module","function") or any(graph.nodes[k]["level"]!=level for k in keys):
        raise ValueError("Mixed granularity")
    keys=sorted(keys)
    members={k:graph.members[k] if level=="module" else [k] for k in keys}
    owner={f:k for k in keys for f in members[k]}
    rows=[dict(id=k,name=graph.nodes[k]["name"],size=len(members[k]),line=graph.nodes[k].get("line",0),
               path=graph.nodes[k].get("path",""),internal=0) for k in keys]
    by_id={n["id"]:n for n in rows}
    edges={}
    outside=0
    for e in graph.calls:
        if (e["source"],e["order"]) in graph.inactive:
            continue
        a,b=owner.get(e["source"]),owner.get(e["target"])
        if not a or not b:
            outside+=bool(a or b)
        elif a==b:
            by_id[a]["internal"]+=1
        else:
            edge=edges.setdefault((a,b),dict(source=a,target=b,count=0,sample=e))
            edge["count"]+=1
    layout,_=focus.layers(keys,edges)
    scope=fingerprint([level,keys])
    evidence=fingerprint([rows,list(edges.values()),outside,
                          curation.evidence(index,graph,owner),graph.warnings])
    row=index.db.execute("SELECT * FROM engineering.sheets WHERE scope=? ORDER BY revision DESC LIMIT 1",
                         (scope,)).fetchone()
    stale=bool(row and row["evidence"]!=evidence)
    return dict(scope=scope,stamp=view["stamp"],evidence=evidence,level=level,layout=layout,nodes=rows,
                edges=list(edges.values()),outside=outside,revision=row["revision"] if row else 0,stale=stale,
                drawing=json.loads(row["drawing"]) if row and not stale else None)


@consistent
def load(index,keys,stamp):
    return _scope(index,keys,stamp)


def _validate(drawing,keys):
    if set(drawing)!={"positions","groups"} or not isinstance(drawing["positions"],dict):
        raise ValueError
    coords,groups=drawing["positions"],drawing["groups"]
    if not isinstance(groups,list) or set(coords)!=set(keys):
        raise ValueError
    for xy in coords.values():
        if type(xy)!=list or len(xy)!=2 or any(type(v)!=int or not 0<=v<=20000 for v in xy):
            raise ValueError("Invalid coordinates")
    used=set()
    for g in groups:
        if (not isinstance(g,dict) or set(g)!={"name","keys"} or not curation.valid(g["name"],60)
                or type(g["keys"])!=list or len(g["keys"])<2):
            raise ValueError("Invalid group")
        for k in g["keys"]:
            if type(k)!=str or k not in coords or k in used:
                raise ValueError("Overlapping group")
            used.add(k)


def save(index,keys,stamp,revision,drawing):
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        scope=_scope(index,keys,stamp)
        _validate(drawing,keys)
        if scope["revision"]!=revision or not index.matches_disk():
            raise ValueError("Stale draft")
        index.db.execute("""INSERT INTO engineering.sheets(scope,revision,evidence,snapshot,drawing)
                            VALUES(?,?,?,?,?)""",(scope["scope"],revision+1,scope["evidence"],
                            index.stats["snapshot"],json.dumps(drawing,ensure_ascii=False)))
        return dict(revision=revision+1,stamp=stamp)
