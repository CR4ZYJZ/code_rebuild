"""Cross-file features grounded in calls, contract writes and shared indexed vocabulary."""
from collections import defaultdict
import json

from .snapshot import consistent
from .search import GROUPS

STOP = set("self cls true false none get set str dict list value args kwargs return init test int len".split())


@consistent
def aggregate(index,key,limit=40):
    if not 1<=limit<=75:
        raise ValueError
    graph = index.graph(key,"both",3,limit)
    ids = {n["id"] for n in graph["nodes"]}
    modules = defaultdict(list)
    direct = defaultdict(list)
    links = []
    for edge in graph["edges"]:
        a,b = edge["source"],edge["target"]
        direct[a].append(f'调用 {b.split("::")[1]} L{edge["line"]}')
        direct[b].append(f'来自 {a.split("::")[1]} L{edge["line"]}')
        links.append({k:edge[k] for k in ("source","target","line","order","condition")})

    def signals(node):
        raw = index.db.execute("SELECT data FROM units WHERE id=?",(node["id"],)).fetchone()[0]
        _,_,_,words,topics,_,codes,concepts = json.loads(raw)
        terms = {"w"+w for w in set(words)|set(codes) if len(w)>2 and w not in STOP}
        terms.update("c"+str(k) for k in set(topics)|set(map(int,concepts)))
        return terms

    def label(term):
        return GROUPS[int(term[1:])][0] if term[0]=="c" else term[1:]

    anchor = index.node(key)
    base = signals(anchor)
    related = defaultdict(set)
    # Avoid collecting entire high-frequency postings. Co-occurrence never creates a call.
    for term in sorted(base)[:48]:
        rows = index.db.execute("SELECT node FROM postings WHERE term=? ORDER BY node LIMIT 65",(term,)).fetchall()
        if len(rows)>64:
            continue
        for row in rows:
            if row[0] not in ids and row[0].split("::")[0]!=anchor["path"]:
                related[row[0]].add(term)
    effects = set(anchor["contract"].get("writes") or [])
    candidates = defaultdict(set)
    for node in graph["nodes"]:
        n = index.node(node["id"])
        match = base & signals(n)
        shared = sorted({label(t) for t in match})[:5]
        for term in match:
            topic = label(term)
            if term[0]=="c" or len(topic)>=4:
                candidates[("concept" if term[0]=="c" else "token",topic)].add(n["id"])
        for effect in n["contract"].get("writes") or []:
            candidates[("write",effect)].add(n["id"])
        writes = sorted(effects & set(n["contract"].get("writes") or []))
        reasons = ["入口"] if n["id"]==key else direct[n["id"]][:3]
        if shared:
            reasons.append("共享概念或词项 "+", ".join(shared))
        if writes:
            reasons.append("共同写入 "+", ".join(writes))
        modules[n["path"]].append(dict(id=n["id"],line=n["line"],level=node["level"],reasons=reasons,
                                      title=(n["contract"].get("meaning") or n["doc"] or n["qual"]).split("\n")[0][:90]))
    suggestions = []
    for item,terms in sorted(related.items(),key=lambda p:(-len(p[1]),p[0])):
        if len(terms)<2:
            continue
        suggestions.append(dict(id=item,shared=sorted(label(t) for t in terms)[:6]))
        if len(suggestions)==10:
            break
    bundles, seen = [],set()
    for (kind,topic),members in sorted(candidates.items(),
            key=lambda p:(["write","concept","token"].index(p[0][0]),-len(p[1]),p[0][1])):
        files = {k.split("::")[0] for k in members}
        if len(files)<2 or frozenset(members) in seen:
            continue
        seen.add(frozenset(members))
        prefix = dict(write="写入",concept="概念",token="词项")[kind]
        bundles.append(dict(label=prefix+" "+topic,kind=kind,members=sorted(members),files=sorted(files)))
    return dict(entry=key,modules=[dict(path=path,members=items) for path,items in modules.items()],bundles=bundles[:20],
                links=links,suggestions=suggestions,snapshot=graph["snapshot"],truncated=graph["truncated"])
