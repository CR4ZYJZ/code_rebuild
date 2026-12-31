"""Project-specific reviewed business boundaries, separate from the observed call graph."""
import json
from .registry import fingerprint
from .snapshot import consistent,current

TABLES="""
CREATE TABLE IF NOT EXISTS engineering.curations(
 revision INTEGER PRIMARY KEY, action TEXT, actor TEXT, reason TEXT, snapshot TEXT,
 delta TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def evidence(index,graph,keys):
    # Bind each call in order, including unresolved symbols. Distinct sites can rebind
    # without changing the set of reachable nodes.
    if not hasattr(graph,"unit_stamps"):
        graph.unit_stamps={}
        graph.constants={}
        for name,value in index.db.execute("SELECT symbol,stamp FROM module_values ORDER BY path"):
            graph.constants.setdefault(name,[]).append(value)
    closure=set()
    stack=list(keys)
    while stack:
        key=stack.pop()
        if key in closure or key not in graph.adj:
            continue
        closure.add(key)
        stack.extend(graph.adj[key])
    affected=closure|{e["source"] for key in keys for e in graph.sites.get(key,[]) if e["target"]==key}
    missing=affected-graph.unit_stamps.keys()
    if missing:
        for k,unit,calls,refs in index.db.execute("""SELECT u.id,u.stamp,json_extract(n.data,'$.calls'),
            json_extract(n.data,'$.references')
            FROM units u JOIN nodes n ON u.id=n.id WHERE u.id IN (SELECT value FROM json_each(?))""",
            (json.dumps(sorted(missing)),)):
            targets=[(e["order"],e["target"]) for e in graph.sites[k] if e["source"]==k]
            values = [(name,graph.constants[name]) for name in json.loads(refs or "[]") if name in graph.constants]
            graph.unit_stamps[k]=fingerprint([unit,calls,targets] + ([values] if values else []))
    return {k:graph.unit_stamps[k] for k in sorted(affected)}


def changes(saved,live):
    return [k for k in sorted(saved.keys()|live.keys()) if saved.get(k)!=live.get(k)]


def state(index):
    from .architecture import projection
    rev=index.db.execute("SELECT coalesce(max(revision),0) FROM engineering.curations").fetchone()[0]
    pointer=(rev,index.stats["snapshot"],index.stats["epoch"],fingerprint(index.stats["warnings"]))
    if getattr(index,"_curation_key",None)==pointer:
        return index._curation_state
    groups={}
    labels=set()
    if rev:
        for raw, in index.db.execute("SELECT delta FROM engineering.curations ORDER BY revision"):
            delta=json.loads(raw)
            for number in delta["removed"]:
                groups.pop(number)
            for item in delta["updated"]:
                groups[item["id"]]=item
                labels.add(item["label"].casefold())
        graph=projection(index)
        for item in groups.values():
            checked=evidence(index,graph,item["keys"])
            item["changes"]=changes(item["evidence"],checked)
            item["active"]=not item["changes"] and not index.stats["warnings"]
    stamp=fingerprint([pointer,[(n,item["active"],item["keys"],item["label"]) for n,item in groups.items()]])
    index._curation_state=dict(revision=rev,stamp=stamp,groups=groups,labels=labels)
    index._curation_key=pointer
    return index._curation_state


def public(item):
    return {k:v for k,v in item.items() if k!="evidence"}


@consistent
def read(index,offset=0):
    if offset<0:
        raise ValueError
    live=state(index)
    history=[]
    for row in index.db.execute("SELECT * FROM engineering.curations ORDER BY revision DESC LIMIT 20 OFFSET ?",(offset,)):
        record=dict(row)
        delta=json.loads(record.pop("delta"))
        history.append(dict(record,removed=delta["removed"],updated=[public(g) for g in delta["updated"]]))
    return dict(stamp=live["stamp"],revision=live["revision"],groups=[public(g) for g in live["groups"].values()],
                history=history,offset=offset,warnings=len(index.stats["warnings"]))


def valid(value,limit):
    return isinstance(value,str) and value.strip() and value.isprintable() and len(value)<=limit


def build(index,stamp,action,reason,keys=None,label="",entry="",group=0):
    from .architecture import projection
    live=state(index)
    if stamp!=live["stamp"] or not valid(reason,300) or not index.matches_disk():
        raise ValueError("Stale review")
    graph=projection(index)
    groups=live["groups"]
    revision=live["revision"]+1
    args=dict(stamp=stamp,action=action,reason=reason,keys=keys if keys is not None else [],label=label,entry=entry,group=group)
    removed=[]
    updated=[]
    def save(number,title,selected,root):
        if (index.stats["warnings"] or not valid(title,60) or not isinstance(selected,list)
                or not 1<=len(selected)<=64 or not all(isinstance(k,str) and k in graph.adj for k in selected)
                or len(set(selected))!=len(selected) or root not in selected):
            raise ValueError("Invalid group or incomplete evidence")
        updated.append(dict(id=number,label=title.strip(),entry=root,keys=sorted(selected),
                            evidence=evidence(index,graph,selected),version=revision))
    if action=="assign" and not group:
        save(revision,label,keys,entry)
        for key,item in groups.items():
            rest=[k for k in item["keys"] if k not in keys]
            if len(rest)==len(item["keys"]):
                if item["label"].casefold()==label.strip().casefold():
                    raise ValueError("Duplicate label")
                continue
            if not item["active"]:
                raise ValueError("Review drift before moving members")
            removed.append(key)
            if rest:
                if item["label"].casefold()==label.strip().casefold():
                    raise ValueError("Split needs a distinct label")
                save(key,item["label"],rest,item["entry"] if item["entry"] in rest else min(rest,key=graph.priority))
    elif action in ("renew","retire") and group in groups and not (keys or label or entry):
        item=groups[group]
        removed.append(group)
        if action=="renew":
            if item["active"]:
                raise ValueError("Already current")
            save(group,item["label"],item["keys"],item["entry"])
    else:
        raise ValueError("Unknown operation")
    delta=dict(removed=removed,updated=sorted(updated,key=lambda v:v["id"]))
    result=dict(input=args,revision=revision,before=[public(groups[k]) for k in removed],
                after=[public(g) for g in delta["updated"]],preview=fingerprint([args,delta]))
    return result,delta


@consistent
def preview(index,**args):
    return build(index,**args)[0]


def apply(index,preview,**args):
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        result,delta=build(index,**args)
        if result["preview"]!=preview:
            raise ValueError("Review changed")
        index.db.execute("""INSERT INTO engineering.curations(revision,action,actor,reason,snapshot,delta)
                           VALUES(?,?,'local-reviewer',?,?,?)""",
                         (result["revision"],args["action"],args["reason"],index.stats["snapshot"],json.dumps(delta)))
    return read(index)


def matches(index,query):
    for g in state(index)["groups"].values():
        if g["active"] and g["label"].casefold() in query.casefold():
            yield g


@consistent
def local_query(index,query):
    return any(title in query.casefold() for title in state(index)["labels"])


def approved(index,number):
    item=state(index)["groups"].get(number)
    if not item or not item["active"]:
        raise ValueError("Review the group before extraction")
    return {k:item[k] for k in ("id","label","keys","entry","version")}


def template(index,group,stamp):
    """A user-initiated label export, never a binding to another source tree."""
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        live=state(index)
        if not stamp or live["stamp"]!=stamp or not index.matches_disk():
            raise ValueError("Review changed")
        label=approved(index,group)["label"]
        index.db.execute("""INSERT INTO engineering.curations(revision,action,actor,reason,snapshot,delta)
                           VALUES(?,'share','local-reviewer',?,?,?)""",
                         (live["revision"]+1,"手动导出组号 "+str(group)+" 的业务名称",index.stats["snapshot"],
                          json.dumps(dict(removed=[],updated=[]))))
        return dict(format="business-name/1",label=label)


def package(index,group,stamp,module,preview=None,parts=None):
    from . import sandbox
    with index.db:
        index.db.execute("BEGIN IMMEDIATE" if preview is not None else "BEGIN")
        current(index)
        if not stamp or stamp!=state(index)["stamp"]:
            raise ValueError("Review changed")
        item=approved(index,group)
        args=(index,item["entry"],item["keys"],module)
        if preview is None:
            return sandbox._prepare(*args,business=item,parts=parts)[0]
        return sandbox._create(*args,preview,business=item,parts=parts)
