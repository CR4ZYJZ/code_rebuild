"""An exact partition of visible functions, with call witnesses at mixed granularities."""
import ast
import json
from collections import Counter, defaultdict
import textwrap

from . import architecture, context, insight, curation
from .registry import fingerprint

TABLES="""
CREATE TABLE IF NOT EXISTS engineering.diagnostics(
 issue TEXT, revision INTEGER, decision TEXT, reason TEXT, actor TEXT, evidence TEXT, snapshot TEXT,
 created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(issue, revision));
CREATE TABLE IF NOT EXISTS engineering.diagnostic_scope(issue TEXT PRIMARY KEY, kind TEXT, members TEXT);
"""
from .snapshot import consistent
from .focus import overview


def _active(graph):
    return [e for e in graph.calls if (e["source"],e["order"]) not in graph.inactive]


@consistent
def view(index, expanded=None, focus="", target="", stamp="", offset=0):
    graph, overlay = insight.partition(index, stamp)
    expanded = dict(expanded or {})
    if (len(expanded)>64 or type(offset)!=int or offset<0 or offset%40 or
            any(k not in graph.nodes or graph.nodes[k]["level"] not in ("module","feature")
                or type(v)!=int or v<0 or v%8 or v>=max(1,len(graph.children[k])) for k,v in expanded.items())
            or (focus and focus not in graph.adj) or (target and (not focus or target not in graph.adj))):
        raise ValueError("Invalid panorama scope")
    trace = context.route(index,focus,target) if target else dict(found=False,edges=[],truncated=False)
    path = trace["edges"]
    pins = {k for k in (focus,target) if k}
    pins.update(e["target"] for e in path)
    ancestors = {graph.nodes[k][field] for k in pins for field in ("parent","module")}
    forced = pins | ancestors
    leaves, owner = {}, {}

    def leaf(key, members):
        leaves[key] = dict(size=len(members),internal=0)
        owner.update(dict.fromkeys(members,key))

    def branch(k):
        node = graph.nodes[k]
        level = node["level"]
        row = {field:node[field] for field in ("id","name","size","level","leader")}
        row.update(children=[],hidden=0,opened=False,offset=0,total=len(graph.children.get(k,[])))
        if level=="function":
            row.update(line=node["line"],path=node["path"],label=overlay["groups"][overlay["owner"][k]]["label"])
            leaf(k,[k])
        elif k in expanded or k in ancestors:
            children = sorted(graph.children[k],key=graph.priority)
            start = expanded.get(k,0)
            visible = set(children[start:start+8]) | forced
            rest = []
            row.update(opened=True,offset=start)
            for child in children:
                if child in visible:
                    row["children"].append(branch(child))
                else:
                    rest.extend([child] if level=="feature" else graph.members[child])
            if rest:
                leaf(k,rest)
                row["hidden"] = len(rest)
        else:
            leaf(k,graph.members[k])
        return row

    ids = sorted(graph.kind["module"],key=graph.priority)
    show = set(ids[offset:offset+40]) | ancestors
    modules = [branch(k) for k in ids if k in show]
    hidden = [k for k in ids if k not in show]
    if hidden:
        leaf("other",[f for k in hidden for f in graph.members[k]])
    highlights = {(e["source"],e["target"]):e for e in path}
    calls = _active(graph)
    edges = {}
    visible={m["id"] for m in modules}
    links=set()
    for site in calls:
        src,dst=(graph.nodes[site[field]]["module"] for field in ("source","target"))
        if src!=dst:
            links.add((src if src in visible else "other",dst if dst in visible else "other"))
        a,b = owner[site["source"]],owner[site["target"]]
        if a==b:
            leaves[a]["internal"]+=1
            continue
        line = edges.setdefault((a,b),dict(source=a,target=b,count=0,highlight=(a,b) in highlights,
                                            sample=highlights.get((a,b),site)))
        line["count"]+=1
    return dict(modules=modules,layout=overview(modules,hidden,links),leaves=leaves,edges=list(edges.values()),stamp=overlay["stamp"],
                focus=focus,target=target,offset=offset,total=len(ids),hidden=len(hidden),
                functions=len(owner),calls=len(calls),internal=sum(r["internal"] for r in leaves.values()),
                path=path,found=trace["found"],bounded=trace["truncated"],pending=overlay["pending"])


def _duplicates(index):
    groups = defaultdict(list)
    for key,src in index.db.execute("SELECT id,json_extract(data,'$.source') FROM nodes ORDER BY id"):
        try:
            fn = ast.parse(textwrap.dedent(src)).body[0]
            if not isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)):
                continue
            body = fn.body[int(ast.get_docstring(fn) is not None):]
            tree = ast.Module(body=body,type_ignores=[])
            if sum(1 for _ in ast.walk(tree))<6:
                continue
            groups[ast.dump(tree)].append(key)
        except (SyntaxError,ValueError,RecursionError):
            continue
    return [keys for keys in groups.values() if len(keys)>1]


