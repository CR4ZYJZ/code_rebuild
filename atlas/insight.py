"""Reviewable capability suggestions and a non-destructive business partition."""
import ast
from collections import Counter,defaultdict,deque
import textwrap

from . import architecture,boundary,curation,semantic
from .contracts import TICKETS
from .providers import Session
from .snapshot import consistent


def implicit(index):
    """Decorator evidence only. No guessed call sites are inserted."""
    names={"route","get","put","post","patch","delete","receiver","register","task","shared_task",
           "event","on_event","command","action","handler","websocket","callback"}
    result=[]
    rows=index.db.execute("""SELECT id,json_extract(data,'$.source'),json_extract(data,'$.start')
        FROM nodes WHERE instr(json_extract(data,'$.source'),'@')>0 ORDER BY id""")
    for key,source,line in rows:
        if not source.lstrip().startswith("@"):
            continue
        try:
            fn=ast.parse(textwrap.dedent(source)).body[0]
        except (SyntaxError,ValueError,RecursionError):
            continue
        for d in getattr(fn,"decorator_list",[]):
            expr=d.func if isinstance(d,ast.Call) else d
            label=ast.unparse(expr)[:100]
            if label.split(".")[-1] in names:
                result.append(dict(id="hint-"+key,label="@"+label,entry=key,kind="implicit",
                                   line=line+d.lineno-1,size=1,files=1,keys=[key]))
                break
    return result


def partition(index,stamp=""):
    state=curation.state(index)
    if stamp and state["stamp"]!=stamp:
        raise ValueError("Stale business view")
    graph=architecture.projection(index)
    saved=getattr(graph,"reviewed",None)
    if saved and saved["stamp"]==state["stamp"]:
        return graph,saved
    owner={}
    groups={}
    def add(k,label,kind,entry,members,version=0):
        if not members:
            return
        if entry not in members:
            entry=min(members,key=graph.priority)
        groups[k]=dict(id=k,label=label,kind=kind,entry=entry,size=len(members),version=version,
                       files=len({graph.nodes[m]["path"] for m in members}),keys=members)
        owner.update(dict.fromkeys(members,k))
    for g in state["groups"].values():
        if g["active"]:
            add("manual-"+str(g["id"]),g["label"],"manual",g["entry"],g["keys"],g["version"])
    for key in graph.kind["business"]:
        g=graph.nodes[key]
        remaining=[k for k in graph.children[key] if k not in owner]
        residual=g["entry"] and g["entry"] not in remaining
        add(key,"剩余职责 · "+g["name"] if residual else g["name"],
            "residual" if residual else g["basis"],g["entry"],remaining)
    links=Counter()
    inside=Counter()
    for call in graph.calls:
        if (call["source"],call["order"]) in graph.inactive:
            continue
        a,b=owner[call["source"]],owner[call["target"]]
        if a==b:
            inside[a]+=1
        else:
            links[a,b]+=1
    for key,group in groups.items():
        group["internal"]=inside[key]
    if not hasattr(graph,"hints"):
        graph.hints=implicit(index)
    saved=dict(stamp=state["stamp"],map=graph.stamp,owner=owner,groups=groups,revision=state["revision"],
               internal=sum(inside.values()),crossing=sum(links.values()),links=links,
               pending=sum(not g["active"] for g in state["groups"].values()))
    graph.reviewed=saved
    return graph,saved


def brief(g):
    return {k:v for k,v in g.items() if k!="keys"}


@consistent
def catalog(index,mode="all",query="",offset=0,stamp="",limit=18):
    if mode not in ("all","manual","implicit") or offset<0 or not 1<=limit<=50 or len(query)>200:
        raise ValueError
    graph,data=partition(index,stamp)
    order={"manual":0,"entry":1,"residual":2,"shared":3,"isolated":4}
    rows=graph.hints if mode=="implicit" else sorted(data["groups"].values(),
        key=lambda g:(order[g["kind"]],-g["files"],-g["size"],g["id"]))
    q=query.strip().casefold()
    rows=[g for g in rows if (mode!="manual" or g["kind"]=="manual") and
          (not q or q in g["label"].casefold() or any(q in k.casefold() for k in g["keys"]))]
    return dict(stamp=data["stamp"],map=graph.stamp,total=len(rows),revision=data["revision"],pending=data["pending"],
                counts=dict(all=len(data["groups"]),implicit=len(graph.hints),
                            manual=sum(g["kind"]=="manual" for g in data["groups"].values())),
                groups=[brief(g) for g in rows[offset:offset+limit]],offset=offset,
                crossing=data["crossing"],internal=data["internal"],
                model=bool(getattr(index,"online",False) and graph.snapshot==TICKETS["snapshot"]))


