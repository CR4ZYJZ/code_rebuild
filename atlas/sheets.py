"""Project-local view drafts with optimistic versions, separate from business approvals."""
import json
import re
from . import curation,insight,focus
from .registry import fingerprint
from .snapshot import consistent

TABLES="""
CREATE TABLE IF NOT EXISTS sheet_jobs(scope TEXT,revision INTEGER,job TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS engineering.sheets(
 scope TEXT, revision INTEGER, evidence TEXT, snapshot TEXT, drawing TEXT,
 created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(scope,revision));
"""


def _scope(index,keys,stamp):
    graph,view=insight.partition(index,stamp)
    if (not stamp or not 1<=len(keys)<=49 or not all(type(k)==str and k in graph.nodes for k in keys)
            or len(set(keys))!=len(keys)):
        raise ValueError("Bad selection")
    level=graph.nodes[keys[0]]["level"]
    if level not in ("module","function") or any(graph.nodes[k]["level"]!=level for k in keys):
        raise ValueError("Mixed granularity")
    keys=sorted(keys)
    members={k:graph.members[k] if level=="module" else [k] for k in keys}
    owner={f:k for k in keys for f in members[k]}
    rows=[dict(id=k,name=graph.nodes[k]["name"],size=len(members[k]),line=graph.nodes[k].get("line",0),
               path=graph.nodes[k].get("path",""),internal=0) for k in keys]
    by_id={n["id"]:n for n in rows}
    edges={}
    outside=0
    for e in graph.calls:
        if (e["source"],e["order"]) in graph.inactive:
            continue
        a,b=owner.get(e["source"]),owner.get(e["target"])
        if not a or not b:
            outside+=bool(a or b)
        elif a==b:
            by_id[a]["internal"]+=1
        else:
            edge=edges.setdefault((a,b),dict(source=a,target=b,count=0,sample=e))
            edge["count"]+=1
    layout,_=focus.layers(keys,edges)
    scope=fingerprint([level,keys])
    evidence=fingerprint([rows,list(edges.values()),outside,
                          curation.evidence(index,graph,owner),graph.warnings])
    row=index.db.execute("SELECT * FROM engineering.sheets WHERE scope=? ORDER BY revision DESC LIMIT 1",
                         (scope,)).fetchone()
    stale=bool(row and row["evidence"]!=evidence)
    approved=[dict(id=int(g["id"].split("-")[1]),label=g["label"],keys=g["keys"],version=g["version"])
              for g in view["groups"].values() if g["kind"]=="manual" and set(g["keys"])<=owner.keys()
              and level=="function" and 2<=len(g["keys"])<=24]
    jobs={}
    parents={}
    if row and not stale and approved:
        for job,revision,gid,version in index.db.execute("""
                SELECT j.job,j.revision,json_extract(g.record,'$.plan.business.id'),json_extract(g.record,'$.plan.business.version')
                FROM sheet_jobs j JOIN sandbox_graphs g ON g.job=j.job AND g.revision=1
                WHERE j.scope=? AND j.revision<=? ORDER BY j.rowid""",(scope,row["revision"])):
            if any(g["id"]==gid and g["version"]==version for g in approved):
                parents[str(gid)]=job
                if revision==row["revision"]:
                    jobs[str(gid)]=job
    return dict(scope=scope,stamp=view["stamp"],evidence=evidence,level=level,layout=layout,nodes=rows,
                approved=approved,parents=parents,jobs=jobs,job=jobs.get(str(approved[0]["id"]),"") if approved else "",
                edges=list(edges.values()),outside=outside,revision=row["revision"] if row else 0,stale=stale,
                drawing=json.loads(row["drawing"]) if row and not stale else None)


@consistent
def load(index,keys,stamp):
    return _scope(index,keys,stamp)


def _validate(drawing,keys):
    parts=drawing.get("parts",{})
    if not isinstance(parts,dict) or not set(parts)<=set(keys) or any(
            not isinstance(v,str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,29}",v) for v in parts.values()):
        raise ValueError("Invalid package assignment")
    if set(drawing)-{"parts"}!={"positions","groups"} or not isinstance(drawing["positions"],dict):
        raise ValueError
    coords,groups=drawing["positions"],drawing["groups"]
    if not isinstance(groups,list) or set(coords)!=set(keys):
        raise ValueError
    for xy in coords.values():
        if type(xy)!=list or len(xy)!=2 or any(type(v)!=int or not 0<=v<=20000 for v in xy):
            raise ValueError("Invalid coordinates")
    used=set()
    for g in groups:
        if (not isinstance(g,dict) or set(g)!={"name","keys"} or not curation.valid(g["name"],60)
                or type(g["keys"])!=list or len(g["keys"])<2):
            raise ValueError("Invalid group")
        for k in g["keys"]:
            if type(k)!=str or k not in coords or k in used:
                raise ValueError("Overlapping group")
            used.add(k)


def save(index,keys,stamp,revision,drawing):
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        scope=_scope(index,keys,stamp)
        _validate(drawing,keys)
        if scope["revision"]!=revision or not index.matches_disk():
            raise ValueError("Stale draft")
        index.db.execute("""INSERT INTO engineering.sheets(scope,revision,evidence,snapshot,drawing)
                            VALUES(?,?,?,?,?)""",(scope["scope"],revision+1,scope["evidence"],
                            index.stats["snapshot"],json.dumps(drawing,ensure_ascii=False)))
        return dict(revision=revision+1,stamp=stamp)


def package(index,keys,stamp,revision,group,module,preview=None,parent=""):
    """A saved layout proposes physical destinations, never approval or changed business edges."""
    from . import sandbox
    with index.db:
        index.db.execute("BEGIN IMMEDIATE" if preview is not None else "BEGIN")
        scope=_scope(index,keys,stamp)
        if (scope["revision"]!=revision or not scope["drawing"] or scope["stale"]
                or not any(g["id"]==group for g in scope["approved"])):
            raise ValueError("Save and approve this scope first")
        item=curation.approved(index,group)
        assignments=scope["drawing"].get("parts",{})
        if not set(item["keys"])<=assignments.keys():
            raise ValueError("Assign each approved function")
        parts={k:assignments[k] for k in item["keys"]}
        args=(index,item["entry"],item["keys"],module)
        prior,moves,base=None,[],""
        if parent:
            from .sync import redistribute
            if parent!=scope["parents"].get(str(group)):
                raise ValueError("Outdated parent")
            prior,moves,base=redistribute(index,parent,item,parts)
        plan=sandbox._prepare(*args,business=item,parts=parts,prior=prior)[0]
        token=fingerprint([stamp,revision,scope["scope"],scope["evidence"],plan["stamp"],base])
        if preview is None:
            return dict(plan,preview=token,moves=moves)
        if preview!=token or plan["blocked"]:
            raise ValueError("Stale or blocked plan")
        result=sandbox._create(*args,plan["stamp"],business=item,parts=parts,prior=prior)
        index.db.execute("INSERT INTO sheet_jobs VALUES(?,?,?)",(scope["scope"],revision,result["job"]))
        return result
