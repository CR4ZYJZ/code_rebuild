"""Local investigation planner. Ranking proposes roots, indexed sites prove edges."""
from collections import defaultdict,deque
import json
from pathlib import Path
import re

from . import architecture,hybrid,strata
from .registry import fingerprint
from .snapshot import consistent

VERSION=fingerprint([strata.VERSION,Path(__file__).read_text(encoding="utf8")])
TABLES="""
CREATE TABLE IF NOT EXISTS investigations(
    token TEXT PRIMARY KEY, stamp TEXT, request TEXT, result TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
"""
UPSTREAM=re.compile(r"谁调用[了过]?|调用方|上游|被谁调用|影响范围|影响面|who calls|callers? of|upstream",re.I)
FLOW=re.compile(r"流程|链路|过程|如何|步骤|workflow|how does|downstream",re.I)
ROUTE=re.compile(r"^(.*?)\s*(?:->|→)\s*(.*)$|^从\s*(.+?)\s*到\s*(.+)$|^from (.+?) to (.+)$",re.I)


def _intent(query,key,direction,target):
    route=ROUTE.match(query)
    left,right=query,""
    if route:
        parts=[s.strip() for s in route.groups() if s is not None]
        if key or target or not all(parts):
            raise ValueError("Provide both route endpoints")
        left,right=parts
    if right or target:
        return "path","out",left,right
    if direction=="auto":
        direction="in" if UPSTREAM.search(query) else "out"
    if direction=="in":
        return "impact",direction,UPSTREAM.sub(" ",query).strip() or query,""
    return ("flow" if FLOW.search(query) or key else "locate"),direction,left,""


def _allowed(index,scope):
    if scope=="project":
        return None
    clause,args=strata.scoped(strata.card(index,scope))
    return {k for k, in index.db.execute("SELECT id FROM layers WHERE "+clause,args)}


def _evidence(packet,phrase):
    return next((q for q in packet["questions"] if q["query"]==phrase),None) if packet else None


def _candidates(index,graph,view,packet,phrase,explicit,scope):
    allowed=_allowed(index,scope)
    if not explicit and phrase in graph.adj:
        explicit=phrase
    if explicit:
        if explicit not in graph.adj or (allowed is not None and explicit not in allowed):
            raise KeyError(explicit)
        return [dict(id=explicit,score=10,why=["指定函数"],dense=None,exact=True)],1,""
    replay=_evidence(packet,phrase)
    rewrite=replay["rewrite"] if replay else ""
    variants=[(phrase,1)]
    if rewrite and rewrite.casefold()!=phrase.casefold():
        variants.append((rewrite,1.1))
    profiles={k:dict(label="",summary=s,entities=[],vector=[],line=graph.nodes[k]["line"])
              for k,s in (packet or {}).get("summaries",{}).items()}
    rows={}
    pool=0
    # Scope is applied before ranking the page, never after a global top-five cut.
    for text,weight in variants:
        pos=0
        batch=list(hybrid.ranked(index,graph,view,text,profiles,None,"hybrid",allowed))
        maximum=max((r[1] for r in batch),default=1) or 1
        for k,score,why,_,_,count,_ in sorted(batch,key=lambda row:(-row[1],row[0])):
            pool=max(pool,count)
            if not why or all(w.startswith("路径 · ") for w in why):
                continue
            item=rows.setdefault(k,dict(id=k,score=0,why=[],exact=False,dense=None))
            item["score"]+=weight*(.64*score/maximum+.36/(pos+1))
            item["why"].extend(why[:3])
            pos+=1
    q=phrase.casefold()
    for k in (allowed if allowed is not None else graph.adj):
        n=graph.nodes[k]
        g=view["groups"][view["owner"][k]]
        manual=g["kind"]=="manual" and g["entry"]==k and q==g["label"].casefold()
        exact=q in (n["name"].casefold(),n["name"].split(".")[-1].casefold(),n["title"].casefold())
        if manual or exact:
            row=rows.setdefault(k,dict(id=k,score=0,why=[],dense=None))
            row["score"]+=5 if manual else 3
            row["exact"]=True
            row["why"].insert(0,"人工确认的职责" if manual else "限定名、函数名或源码标题完全匹配")
    # Select lower-level evidence first. Aggregate topics can support, never create a result.
    words=sorted(hybrid.terms(phrase))[:128]
    support=defaultdict(set)
    if words:
        sql="SELECT term,id FROM layer_terms WHERE term IN ("+",".join("?"*len(words))+")"
        for word,uid in index.db.execute(sql,words):
            support[uid].add(word)
    for k,row in rows.items():
        n=graph.nodes[k]
        group=view["owner"][k]
        layers=(group,n["module"],"file/"+n["path"])
        overlap=[t for t in layers if support[t]]
        if overlap:
            row["score"]+=.025*len(overlap)
            row["why"].append("职责、模块与文件中有 "+str(len(overlap))+" 层词项佐证")
        if replay:
            sim=replay["scores"].get(k)
            if sim is not None:
                row["score"]+=.65*max(0,sim-.3)
                row["dense"]=sim
                row["why"].insert(0,"已存向量相似度 "+str(round(sim,3)))
            if rewrite.casefold()==n["name"].split(".")[-1].casefold():
                row["score"]+=.75
                row["why"].insert(0,"已存改写命中名称")
        row["score"]=round(row["score"],6)
        row["why"]=list(dict.fromkeys(row["why"]))[:7]
    return sorted(rows.values(),key=lambda r:(-r["score"],r["id"]))[:10],max(pool,len(rows)),rewrite