@consistent
def neighborhood(index,key,stamp):
    graph,view=partition(index,stamp)
    focus=view["owner"][key]
    weights=Counter()
    for (a,b),count in view["links"].items():
        if focus in (a,b):
            weights[b if a==focus else a]+=count
    peers=[k for k,_ in weights.most_common(12)]
    visible={focus,*peers}
    links={}
    for call in graph.calls:
        if (call["source"],call["order"]) in graph.inactive:
            continue
        a,b=(view["owner"][call[k]] for k in ("source","target"))
        if a in visible and b in visible and a!=b:
            links.setdefault((a,b),dict(source=a,target=b,count=view["links"][a,b],sample=call))
    cycles,_=architecture.components(visible,links)
    component={k:i for i,part in enumerate(cycles) for k in part}
    for (a,b),edge in links.items():
        edge["cycle"]=a in component and component[a]==component.get(b)
    return dict(focus=focus,omitted=len(weights)-len(peers),edges=list(links.values()),
                nodes=[brief(view["groups"][g]) for g in [focus,*peers]])


@consistent
def export(index,stamp):
    if not stamp:
        raise ValueError
    graph,view=partition(index,stamp)
    return dict(schema="reviewed/1",snapshot=graph.snapshot,map=graph.stamp,stamp=stamp,
                revision=view["revision"],groups=list(view["groups"].values()),
                edges=[dict(source=a,target=b,count=n) for (a,b),n in sorted(view["links"].items())],
                hints=graph.hints,pending=view["pending"])


def infer(graph,key,area,edges):
    """First-hop ownership within the flow, plus separate joins, effects and sibling actions."""
    suggestions=[]
    seen=set()
    def offer(kind,label,keys,why,anchor):
        keys=list(dict.fromkeys(keys))
        if not keys or frozenset(keys) in seen:
            return
        seen.add(frozenset(keys))
        suggestions.append(dict(kind=kind,label=label[:60],keys=keys,why=why,entry=anchor))
    nodes=graph.nodes
    paths=set(area)
    offer("flow",nodes[key]["title"],area,"沿已解析的调用展开，含共享实现，按需排除",key)
    incoming=defaultdict(list)
    writers=defaultdict(list)
    for edge in edges:
        incoming[edge["target"]].append(edge["source"])
    for k in area:
        for effect in nodes[k]["writes"]:
            writers[effect].append(k)
    for target,sources in incoming.items():
        branches=sorted(set(sources)-{key,target})
        if len(branches)>1:
            effect="、".join(nodes[target]["writes"]) or nodes[target]["name"]
            offer("converge",nodes[target]["title"],[*branches,target],"多个分支汇入 "+effect,target)
    for effect,keys in writers.items():
        if len(keys)>1:
            offer("effect","写入 "+effect,keys,"契约共同写入 "+effect,keys[0])
    parts=defaultdict(list)
    for first in graph.adj[key]:
        if first==key or first not in paths:
            continue
        seen_branch={key,first}
        queue=deque([first])
        while queue:
            item=queue.popleft()
            parts[item].append(first)
            for dest in graph.adj[item]:
                if dest in paths and dest not in seen_branch:
                    queue.append(dest)
                    seen_branch.add(dest)
    for first in graph.adj[key]:
        if first not in parts:
            continue
        members=[k for k,owners in parts.items() if owners==[first]]
        if first in members:
            offer("branch",nodes[first]["title"],members,"该入口下独有的分支，已排除其他分支共用的下游",first)
    return suggestions


