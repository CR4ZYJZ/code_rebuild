"""Compare explicit project snapshots and correlate imported baseline probes without execution."""
import ast
import json
from . import architecture,branches
from .registry import fingerprint
from .snapshot import consistent

TABLES="""
CREATE TABLE IF NOT EXISTS engineering.observed_graph(
    id INTEGER PRIMARY KEY, snapshot TEXT, stamp TEXT, data TEXT);
"""


def _slice(keys):
    return dict(total=len(keys),items=sorted(keys)[:40])


@consistent
def evolution(index,stamp=""):
    graph=architecture.projection(index)
    if stamp:
        from .insight import partition
        partition(index,stamp)
    if not index.matches_disk():
        raise ValueError("Reindex before comparison")
    db=index.db
    latest=db.execute("SELECT snapshot,stamp,data FROM engineering.observed_graph ORDER BY id DESC LIMIT 2").fetchall()
    live=dict(nodes=dict(db.execute("SELECT id,stamp FROM units")),
              edges=sorted([e["source"],e["target"],e["order"],e["line"]] for e in graph.calls
                           if (e["source"],e["order"]) not in graph.inactive))
    signature=fingerprint([graph.snapshot,live])
    if latest and latest[0][1]==signature:
        latest=latest[1:]
    else:
        db.execute("INSERT INTO engineering.observed_graph(snapshot,stamp,data) VALUES(?,?,?)",
                   (graph.snapshot,signature,json.dumps(live)))
        db.execute("DELETE FROM engineering.observed_graph WHERE id NOT IN "
                   "(SELECT id FROM engineering.observed_graph ORDER BY id DESC LIMIT 8)")
    prior=json.loads(latest[0][2]) if latest else live
    a,b=prior["nodes"],live["nodes"]
    before,after=set(map(tuple,prior["edges"])),set(map(tuple,live["edges"]))
    return dict(snapshot=graph.snapshot,previous=latest[0][0] if latest else "",count=len(b),
                added=_slice(b.keys()-a.keys()),removed=_slice(a.keys()-b.keys()),
                changed=_slice({k for k in a.keys()&b.keys() if a[k]!=b[k]}),
                edges_in=_slice(after-before),edges_out=_slice(before-after),warnings=bool(graph.warnings))


def addresses(node):
    """Same statement addresses as the baseline probe. Do not invent missing events."""
    src=node["source"]
    indent=int(src[:1].isspace())
    tree=ast.parse(("if True:\n" if indent else "")+src)
    fn=tree.body[0].body[0] if indent else tree.body[0]
    mapping={}
    def visit(stmt,path):
        if isinstance(stmt,(ast.stmt,ast.ExceptHandler)):
            line=stmt.lineno+node["start"]-1-indent
            value=node["id"]+"@"+path+"."+type(stmt).__name__
            mapping[line]=None if line in mapping else value
        for field in ("body","orelse","handlers","finalbody"):
            for i,child in enumerate(getattr(stmt,field,[])):
                visit(child,path+"."+field+str(i))
    for i,child in enumerate(fn.body):
        visit(child,str(i))
    return mapping


def agrees(row,key,path,lookup):
    chain=path["chain"]
    steps=path["steps"]
    if not steps or not row["trace"] or row["trace"][0]!=key:
        return False
    keys={s["key"] for s in steps}
    if any(row["trace"].count(k)!=1 for k in keys):
        return False
    expected=[lookup[s["key"]].get(s["line"]) for s in steps]
    if None in expected:
        return False
    observed=[t for t in row["branches"] if t.rpartition("@")[0] in keys]
    if not chain:
        if path["outcome"] not in ("return","raise","end"):
            return False
        return expected==observed and (path["outcome"]=="raise")==row["raised"]
    if observed[:len(expected)]!=expected:
        return False
    seq=iter(row["direct"])
    return all([e["source"],e["target"]] in seq for e in chain)


@consistent
def correlate(index,key,snapshot,rows,target="",stamp=""):
    if snapshot!=index.stats["snapshot"] or not 1<=len(rows)<=500:
        raise ValueError("Wrong snapshot or row count")
    result=branches.analyze(index,key,target,stamp)
    paths=result["paths"]
    keys={s["key"] for p in paths for s in p["steps"]}
    lookup={k:addresses(index.node(k)) for k in keys}
    counts={p["id"]:[] for p in paths}
    unmatched=[]
    ambiguous=[]
    for i,row in enumerate(rows,1):
        if (not isinstance(row,dict) or not all(type(row.get(k))==list for k in ("trace","branches","direct"))
            or not all(isinstance(t,str) for t in row["trace"]+row["branches"])
            or not all(type(e)==list and len(e)==2 and all(isinstance(t,str) for t in e) for e in row["direct"])
            or (not target and type(row.get("raised"))!=bool)):
            raise ValueError("Malformed observation")
        hits=[p for p in paths if agrees(row,key,p,lookup)]
        if not hits:
            unmatched.append(i)
        elif len(hits)>1 or result["bounded"]:
            ambiguous.append(i)
        else:
            counts[hits[0]["id"]].append(i)
    return dict(snapshot=snapshot,paths=[dict(id=k,cases=v) for k,v in counts.items()],
                total=len(rows),ambiguous=ambiguous,unmatched=unmatched)