def _audit(index,graph):
    lines = _active(graph)
    calls = defaultdict(dict)
    for e in lines:
        calls[e["source"]].setdefault(e["target"],e)
    cycles,_ = architecture.components(graph.adj,{(e["source"],e["target"]) for e in lines})
    results = []

    def offer(kind,keys,why,action,sites):
        identity=keys[0] if kind=="coupling" else sorted(keys)
        results.append(dict(kind=kind,id=fingerprint([kind,identity]),members=keys,
            keys=keys[:12],count=len(keys),why=why,action=action,
            evidence=[dict(id=k,line=graph.nodes[k]["line"]) for k in keys[:12]],sites=sites[:12]))

    for part in cycles:
        members = set(part)
        sites = [e for k in part for t,e in calls[k].items() if t in members]
        offer("cycle",part,f"{len(part)} 个函数形成递归或相互依赖",
              "核对递归出口与依赖方向。若是跨职责互调，可先分离接口。",sites)
    for k,dest in calls.items():
        if len(dest)>=3:
            offer("coupling",[k,*dest],f"单个函数直接依赖 {len(dest)} 个不同函数",
                  "核对编排入口。保留调用顺序，评估能否按职责拆分分支。",list(dest.values()))
    for keys in _duplicates(index):
        offer("duplicate",keys,f"{len(keys)} 处函数体语法结构相同",
              "先比对入参、全局绑定和副作用，再判断是否值得共用实现。",[])
    return sorted(results,key=lambda r:(-r["count"],r["kind"],r["keys"][0]))


@consistent
def health(index,stamp="",kind="",offset=0):
    if kind not in ("","cycle","duplicate","coupling") or offset<0:
        raise ValueError("Invalid audit")
    graph, overlay = insight.partition(index, stamp)
    if not hasattr(graph,"audit"):
        graph.audit = _audit(index,graph)
    history=defaultdict(list)
    for row in index.db.execute("SELECT * FROM engineering.diagnostics ORDER BY revision DESC"):
        history[row["issue"]].append(dict(row))
    related=defaultdict(set)
    for issue,category,raw in index.db.execute("SELECT issue,kind,members FROM engineering.diagnostic_scope"):
        if category in ("cycle","duplicate"):
            for k in json.loads(raw):
                related[category,k].add(issue)
    items=[]
    for r in graph.audit:
        if kind and r["kind"]!=kind:
            continue
        log=history[r["id"]]
        last=log[0] if log else None
        state="new"
        if last:
            state=last["decision"] if not graph.warnings and last["evidence"]==_signature(index,graph,r) else "stale"
        if not last and r["kind"]!="coupling":
            overlap={issue for k in r["members"] for issue in related.get((r["kind"],k),())}
            if overlap:
                state="stale"
                log=[history[issue][0] for issue in sorted(overlap)]
        items.append(dict(r,state=state,revision=last["revision"] if last else 0,history=log[:8]))
    priority={"stale":0,"priority":1,"new":2,"accepted":3}
    items.sort(key=lambda r:priority[r["state"]])
    page=[{k:v for k,v in item.items() if k!="members"} for item in items[offset:offset+12]]
    return dict(items=page,total=len(items),offset=offset,stamp=overlay["stamp"],
                states=dict(Counter(r["state"] for r in items)),
                counts=dict(Counter(r["kind"] for r in graph.audit)))


def _signature(index,graph,item):
    return fingerprint([item["members"],curation.evidence(index,graph,item["members"])])


def decide(index,stamp,issue,revision,decision,reason):
    if not stamp or decision not in ("priority","accepted","new") or not curation.valid(reason,240):
        raise ValueError("Invalid diagnostic decision")
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        graph,overlay=insight.partition(index,stamp)
        if not hasattr(graph,"audit"):
            graph.audit=_audit(index,graph)
        item=next((r for r in graph.audit if r["id"]==issue),None)
        latest=index.db.execute("SELECT coalesce(max(revision),0) FROM engineering.diagnostics WHERE issue=?",
                                (issue,)).fetchone()[0]
        if not item or graph.warnings or revision!=latest or not index.matches_disk():
            raise ValueError("Refresh before reviewing")
        index.db.execute("INSERT OR REPLACE INTO engineering.diagnostic_scope VALUES(?,?,?)",
                         (issue,item["kind"],json.dumps(item["members"])))
        index.db.execute("""INSERT INTO engineering.diagnostics
            (issue,revision,decision,reason,actor,evidence,snapshot) VALUES(?,?,?,?,?,?,?)""",
            (issue,revision+1,decision,reason.strip(),"local",_signature(index,graph,item),graph.snapshot))
        return dict(id=issue,revision=revision+1,stamp=overlay["stamp"])