@consistent
def understand(index,key="",query="",stamp="",group="",pinned=None):
    graph,view=partition(index,stamp)
    choices=[]
    if group:
        key=view["groups"][group]["entry"]
    elif query:
        if len(query)>200:
            raise ValueError
        choices=boundary.choose(index,query)[:5]
        key=choices[0]["id"] if choices else None
    if not key:
        return dict(key=None,stamp=view["stamp"],candidates=[])
    if key not in graph.adj:
        raise ValueError
    depth,bounded=graph.reach(key)
    selected=view["groups"][view["owner"][key]]
    # A partition and a reachable flow answer different questions.
    by_group=bool(group) or selected["kind"]=="manual"
    members=selected["keys"] if by_group else list(depth)
    selection=[selected["entry"],*(k for k in members if k!=selected["entry"])] if by_group else members
    omitted=max(0,len(selection)-64)
    selection=selection[:64]
    if pinned is not None and (len(pinned)>64 or not all(isinstance(k,str) and k in graph.adj for k in pinned)):
        raise ValueError("Invalid selection")
    ids=list(dict.fromkeys([*depth,*selection,*(pinned or [])]))
    included=set(ids)
    edges=[e for k in ids for e in graph.sites[k] if e["source"]==k and e["target"] in included
           and (k,e["order"]) not in graph.inactive]
    suggestions=infer(graph,key,depth,[e for e in edges if e["source"] in depth and e["target"] in depth])
    functions=[]
    for k in ids:
        node=graph.nodes[k]
        owner=view["groups"][view["owner"][k]]
        contract=index.node(k)["contract"]
        functions.append(dict(id=k,name=node["name"],title=node["title"],path=node["path"],line=node["line"],
            depth=depth.get(k),writes=node["writes"],raises=contract["raises"],unresolved=node["unresolved"],
            owner=owner["label"],kind=owner["kind"],shared=graph.nodes[node["business"]]["basis"]=="shared",
            callers=sorted({e["source"] for e in graph.sites[k] if e["target"]==k and e["source"] not in included
                            and (e["source"],e["order"]) not in graph.inactive})))
    outside=[]
    if selected["kind"]=="manual":
        reachable=index.graph(selected["entry"],"both",3,75)["nodes"]
        outside=sorted(set(selected["keys"])-{n["id"] for n in reachable})
    return dict(key=key,functions=functions,stamp=view["stamp"],map=graph.stamp,edges=edges,outside_budget=outside,
                selection=selection,omitted=omitted,by_group=by_group,candidates=choices,
                writes=sorted({w for n in functions for w in n["writes"]}),bounded=bounded,
                files=len({n["path"] for n in functions}),suggestions=suggestions,group=brief(selected),
                manual=selected["keys"] if selected["kind"]=="manual" else [])


def suggest(index,stamp):
    if not stamp or not getattr(index,"online",False) or index.stats["snapshot"]!=TICKETS["snapshot"]:
        raise ValueError("Only public tickets")
    catalog(index,stamp=stamp)
    nodes,data=semantic.context(index)
    session=Session(index,[1])
    lines={k:sorted({s["line"] for s in n["control"]["steps"] if s["kind"]!="limit"}) for k,n in nodes.items()}
    data["allowed_citation_lines"]=lines
    def validate(value):
        profiles=semantic.profiles(value,nodes)
        for k,item in profiles.items():
            line=value[k]["line"]
            if type(line)!=int or line not in lines[k]:
                raise ValueError("Unverified line")
            item["line"]=line
        return profiles
    prompt=semantic.PROFILE+" 每个函数对象还必须包含整数 line，引用支持 summary 的实际动作或条件行，只能从该函数的 allowed_citation_lines 中选择。"
    profiles=session.chat("architecture",prompt,data,validate) or {}
    catalog(index,stamp=stamp)
    result={}
    for key,p in profiles.items():
        name=p["group"]
        item=result.setdefault(name,dict(label=name,keys=[],kind="model",why="模型建议，逐函数核验",entry=key,claims=[]))
        item["keys"].append(key)
        item["claims"].append(dict(id=key,line=p["line"],summary=p["summary"],entities=p["entities"]))
    return dict(suggestions=list(result.values()),records=session.records,stamp=stamp)
