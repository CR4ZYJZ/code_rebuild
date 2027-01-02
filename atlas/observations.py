"""Compare explicit project snapshots and correlate imported baseline probes without execution."""
import ast
from collections import defaultdict,deque
from datetime import datetime,timezone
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


def upstream(previous,live,seeds):
    """Shortest caller witness per candidate. Never join edges across generations."""
    paths={}
    for graph,label in ((live,"current"),(previous,"previous")):
        reverse=defaultdict(list)
        for src,dst,_,_ in graph["edges"]:
            reverse[dst].append(src)
        seen=set(seeds)
        queue=deque([[k] for k in sorted(seeds & graph["nodes"].keys())])
        while queue:
            path=queue.popleft()
            if len(path)>3:
                continue
            for src in reverse.get(path[0],[]):
                if src in seen:
                    continue
                seen.add(src)
                new=[src]+path
                queue.append(new)
                if src not in paths or len(new)<len(paths[src]["path"]):
                    paths[src]=dict(path=new,graph=label)
    ordered=sorted(paths.values(),key=lambda row:(len(row["path"]),row["path"]))
    return dict(total=len(paths),items=ordered[:40],depth=3)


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
    # Absolute line shifts belong to navigation, not to the identity of a call.
    nodes={key:fingerprint([source,contract]) for key,source,contract in db.execute("""
        SELECT n.id,json_extract(n.data,'$.source'),c.data FROM nodes n
        JOIN registered r ON r.node=n.id JOIN contracts c ON c.serial=r.serial""")}
    live=dict(nodes=nodes,
              edges=sorted([e["source"],e["target"],e["order"],e["line"]] for e in graph.calls
                           if (e["source"],e["order"]) not in graph.inactive))
    signature=fingerprint([graph.snapshot,live])
    if latest and latest[0][1]==signature:
        latest=latest[1:]
    else:
        live["created"]=datetime.now(timezone.utc).isoformat(timespec="seconds")
        db.execute("INSERT INTO engineering.observed_graph(snapshot,stamp,data) VALUES(?,?,?)",
                   (graph.snapshot,signature,json.dumps(live)))
        db.execute("DELETE FROM engineering.observed_graph WHERE id NOT IN "
                   "(SELECT id FROM engineering.observed_graph ORDER BY id DESC LIMIT 8)")
    prior=json.loads(latest[0][2]) if latest else live
    a,b=prior["nodes"],live["nodes"]
    before,after=({tuple(e[:3]):e for e in item["edges"]} for item in (prior,live))
    introduced=[after[k] for k in after.keys()-before.keys()]
    dropped=[before[k] for k in before.keys()-after.keys()]
    timeline=[dict(id=seq,snapshot=snap,created=created,count=count)
              for seq,snap,created,count in db.execute("""
              SELECT id,snapshot,json_extract(data,'$.created'),
              (SELECT count(*) FROM json_each(data,'$.nodes'))
              FROM engineering.observed_graph ORDER BY id DESC LIMIT 8""")]
    changed={k for k in a.keys()&b.keys() if a[k]!=b[k]}
    # Rebinding an import may change a resolved call without affecting its source.
    redirected={e[0] for e in introduced+dropped if e[0] in a and e[0] in b}-changed
    return dict(snapshot=graph.snapshot,previous=latest[0][0] if latest else "",count=len(b),
                timeline=timeline,redirected=_slice(redirected),
                impact=upstream(prior,live,changed|redirected|(a.keys()^b.keys())),
                added=_slice(b.keys()-a.keys()),removed=_slice(a.keys()-b.keys()),
                changed=_slice(changed),
                edges_in=_slice(introduced),edges_out=_slice(dropped),warnings=bool(graph.warnings))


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
    trace=row["trace"]
    expected_calls=[key]+[e["target"] for e in chain]
    selected=set(expected_calls)
    if [k for k in trace if k in selected]!=expected_calls:
        return False
    if "sites" in row:
        pairs=iter(zip(row["direct"],row["sites"]))
        return all(([e["source"],e["target"]],e["line"]) in pairs for e in chain)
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
            or ("sites" in row and (type(row["sites"])!=list or len(row["sites"])!=len(row["direct"])
                or any(type(n)!=int or n<1 for n in row["sites"])))
            or (not target and type(row.get("raised"))!=bool)):
            raise ValueError("Malformed observation")
        hits=[p for p in paths if agrees(row,key,p,lookup)]
        if not hits:
            unmatched.append(i)
        elif len(hits)>1 or result["bounded"] or (target and "sites" not in row):
            ambiguous.append(i)
        else:
            counts[hits[0]["id"]].append(i)
    return dict(snapshot=snapshot,paths=[dict(id=k,cases=v) for k,v in counts.items()],
                total=len(rows),ambiguous=ambiguous,unmatched=unmatched,
                coverage=dict(hit=sum(bool(c) for c in counts.values()),enumerated=len(paths),
                              bounded=bool(result["bounded"])))
