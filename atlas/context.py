"""Bounded source evidence for the platform agent. Never execute the indexed code."""
from collections import defaultdict, deque

from .contracts import TICKETS
from .registry import fingerprint, generation
from .units import VERSION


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


def route(index, key, target):
    """One shortest static call chain, with evidence from every caller."""
    index.node(target)
    graph = index.graph(key,"out",8,100)
    outgoing = defaultdict(list)
    for edge in graph["edges"]:
        outgoing[edge["source"]].append({k:edge[k] for k in ("source","target","line","order","condition")})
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


def current(index):
    marker = index.db.execute("SELECT value FROM metadata WHERE key='registration'").fetchone()
    if (not marker or marker[0]!=fingerprint([index.stats["snapshot"],TICKETS])
            or generation(index.db)!=index.stats["epoch"]):
        raise ValueError("Stale workspace")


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
    # Reserve space for the root and the requested route before including snippets.
    for item,reason in order.items():
        n = index.node(item)
        block = f'{item} L{n["line"]} · {reason}'
        cap = budget//2 if reason.endswith("跳关联") else budget
        if len("\n\n".join(blocks+[block]))>cap:
            continue
        blocks.append(block)
        items.append(dict(id=item,reason=reason,line=n["line"],precision="reference"))
    for i,entry in enumerate(items):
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
        if plan["stamp"]!=stamp:
            raise ValueError("Evidence changed")
        row = index.db.execute("""INSERT INTO checkpoints(root,pin,budget,title,note,stamp,snapshot,epoch)
                                VALUES(?,?,?,?,?,?,?,?)""",
                               (key,pin,budget,title.strip(),note,stamp,plan["snapshot"],plan["epoch"]))
    return dict(id=row.lastrowid)


def history(index):
    return [dict(row) for row in index.db.execute(
        "SELECT id,title,root,created FROM checkpoints ORDER BY id DESC LIMIT 60")]


def resume(index,version):
    row = index.db.execute("SELECT * FROM checkpoints WHERE id=?",(version,)).fetchone()
    if not row:
        raise KeyError(version)
    current(index)
    plan = None
    if (row["snapshot"],row["epoch"])==(index.stats["snapshot"],index.stats["epoch"]):
        rebuilt = pack(index,row["root"],row["pin"],row["budget"])
        if rebuilt["stamp"]==row["stamp"]:
            plan = rebuilt
    return dict(**dict(row),context=plan,stale=plan is None)
