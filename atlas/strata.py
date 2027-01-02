"""Incremental semantic cards over two independent views of the same source."""
from collections import Counter,defaultdict
from hashlib import sha256
import json
from pathlib import Path

from . import curation,deep,hybrid,insight,knowledge
from .registry import fingerprint
from .snapshot import consistent

VERSION=fingerprint([Path(__file__).read_text(encoding="utf8"),hybrid.VERSION,knowledge.RANKING])
KINDS=("project","module","file","business","function")
TABLES="""
CREATE TABLE IF NOT EXISTS layers(
    id TEXT PRIMARY KEY, kind TEXT, parent TEXT, business TEXT, size INTEGER,
    label TEXT, stamp TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS layer_children ON layers(parent,kind,size DESC,label,id);
CREATE INDEX IF NOT EXISTS layer_members ON layers(business,kind,size DESC,label,id);
CREATE TABLE IF NOT EXISTS layer_terms(
    term TEXT, id TEXT, weight INTEGER, PRIMARY KEY(term,id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS layer_reverse ON layer_terms(id);
"""
# The optional replay data contains no relevance labels. Validate the bytes before parsing.
ARCHIVE=Path(__file__).resolve().parents[1]/"evidence"/"deep-20270102T013300Z"
PACKETS={
    "40e834080cc5247ebc67b068a548b1e5dbd831f8264d3d010f400e85e62c4baa":
        ("tickets","ec8fc14107869815b38779e1b5c1184f5b45b7e5906447dd1e4da2f30d716e5e"),
    "3bb76e8f4545f216f8b72fd25826ff83464c7f6a71b83d4de29088b0439ff1fe":
        ("django","468139bcb8efe9adebf3188b24b1d76751d3fa25470cf9ed4f689a638e7da70b"),
    "bee803a56917618dc294530efbe309cb37fc227d2f972fb3c603adc1e060e2c5":
        ("pandas","67b7456c71ff59a8a03698902eee376c765600f736275c406384d57482191885"),
    "257682c2495ac49a0243fb9cbe2c87faf45afc9726552cd77d20ccbdef84619b":
        ("plot","f930022b9297395d5e974baf68d8c0371144445e77c24affb0caa9d9917f9329"),
}


def packet(index,replay):
    if type(replay)!=bool:
        raise ValueError("Expected a boolean replay setting")
    match=PACKETS.get(index.stats["snapshot"]) if replay else None
    if not match:
        return None,""
    name,digest=match
    path=ARCHIVE/(name+".json")
    if not path.is_file():
        return None,"missing"
    raw=path.read_bytes()
    if sha256(raw).hexdigest()!=digest:
        return None,"damaged"
    data=json.loads(raw)
    deep.validate(index,data)
    return data,digest


def _topics(counts,n=6):
    return [t for t,_ in sorted(counts.items(),key=lambda pair:(-pair[1],pair[0]))[:n]]


def _structure(index,graph,view):
    """Keep files without functions. File IDs deliberately use a separate namespace."""
    root="project"
    files={}
    groups={root:("project","",index.stats["project"],graph.kind["function"],"","source")}
    for mid in graph.kind["module"]:
        n=graph.nodes[mid]
        groups[mid]=("module",root,n["name"],graph.members[mid],n["leader"],"source")
        for path in n["files"]:
            fid="file/"+path
            files[path]=fid
            groups[fid]=("file",mid,path,[],"","source")
    for k in graph.adj:
        groups[files[graph.nodes[k]["path"]]][3].append(k)
    for gid,g in view["groups"].items():
        groups[gid]=("business",root,g["label"],g["keys"],g["entry"],g["kind"])
    return files,groups


