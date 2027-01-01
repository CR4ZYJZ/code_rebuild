"""Bounded source evidence for the platform agent. Never execute the indexed code."""
from collections import defaultdict, deque

from .registry import fingerprint
from .snapshot import consistent, current
from .units import VERSION
from .memory import relevant
from .learning import active
from .exchange import recalled


@consistent
def paths(index, key, outcome="", choices=None, limit=24):
    """One function at a time. Preserve branch decisions, including missing else."""
    if outcome not in ("","raise","return","end","limit") or not 1 <= limit <= 64:
        raise ValueError("Invalid path filter")
    control = index.node(key)["control"]
    steps = control["steps"]
    guards = {str(s["line"]):s["text"] for s in steps if s["kind"]=="branch"}
    choices = choices or {}
    if any(k not in guards or type(v) is not bool for k,v in choices.items()):
        raise ValueError("Unknown condition")
    pending = [(0 if steps else None,[],{},False)]
    results = []
    visited = 0
    while pending and visited < 4096 and len(results)<=limit:
        pos, chain, decisions, uncertain = pending.pop()
        visited += 1
        terminal = "end"
        if pos is not None:
            step = steps[pos]
            chain = [*chain,pos]
            uncertain |= step["kind"] in ("limit","opaque")
            line = str(step["line"])
            for i, dest in reversed(list(enumerate(step["next"]))):
                taken = decisions
                if step["kind"]=="branch":
                    if line in choices and choices[line]!=(i==0):
                        continue
                    taken = {**decisions,line:i==0}
                pending.append((dest,chain,taken,uncertain))
            if step["next"]:
                continue
            terminal = step["kind"]
        if (not outcome or outcome==terminal) and choices.items()<=decisions.items():
            results.append(dict(indices=chain,lines=[steps[i]["line"] for i in chain],
                                decisions=decisions,outcome=terminal,uncertain=uncertain))
    return dict(guards=guards,paths=results[:limit],truncated=bool(pending or len(results)>limit
                or control["truncated"]),snapshot=index.stats["snapshot"])


def guards(control):
    """Necessary guards at a join are the intersection of all incoming decisions."""
    incoming = {0:set()}
    sites = {}
    for pos,step in enumerate(control["steps"]):
        facts = incoming.get(pos,set())
        for site in step["sites"]:
            sites[site] = [text for _,text in sorted(facts)]
        for i,dest in enumerate(step["next"]):
            if dest is None:
                continue
            carried = facts
            if step["kind"]=="branch":
                text = step["text"]
                carried = facts | {(pos,text if i==0 else f"not ({text})")}
            incoming[dest] = carried if dest not in incoming else incoming[dest]&carried
    return sites


def guarded(edge, sites, control):
    order = edge["order"]
    if order in control.get("inactive", ()):
        return None
    uncertain = order not in sites
    if uncertain and not control["truncated"] and order not in control["opaque_sites"]:
        return None
    conditions = sites.get(order,[])
    text = edge["condition"]
    if conditions and not all(condition in text for condition in conditions):
        text = " ∧ ".join(conditions+([text] if text else []))
    return dict(source=edge["source"], target=edge["target"], line=edge["line"], order=order,
                condition=text, uncertain=uncertain)


@consistent
def route(index, key, target):
    """One shortest static call chain, with evidence from every caller."""
    index.node(target)
    graph = index.graph(key,"out",8,100)
    outgoing = defaultdict(list)
    evidence = {}
    for edge in graph["edges"]:
        source = edge["source"]
        if source not in evidence:
            control = index.node(source)["control"]
            evidence[source] = guards(control),control
        step = guarded(edge, *evidence[source])
        if step:
            outgoing[source].append(step)
    seen = {key}
    pending = deque([(key,[])])
    while pending:
        here, chain = pending.popleft()
        if here==target:
            return dict(found=True,edges=chain,truncated=graph["truncated"])
        for edge in outgoing[here]:
            child = edge["target"]
            if child not in seen:
                seen.add(child)
                pending.append((child,chain+[edge]))
    bounded = graph["truncated"] or any(n["level"]==8 for n in graph["nodes"])
    return dict(found=False,edges=[],truncated=bounded)


