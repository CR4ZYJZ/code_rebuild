"""Discover a reviewable call boundary. Shared services remain external by default."""
from collections import defaultdict,deque
import json
from .search import search
from .snapshot import consistent
from .registry import fingerprint


def choose(index,query):
    ranked=search(index,query,"bilingual",12)
    for h in ranked:
        outgoing=index.db.execute("SELECT count(DISTINCT dst) FROM edges WHERE src=?",(h["id"],)).fetchone()[0]
        h["calls"]=outgoing
        h["priority"]=round(h["score"]+min(outgoing,5)*.36,5)
    return sorted(ranked,key=lambda r:(-r["priority"],r["id"]))


def owner(key):
    path,qual=key.split("::",1)
    return (path,qual.rsplit(".",1)[0]) if "." in qual else None


@consistent
def discover(index,query,limit=12):
    if not 1<=limit<=12 or not 1<=len(query.strip())<=300:
        raise ValueError("Invalid query or limit")
    ranked=choose(index,query)
    key=ranked[0]["id"] if ranked else None
    result=dict(query=query,key=key,members=[],edges=[],outside=[],unresolved=[],truncated=False,
                alternatives=ranked[:5],snapshot=index.stats["snapshot"],epoch=index.stats["epoch"])
    if not key:
        return result
    available={n["id"] for n in index.graph(key,"both",3,75)["nodes"]}
    # Grow by resolved calls only. Lexical co-occurrence never creates an edge.
    members={key:"入口 · "+" · ".join(ranked[0]["reasons"][:3])}
    depth={key:0}
    queue=deque([key])
    visited=defaultdict(list)
    external={}
    while queue:
        src=queue.popleft()
        node=index.node(src)
        result["members"].append(dict(id=src,line=node["line"],reason=members[src],depth=depth[src],
                                       writes=node["contract"].get("writes",[])))
        unresolved=index.unresolved(node)
        result["unresolved"].extend(dict(source=src,line=c["line"],symbol=c.get("symbol") or c["expression"])
                                    for c in unresolved[:20])
        if len(unresolved)>20:
            result["truncated"]=True
        rows=index.db.execute("SELECT dst,site FROM edges WHERE src=? ORDER BY rowid LIMIT 101",(src,)).fetchall()
        if len(rows)>100:
            result["truncated"]=True
        for target,site in rows[:100]:
            call=json.loads(site)
            visited[src].append(dict(source=src,target=target,line=call["line"],condition=call.get("condition","")))
            if target in members:
                continue
            incoming=[r[0] for r in index.db.execute(
                "SELECT DISTINCT src FROM edges WHERE dst=? LIMIT 32",(target,))]
            other=set(incoming)-set(members)
            same=owner(target) and owner(target)==owner(key)
            if depth[src]>=3 or target not in available or len(members)>=limit:
                result["truncated"]=True
                external[target]="超出深度或节点预算"
            elif target.rsplit(".",1)[-1].startswith("__"):
                external[target]="特殊方法"
            elif other and (not same or any(owner(k)!=owner(key) for k in other) or len(incoming)>=32):
                external[target]="另有调用方，保留为共享依赖"
            else:
                members[target]="同类方法" if same else "调用方均在边界内"
                depth[target]=depth[src]+1
                queue.append(target)
    for edges in visited.values():
        for edge in edges:
            if edge["target"] in members:
                result["edges"].append(edge)
            else:
                result["outside"].append(dict(edge,reason=external[edge["target"]]))
    result["stamp"]=fingerprint(result)
    return result