def _build(index,graph,view,summaries):
    db=index.db
    old=dict(db.execute("SELECT id,stamp FROM layers"))
    built=dict.fromkeys(KINDS,0)
    files,groups=_structure(index,graph,view)
    active=[e for e in graph.calls if (e["source"],e["order"]) not in graph.inactive]
    outgoing=defaultdict(list)
    incoming=defaultdict(list)
    for e in active:
        outgoing[e["source"]].append(e)
        incoming[e["target"]].append(e)
    # Reuse the same source, import, module constant and binding evidence as human reviews.
    units=curation.evidence(index,graph,graph.kind["function"])
    contents=dict(db.execute("SELECT path,hash FROM files"))
    changes=[]
    words=[]
    roots=defaultdict(Counter)
    refs={}
    raw={}
    for key,word,weight in db.execute("""SELECT id,term,weight FROM description_terms
        WHERE weight>=4 AND length(term)>1 AND substr(term,1,1)!='=' ORDER BY id"""):
        if word not in {"self","cls","none","true","false","return","init","get","调用","写入","抛出"}:
            raw.setdefault(key,{})[word]=weight

    def save(data,digest,terms):
        key=data["id"]
        refs[key]=digest
        if old.pop(key,None)==digest:
            return
        built[data["kind"]]+=1
        changes.append((key,data["kind"],data["parent"],data.get("business",""),data["size"],
                        data["label"],digest,json.dumps(data,ensure_ascii=False)))
        words.extend((w,key,n) for w,n in terms.items() if len(w)<=80)

    for pos,key in enumerate(graph.adj):
        if pos%500==0:
            index.progress("layers",pos)
        n=graph.nodes[key]
        gid=view["owner"][key]
        business=view["groups"][gid]
        fid=files[n["path"]]
        model=summaries.get(key,"")
        count=Counter(raw.pop(key,{}))
        extra={w:7 for w in hybrid.terms(model)}
        if business["kind"]=="manual":
            extra.update({w:14 if business["entry"]==key else 9 for w in hybrid.terms(business["label"])})
        count.update(extra)
        for term in _topics(count,10):
            for owner in ("project",n["module"],fid,gid):
                roots[owner][term]+=count[term]
        # Include bindings, caller sites and direct callee content even for unchanged callers.
        digest=fingerprint([VERSION,units[key],incoming[key],outgoing[key],
                            [units[e["target"]] for e in outgoing[key]],n["module"],gid,
                            business["label"],business["kind"],business["entry"]==key,model])
        if old.get(key)==digest:
            refs[key]=old.pop(key)
            continue
        row=db.execute("SELECT data FROM descriptions WHERE id=?",(key,)).fetchone()
        desc=json.loads(row[0])
        save(dict(id=key,kind="function",parent=fid,business=gid,module=n["module"],size=1,
                  label=n["name"],entry=key,title=n["title"],path=n["path"],line=n["line"],
                  summary=desc["description"],lines=desc["lines"],topics=_topics(count),
                  basis=business["kind"],model=model,incoming=len(incoming[key]),internal=0,
                  outgoing=len(outgoing[key]),writes=n["writes"][:8],unresolved=n["unresolved"]),digest,extra)

    for gid,(kind,parent,label,keys,leader,basis) in groups.items():
        keys=sorted(keys)
        entry=leader or (min(keys,key=graph.priority) if keys else "")
        metadata=[]
        if kind=="file":
            metadata=contents[label]
        if kind=="module":
            metadata=[(p,contents[p]) for p in graph.nodes[gid]["files"]]
        if kind=="project":
            metadata=[graph.snapshot,graph.warnings]
        digest=fingerprint([VERSION,kind,parent,label,entry,basis,metadata,[(k,refs[k]) for k in keys]])
        if old.pop(gid,None)==digest:
            continue
        members=set(keys)
        inside=sum(e["target"] in members for k in keys for e in outgoing[k])
        first=[entry]+[k for k in sorted(keys,key=graph.priority) if k!=entry] if entry else []
        titles=list(dict.fromkeys(graph.nodes[k]["title"] for k in first))[:3]
        topics=_topics(roots[gid],10)
        terms={t:3 for t in topics}
        terms.update({t:10 for t in hybrid.terms(label)})
        save(dict(id=gid,kind=kind,parent=parent,size=len(keys),label=label,basis=basis,
                  entry=entry,topics=topics,summary=" · ".join(t[:80] for t in titles) or "无索引函数",
                  lines=[dict(id=k,path=graph.nodes[k]["path"],line=graph.nodes[k]["line"]) for k in first[:3]],
                  incoming=sum(len(incoming[k]) for k in keys)-inside,internal=inside,
                  outgoing=sum(len(outgoing[k]) for k in keys)-inside,
                  unresolved=sum(graph.nodes[k]["unresolved"] for k in keys),
                  writes=sorted({w for k in keys for w in graph.nodes[k]["writes"]})[:8],
                  models=sum(k in summaries for k in keys)),digest,terms)
    db.executemany("DELETE FROM layer_terms WHERE id=?",[(k,) for k in old]+[(r[0],) for r in changes])
    db.executemany("DELETE FROM layers WHERE id=?",[(k,) for k in old])
    db.executemany("INSERT OR REPLACE INTO layers VALUES(?,?,?,?,?,?,?,?)",changes)
    db.executemany("INSERT INTO layer_terms VALUES(?,?,?)",words)
    return built,len(old)