@consistent
def pack(index, key, pin="", budget=3000):
    if not 400<=budget<=16000:
        raise ValueError("Invalid budget")
    current(index)
    chain = route(index,key,pin) if pin else None
    order = {key:"入口"}
    if chain:
        for edge in chain["edges"]:
            order[edge["target"]] = "路径 L"+str(edge["line"])
        if pin!=key:
            order[pin] = "指定函数"
    nearby = index.graph(key,"both",3,45)
    for node in nearby["nodes"]:
        order.setdefault(node["id"],str(node["level"])+" 跳关联")
    blocks, items = [], []
    from .curation import state
    reviews = []
    for group in sorted(state(index)["groups"].values(),
                        key=lambda g: (key not in g["keys"], -g["version"])):
        if not group["active"] or order.keys().isdisjoint(group["keys"]):
            continue
        line = (f'[已校正 #{group["id"]} v{group["version"]}] {group["label"]} · '
                f'入口 {group["entry"]} · {len(group["keys"])} 个函数')
        if len("\n\n".join(blocks+[line])) <= budget//3:
            blocks.append(line)
            reviews.append(group["id"])
    notes, included = relevant(index,order), []
    for note in notes:
        line = f'[{note["kind"]} #{note["id"]} {note["node"]}] {note["body"]}'
        if len("\n\n".join(blocks+[line]))<=budget//3:
            blocks.append(line)
            included.append(note["id"])
    skills=[]
    for version,node,steps in active(index,order):
        line=f'[只读 Skill #{version} {node}] '+"。".join(steps)
        if len("\n\n".join(blocks+[line]))<=budget//3:
            blocks.append(line)
            skills.append(version)
    transfers=[]
    for number,steps in recalled(index,key):
        line=f'[共享核验 #{number}] '+"。".join(steps)
        if len("\n\n".join(blocks+[line]))<=budget//3:
            blocks.append(line)
            transfers.append(number)
    alternatives=[]
    partial_routes=bool(pin and pin!=key and budget<1200)
    if pin and pin!=key and budget>=1200:
        from .branches import analyze
        result=analyze(index,key,pin,limit=4)
        partial_routes=result["bounded"]
        for path in result["paths"]:
            conditions=path["conditions"]
            shortened=len(conditions)>6 or any(len(c["text"])>80 for c in conditions)
            partial_routes|=shortened
            guards="、".join(c["text"][:80]+" "+c["label"] for c in conditions[:6])
            calls=" → ".join(e["source"].split("::")[-1]+" L"+str(e["line"])+"#"+str(e["order"])
                             for e in path["chain"])
            note=" · 未穷尽" if result["bounded"] or shortened else ""
            line=f'[静态候选路径{note}] {calls} → {pin.split("::")[-1]}　{guards}'
            if len("\n\n".join(blocks+[line]))<=budget//2:
                alternatives.append(path["id"])
                blocks.append(line)
            else:
                partial_routes=True
    # Reserve space for the root and the requested route before including snippets.
    for item,reason in order.items():
        n = index.node(item)
        block = f'{item} L{n["line"]} · {reason}'
        cap = budget//2 if reason.endswith("跳关联") else budget
        if len("\n\n".join(blocks+[block]))>cap:
            continue
        blocks.append(block)
        items.append(dict(id=item,reason=reason,line=n["line"],precision="reference"))
    for i,entry in enumerate(items,len(reviews)+len(included)+len(skills)+len(transfers)+len(alternatives)):
        n = index.node(entry["id"])
        remaining = budget-len("\n\n".join(blocks))
        full = "\n" + n["source"]
        hint = "\n" + (n["contract"].get("meaning") or n["doc"] or n["signature"])[:160]
        if len(full)<=remaining:
            entry["precision"] = "source"
            blocks[i] += full
        elif len(hint)<=remaining:
            entry["precision"] = "summary"
            blocks[i] += hint
    text = "\n\n".join(blocks)
    state = dict(key=key,pin=pin,budget=budget,text=text,used=len(text),items=items,route=chain,
                 partial_routes=partial_routes,
                 alternatives=alternatives,reviews=reviews,memory=included,memory_omitted=len(notes)-len(included),skills=skills,transfers=transfers,
                 memory_version=fingerprint([r["id"] for r in notes]),
                 snapshot=index.stats["snapshot"],epoch=index.stats["epoch"],
                 omitted=len(order)-len(items),truncated=nearby["truncated"])
    current(index)
    state["stamp"] = fingerprint([VERSION,state])
    return state


def save(index,key,title,stamp,pin="",budget=3000,note=""):
    if not 1<=len(title.strip())<=100 or len(note)>1200:
        raise ValueError("Invalid handoff")
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        plan = pack(index,key,pin,budget)
        if plan["stamp"]!=stamp or not index.matches_disk():
            raise ValueError("Evidence changed")
        row = index.db.execute("""INSERT INTO checkpoints(root,pin,budget,title,note,stamp,snapshot,epoch)
                                VALUES(?,?,?,?,?,?,?,?)""",
                               (key,pin,budget,title.strip(),note,stamp,plan["snapshot"],plan["epoch"]))
    return dict(id=row.lastrowid)


def history(index):
    return [dict(row) for row in index.db.execute(
        "SELECT id,title,root,created FROM checkpoints ORDER BY id DESC LIMIT 60")]


@consistent
def resume(index,version):
    row = index.db.execute("SELECT * FROM checkpoints WHERE id=?",(version,)).fetchone()
    if not row:
        raise KeyError(version)
    current(index)
    plan = None
    if (row["snapshot"],row["epoch"])==(index.stats["snapshot"],index.stats["epoch"]):
        rebuilt = pack(index,row["root"],row["pin"],row["budget"])
        if rebuilt["stamp"]==row["stamp"] and index.matches_disk():
            plan = rebuilt
    return dict(**dict(row),context=plan,stale=plan is None)
