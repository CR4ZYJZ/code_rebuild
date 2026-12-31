"""Directed views of the indexed call graph. Collapse cycles for layout only."""
from collections import defaultdict
from . import architecture,context,insight
from .snapshot import consistent


def layers(keys,links):
    keys=list(keys)
    order={k:i for i,k in enumerate(keys)}
    cycles,_=architecture.components(keys,links)
    rep={k:part[0] for part in cycles for k in part}
    members=defaultdict(list)
    sources=defaultdict(set)
    for key in keys:
        members[rep.get(key,key)].append(key)
    for a,b in links:
        a,b=rep.get(a,a),rep.get(b,b)
        if a!=b:
            sources[b].add(a)
    pending=list(members)
    cols=[]
    positions={}
    while pending:
        ready=[v for v in pending if sources[v]<=positions.keys()]
        def center(v):
            parents=sources[v]
            return (sum(positions[p] for p in parents)/max(1,len(parents)),order[members[v][0]])
        ready.sort(key=center)
        cols.append([k for v in ready for k in members[v]])
        positions.update({k:i for i,k in enumerate(ready)})
        pending=[k for k in pending if k not in positions]
    return cols,cycles


def overview(modules,hidden,links):
    ids=[m["id"] for m in modules]+(["other"] if hidden else [])
    cols,_=layers(ids,links)
    # Bound tall independent layers in the overview, preserving their relative order.
    width=max(4,round(len(ids)**.5))
    return [col[i:i+width] for col in cols for i in range(0,len(col),width)]


@consistent
def around(index,focus,stamp="",target="",direction="both",depth=2,limit=24,only=False):
    graph,overlay=insight.partition(index,stamp)
    if (focus not in graph.adj or (target and target not in graph.adj) or
            direction not in ("in","out","both") or not 1<=depth<=3 or not 3<=limit<=48):
        raise ValueError("Invalid focus")
    trace=context.route(index,focus,target) if target else dict(found=False,edges=[],truncated=False)
    path=trace["edges"]
    if only and not path:
        raise ValueError("Choose a valid path")
    nodes=dict.fromkeys([focus,*(e["target"] for e in path)])
    if target:
        nodes[target]=None
    if len(nodes)>limit:
        raise ValueError("Path exceeds node budget")
    if not hasattr(graph,"focus_calls"):
        incoming,outgoing=defaultdict(dict),defaultdict(dict)
        for e in graph.calls:
            if (e["source"],e["order"]) not in graph.inactive:
                outgoing[e["source"]][e["target"]]=None
                incoming[e["target"]][e["source"]]=None
        graph.focus_calls={"in":incoming,"out":outgoing}
    sides=["out","in"] if direction=="both" else [direction]
    level=[(focus,side) for side in sides]
    seen=set(level)
    bounded=False
    for _ in range(0 if only else depth):
        new=[]
        for key,side in level:
            for nxt in graph.focus_calls[side][key]:
                if (nxt,side) in seen:
                    continue
                if nxt not in nodes and len(nodes)>=limit:
                    bounded=True
                    break
                nodes[nxt]=None
                seen.add((nxt,side))
                new.append((nxt,side))
        level=new
    hot={(e["source"],e["target"]):e for e in path}
    edges={}
    boundary=0
    for site in graph.calls:
        a,b=site["source"],site["target"]
        if (a,site["order"]) in graph.inactive:
            continue
        if (a in nodes)!=(b in nodes):
            boundary+=1
        if a in nodes and b in nodes:
            if only and (a,b) not in hot:
                continue
            pair=a,b
            row=edges.setdefault(pair,dict(source=a,target=b,count=0,highlight=pair in hot,
                                            sample=hot.get(pair,site)))
            row["count"]+=1
    layout,cycles=layers(nodes,edges)
    rows=[dict(id=k,name=graph.nodes[k]["name"],line=graph.nodes[k]["line"],path=graph.nodes[k]["path"],
               label=overlay["groups"][overlay["owner"][k]]["label"]) for k in nodes]
    return dict(stamp=overlay["stamp"],focus=focus,target=target,path=path,found=trace["found"],
                bounded=bounded,route_limit=trace["truncated"],nodes=rows,layout=layout,cycles=cycles,
                edges=list(edges.values()),boundary=boundary,functions=len(graph.adj))