def context(index,replay=False,stamp=""):
    if getattr(index,"_architecture",None) is None:
        index.progress("graph",index.stats["nodes"])
    graph,view=insight.partition(index)
    evidence,signature=packet(index,replay)
    key=fingerprint([VERSION,graph.stamp,view["stamp"],index.stats["project"],signature])
    if stamp and stamp!=key:
        raise ValueError("Stale semantic layers")
    marker=index.db.execute("SELECT value FROM metadata WHERE key='strata'").fetchone()
    summaries=evidence["summaries"] if evidence else {}
    documents=deleted=0
    built=dict.fromkeys(KINDS,0)
    counts=dict.fromkeys(KINDS,0)
    if not marker or marker[0]!=key:
        documents=hybrid.build(index,graph.stamp)
        built,deleted=_build(index,graph,view,summaries)
        index.db.execute("INSERT OR REPLACE INTO metadata VALUES('strata',?)",(key,))
    counts.update(dict(index.db.execute("SELECT kind,count(*) FROM layers GROUP BY kind")))
    saved=sum(built.values())
    report=dict(stamp=key,snapshot=graph.snapshot,review=view["stamp"],pending=view["pending"],
                counts=counts,built=saved,rebuilt=built,reused=sum(counts.values())-saved,
                deleted=deleted,documents=documents,model=len(summaries),archive=signature,
                questions=len(evidence["questions"]) if evidence else 0,warnings=len(graph.warnings))
    return report,graph,view,evidence


@consistent
def prepare(index,replay=False):
    return context(index,replay)[0]


def card(index,key):
    row=index.db.execute("SELECT data FROM layers WHERE id=?",(key,)).fetchone()
    if not row:
        raise KeyError(key)
    return json.loads(row[0])


def scoped(current):
    kind=current["kind"]
    if kind=="project":
        return "kind='function'",[]
    if kind=="module":
        return "parent IN (SELECT id FROM layers WHERE parent=?)",[current["id"]]
    return {"file":"parent","business":"business","function":"id"}[kind]+"=?",[current["id"]]


@consistent
def browse(index,key="project",facet="module",query="",offset=0,limit=36,replay=False,stamp=""):
    if (facet not in ("module","business") or type(offset)!=int or type(limit)!=int
            or not 0<=offset<=10000000 or not 1<=limit<=80 or len(query)>200):
        raise ValueError("Bad layer scope")
    stats,graph,view,_=context(index,replay,stamp)
    current=card(index,key)
    trail=[current]
    while trail[0]["parent"]:
        trail.insert(0,card(index,trail[0]["parent"]))
    query=query.strip()
    if query:
        clause,params=scoped(current)
        hits,_=hybrid.candidates(index,graph,query)
        score={k:sum(w for w,_ in row.values())*(1+len(row)) for k,row in hits.items()}
        terms=sorted(hybrid.terms(query))[:128]
        if terms:
            sql="SELECT id,sum(weight) FROM layer_terms WHERE term IN ("+",".join("?"*len(terms))+") GROUP BY id"
            for uid,value in index.db.execute(sql,terms):
                score[uid]=score.get(uid,0)+value*2
        for group in view["groups"].values():
            if group["kind"]=="manual" and query.casefold() in group["label"].casefold():
                score[group["entry"]]=score.get(group["entry"],0)+1000
        valid=(r[0] for r in index.db.execute("SELECT id FROM layers WHERE "+clause,params))
        q=query.casefold()
        def priority(k):
            node=graph.nodes[k]
            exact=q in (node["name"].casefold(),node["title"].casefold())
            return (k.casefold()!=q,not exact,-score.get(k,0),graph.priority(k))
        keys=sorted((k for k in valid if k in score or q in k.casefold()
                     or q==graph.nodes[k]["title"].casefold()),key=priority)
        total=len(keys)
        items=[card(index,k) for k in keys[offset:offset+limit]]
    else:
        column="business" if current["kind"]=="business" else "parent"
        kind={"project":facet,"module":"file"}.get(current["kind"],"function")
        where=" FROM layers WHERE "+column+"=? AND kind=?"
        total=index.db.execute("SELECT count(*)"+where,(key,kind)).fetchone()[0]
        sql="SELECT data"+where+" ORDER BY size DESC,label,id LIMIT ? OFFSET ?"
        items=[json.loads(r[0]) for r in index.db.execute(sql,(key,kind,limit,offset))]
    return dict(current=current,trail=trail,items=items,total=total,offset=offset,stamp=stats["stamp"])