def _links(graph):
    if not hasattr(graph,"routes"):
        links={"in":defaultdict(list),"out":defaultdict(list)}
        for edge in graph.calls:
            if (edge["source"],edge["order"]) in graph.inactive:
                continue
            links["out"][edge["source"]].append(edge)
            links["in"][edge["target"]].append(edge)
        graph.routes=links
    return graph.routes


def _walk(graph,key,target,direction,depth,budget):
    links=_links(graph)
    chosen={key:0}
    sites={}
    limits=set()
    route={}
    seen=set()
    queue=deque((key,side,0) for side in (["out","in"] if direction=="both" else [direction]))
    while queue:
        here,side,d=queue.popleft()
        if (here,side) in seen:
            continue
        seen.add((here,side))
        if d>=depth:
            if links[side][here]:
                limits.add("depth")
            continue
        for pos,e in enumerate(links[side][here]):
            if len(sites)>=min(budget*5,240) or pos>=300:
                limits.add("edges")
                break
            other=e["target" if side=="out" else "source"]
            if other not in chosen:
                if len(chosen)>=budget:
                    limits.add("nodes")
                    continue
                chosen[other]=d+1
                route[other]=e
            sites[e["source"],e["order"]]=e
            queue.append((other,side,d+1))
    path=[]
    if target in chosen:
        here=target
        while here!=key:
            e=route[here]
            path.append(e)
            here=e["source"]
        path.reverse()
    return chosen,list(sites.values()),path,sorted(limits)


