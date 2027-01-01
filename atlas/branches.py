"""Bounded static alternatives. Keep call-site identity, guards and exceptional exits."""
from collections import deque
import json
from . import insight,regions
from .snapshot import consistent
from .registry import fingerprint

TABLES="""
CREATE TABLE IF NOT EXISTS branch_segments(
 key TEXT PRIMARY KEY, digest TEXT NOT NULL, data TEXT NOT NULL);
"""
VERSION="branch-segments/1"
CHOICES={"成立","不成立","循环体","正常结束","捕获","其他异常","可能异常","可能抑制异常","匹配","不匹配"}


def _segment(index,graph,key,cache):
    fn=index.node(key)
    outgoing={e["order"]:e for e in graph.sites[key] if e["source"]==key
              and (key,e["order"]) not in graph.inactive}
    digest=fingerprint([VERSION,key,fn["source"],fn["start"],fn["calls"],list(outgoing.values())])
    hit=index.db.execute("SELECT data FROM branch_segments WHERE key=? AND digest=?",(key,digest)).fetchone()
    if hit:
        cache["reused"]+=1
        return json.loads(hit[0])
    cache["built"]+=1
    flow=regions.inspect_flow(index,key,32)
    nodes=[]
    for step in flow["nodes"]:
        edges=[outgoing[c["order"]] for c in step["calls"] if c["order"] in outgoing]
        unknown=[c["expression"] for c in step["calls"] if not c["target"]]
        nodes.append(dict(key=key,line=step["line"],text=step["text"],kind=step["kind"],
            calls=edges,unresolved=unknown,omitted=step["omitted"]))
    record=dict(nodes=nodes,paths=flow["paths"],bounded=flow["bounded"])
    index.db.execute("INSERT OR REPLACE INTO branch_segments VALUES(?,?,?)",
                     (key,digest,json.dumps(record,ensure_ascii=False)))
    return record


def _describe(steps,chain,outcome):
    conditions=[{k:s[k] for k in ("key","line","text","label")} for s in steps if s["label"] in CHOICES]
    calls=[c for s in steps for c in s["calls"]]
    uncertain=(outcome in ("limit","unknown") or any(
        s["label"] in ("可能异常","可能抑制异常") or s["omitted"] or s["kind"]=="unknown" for s in steps))
    if any(s["label"]=="捕获" for s in steps):
        category="异常捕获" if outcome!="raise" else "捕获后抛出"
    else:
        category={"raise":"异常抛出","return":"返回","target":"到达目标","end":"正常结束"}.get(outcome,"待核实")
    return dict(id=fingerprint([chain,steps,outcome])[:24],steps=steps,chain=chain,outcome=outcome,
                category=category,calls=calls,conditions=conditions,uncertain=bool(uncertain),
                unresolved=sum(len(s["unresolved"]) for s in steps))


def _ancestors(graph,target,depth):
    reachable={target}
    frontier={target}
    for _ in range(depth):
        frontier={e["source"] for k in frontier for e in graph.sites[k]
                  if e["target"]==k and (e["source"],e["order"]) not in graph.inactive}-reachable
        reachable.update(frontier)
    further=any(e["target"]==k and e["source"] not in reachable
                and (e["source"],e["order"]) not in graph.inactive
                for k in frontier for e in graph.sites[k])
    return reachable,further


@consistent
def analyze(index,key,target="",stamp="",depth=5,limit=12):
    graph,overlay=insight.partition(index,stamp)
    if key not in graph.adj or (target and target not in graph.adj) or not 1<=depth<=8 or not 1<=limit<=24:
        raise ValueError("Invalid branch scope")
    cache=dict(built=0,reused=0)
    segments={}
    results={}
    queued=set()
    bounded=False
    reachable,further=_ancestors(graph,target,depth) if target else (set(),False)
    todo=deque([(key,[],[],{key})])
    if key==target:
        one=_describe([],[],"target")
        results[one["id"]]=one
        todo.clear()
    while todo and len(results)<limit:
        here,prior,chain,seen=todo.popleft()
        if here not in segments:
            if len(segments)>=48:
                bounded=True
                break
            segments[here]=_segment(index,graph,here,cache)
        block=segments[here]
        bounded|=block["bounded"]
        for path in block["paths"]:
            steps=list(prior)
            for i,label in zip(path["nodes"],path["labels"]):
                step=block["nodes"][i]
                if target:
                    for edge in step["calls"]:
                        child=edge["target"]
                        if child in seen:
                            bounded=True
                            continue
                        if child not in reachable:
                            bounded|=further
                            continue
                        # Entering a call precedes the result of its containing statement.
                        prefix=steps+[dict(step,label="调用",calls=[edge])]
                        route=chain+[edge]
                        sig=fingerprint([prefix,route])
                        if sig in queued:
                            continue
                        if len(queued)>=512 or len(route)>depth:
                            bounded=True
                            continue
                        queued.add(sig)
                        if child==target:
                            match=_describe(prefix,route,"target")
                            results[match["id"]]=match
                        else:
                            todo.append((child,prefix,route,seen|{child}))
                steps.append(dict(step,label=label))
            if not target:
                match=_describe(steps,[],path["outcome"])
                results[match["id"]]=match
            if len(results)>limit:
                bounded=True
                break
    return dict(key=key,target=target,stamp=overlay["stamp"],paths=list(results.values())[:limit],
                bounded=bool(bounded or todo),cache=cache,depth=depth,limit=limit,
                label=overlay["groups"][overlay["owner"][key]]["label"])