def _witness(index,graph,view,chosen,edges):
    """Recheck source call orders, bindings and lines independently of text matches."""
    nodes=[]
    calls={}
    raises=set()
    writes=set()
    for k,level in chosen.items():
        n=index.node(k)
        c=n["contract"]
        g=view["groups"][view["owner"][k]]
        for site in n["calls"]:
            calls[k,site["order"]]=site
        card=strata.card(index,k)
        nodes.append(dict(id=k,path=n["path"],name=n["qual"],title=card["title"],line=n["line"],
                          level=level,group=g["label"],business=g["id"],module=card["module"],
                          summary=card["summary"],model=card["model"],incoming=card["incoming"],
                          outgoing=card["outgoing"],unresolved=card["unresolved"],
                          decorated=c.get("decorated",False),writes=card["writes"],raises=c.get("raises",[])[:8]))
        raises.update(c.get("raises",[]))
        writes.update(c.get("writes",[]))
    bindings={(k,json.loads(site)["order"]):dst for k,dst,site in index.db.execute(
        "SELECT src,dst,site FROM edges WHERE src IN (SELECT value FROM json_each(?))",
        (json.dumps(list(chosen)),))}
    for e in edges:
        pair=e["source"],e["order"]
        site=calls.get(pair)
        if (not site or site.get("inactive") or bindings.get(pair)!=e["target"]
                or site["line"]!=e["line"] or site["condition"]!=e["condition"]):
            raise ValueError("Inconsistent call evidence")
    cycles,_=architecture.components(chosen,{(e["source"],e["target"]) for e in edges})
    return nodes,sorted(writes),sorted(raises),cycles


def _solve(index,stats,graph,view,packet,args):
    query=args["query"]
    key,target=args["key"],args["target"]
    intent,direction,left,right=_intent(query,key,args["direction"],target)
    choices,pool,rewrite=_candidates(index,graph,view,packet,left,key,args["scope"])
    ends=[]
    if intent=="path":
        ends,_,_=_candidates(index,graph,view,packet,right,target,"project")
    for row in choices+ends:
        node=graph.nodes[row["id"]]
        row.update(title=node["title"],line=node["line"],path=node["path"])
    steps=[dict(name="确定目标",detail={"path":"两点间的有向路径","impact":"追溯上游调用方",
               "locate":"定位实现并核对邻近调用","flow":"跟踪流程和条件分支"}[intent]),
           dict(name="检索入口",detail=f"本地候选 {pool} 个，复查 {len(choices)} 个"+
                ("，使用归档问题改写 "+rewrite if rewrite else ""))]
    result=dict(query=query,stamp=stats["stamp"],intent=intent,direction=direction,status="no_match",
                candidates=choices,endpoints=ends,pool=pool,rewrite=rewrite,key="",target="",path=[],
                nodes=[],edges=[],cycles=[],branches=[],writes=[],raises=[],limits=[],risks=[],
                steps=steps,verified=0,unresolved=0,summary="没有足够的源码证据，请指定函数或换用业务关键词。")
    if not choices or (intent=="path" and not ends):
        steps.append(dict(name="停止",detail="找不到有源码支持的入口或终点，不推测调用关系。"))
        return result
    key=choices[0]["id"]
    target=ends[0]["id"] if ends else ""
    depth,budget=args["depth"],args["budget"]
    chosen,edges,path,limits=_walk(graph,key,target,direction,depth,budget)
    steps.append(dict(name="沿图追踪",detail=f"最多 {depth} 跳、{budget} 个函数，发现 {len(edges)} 个调用点"))
    nodes,writes,raises,cycles=_witness(index,graph,view,chosen,edges)
    unresolved=sum(n["unresolved"] for n in nodes)
    risks=result["risks"]
    if pool>160:
        risks.append("初筛最多保留 160 个候选")
    if len(choices)>1 and (choices[1]["exact"] or choices[1]["score"]>=.88*choices[0]["score"]):
        risks.append("多个入口证据接近，请核对备选")
    if len(ends)>1 and ends[1]["exact"]:
        risks.append("有多个同名终点")
    if graph.warnings:
        risks.append(str(len(graph.warnings))+" 项文件解析告警")
    if any(n["decorated"] for n in nodes):
        risks.append("含装饰器，静态函数体无法保证实际调用行为")
    if unresolved:
        risks.append(str(unresolved)+" 处调用未解析或位于项目外")
    if limits:
        risks.append("局部图达到限制，可调整范围或从边界继续")
    if cycles:
        risks.append("包含递归调用")
    branches=[e for e in edges if e["condition"]]
    steps.append(dict(name="校验源码",detail=f"已核对 {len(edges)} 处绑定与行号，{len(branches)} 处带条件"))
    summary=f"{nodes[0]['title']} 涉及图中 {len(nodes)} 个函数、{len({n['path'] for n in nodes})} 个文件。"
    status="review" if risks else "matched"
    if target:
        if target not in chosen:
            status="no_path"
            summary="在当前静态解析结果和追踪范围内，未找到两点间的有向路径。"
        else:
            summary="找到一条 "+str(len(path))+" 跳的静态调用路径，各调用点仍需核对运行条件。"
    return dict(result,key=key,target=target,status=status,nodes=nodes,edges=edges,verified=len(edges),
                path=path,cycles=cycles,writes=writes,raises=raises,branches=branches,unresolved=unresolved,
                limits=limits,summary=summary)


@consistent
def ask(index,query="",key="",direction="auto",depth=4,budget=24,replay=False,stamp="",
        target="",scope="project"):
    if (not all(isinstance(v,str) for v in (query,key,direction,stamp,target,scope))
            or len(query)>200 or not (query.strip() or key) or type(depth)!=int or not 1<=depth<=8
            or type(budget)!=int or not 1<=budget<=64 or direction not in ("auto","in","out","both")):
        raise ValueError("Invalid investigation request")
    args=dict(query=query.strip(),key=key,direction=direction,depth=depth,budget=budget,target=target,scope=scope)
    stats,graph,view,packet=strata.context(index,replay,stamp)
    token=fingerprint([VERSION,stats["stamp"],args])
    saved=index.db.execute("SELECT result FROM investigations WHERE token=?",(token,)).fetchone()
    report=json.loads(saved[0]) if saved else _solve(index,stats,graph,view,packet,args)
    index.db.execute("INSERT OR REPLACE INTO investigations(token,stamp,request,result) VALUES(?,?,?,?)",
                     (token,stats["stamp"],json.dumps(args,ensure_ascii=False),json.dumps(report,ensure_ascii=False)))
    index.db.execute("""DELETE FROM investigations WHERE rowid NOT IN
        (SELECT rowid FROM investigations ORDER BY rowid DESC LIMIT 48)""")
    return dict(report,cached=bool(saved))


@consistent
def history(index,replay=False):
    stamp=strata.prepare(index,replay)["stamp"]
    return [dict(request=json.loads(row[0]),created=row[1]) for row in index.db.execute(
        "SELECT request,created FROM investigations WHERE stamp=? ORDER BY rowid DESC LIMIT 16",(stamp,))]


@consistent
def clear(index):
    index.db.execute("DELETE FROM investigations")
    return dict(cleared=True)


@consistent
def source(index,key,line=0,limit=100,replay=False,stamp=""):
    stats,graph,view,_=strata.context(index,replay,stamp)
    n=index.node(key)
    if (type(line)!=int or type(limit)!=int or not 1<=limit<=200
            or (line and not n["start"]<=line<=n["end"])):
        raise ValueError("Invalid citation")
    # The parser normalizes CR/LF. A form feed or Unicode line separator
    # inside a literal is still part of a single physical Python line.
    data=n["source"].split("\n")
    start=max(0,(line or n["start"])-n["start"]-limit//3)
    lines=[dict(line=n["start"]+i,text=text) for i,text in enumerate(data[start:start+limit],start)]
    linked=[e for e in graph.sites[key] if (e["source"],e["order"]) not in graph.inactive]
    external=[dict(line=r["line"],expression=r["expression"],condition=r["condition"])
              for r in index.unresolved(n) if not r.get("inactive")]
    return dict(card=strata.card(index,key),stamp=stats["stamp"],start=n["start"],end=n["end"],
                lines=lines,more=start+limit<len(data),previous=bool(start),edges=linked[:300],
                bindings=len(linked),unresolved=external[:100],contract=n["contract"],
                business=view["groups"][view["owner"][key]]["label"])
