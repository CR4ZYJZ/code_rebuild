"""Project-local cards. Model evidence is optional, cited and kept separate from approvals."""
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from hashlib import sha256

from . import curation, insight, reasoning, precision, hybrid
from .contracts import TICKETS
from .providers import Session
from .registry import fingerprint
from .snapshot import consistent

VERSION = "knowledge/2"
# Reuse survives restarts but never crosses a ranking or vocabulary upgrade.
RANKING = fingerprint([sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                       for name in ("precision.py","reasoning.py","bilingual.py","search.py","units.py",
                                    "knowledge.py","intent.txt","glossary.txt","concepts.txt")])
TABLES = hybrid.TABLES + """
CREATE TABLE IF NOT EXISTS knowledge(id TEXT PRIMARY KEY, digest TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS knowledge_models(snapshot TEXT PRIMARY KEY, data TEXT);
CREATE TABLE IF NOT EXISTS local_answers(token TEXT PRIMARY KEY, data TEXT NOT NULL);
"""


def _authorize(index):
    if not getattr(index,"online",False) or index.stats["snapshot"]!=TICKETS["snapshot"]:
        raise ValueError("Public tickets only")


def enrich(index,stamp):
    _authorize(index)
    proposals = insight.suggest(index,stamp)
    rows = {claim["id"]:dict(claim,label=g["label"]) for g in proposals["suggestions"]
            for claim in g["claims"]}
    records = proposals["records"]
    if not rows:
        return dict(saved=0,records=records,vectorized=False)
    session = Session(index,[1])
    keys = sorted(rows)
    docs = [" ".join([rows[k]["label"],rows[k]["summary"],*rows[k]["entities"]]) for k in keys]
    vectors = session.embed("documents",docs)
    for i,k in enumerate(keys):
        rows[k]["vector"] = vectors[i] if vectors else []
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        insight.catalog(index,stamp=stamp)
        index.db.execute("INSERT OR REPLACE INTO knowledge_models VALUES(?,?)",
                         (index.stats["snapshot"],json.dumps(rows)))
    return dict(saved=len(rows),records=records+session.records,vectorized=bool(vectors))


def _models(index):
    if index.stats["snapshot"]!=TICKETS["snapshot"]:
        return {}
    row = index.db.execute("SELECT data FROM knowledge_models WHERE snapshot=?",(index.stats["snapshot"],)).fetchone()
    return json.loads(row[0]) if row else {}


def _relationship(graph,owners):
    counts = Counter()
    samples = {}
    for e in graph.calls:
        if (e["source"],e["order"]) in graph.inactive:
            continue
        pair = owners[e["source"]],owners[e["target"]]
        counts[pair]+=1
        samples.setdefault(pair,e)
    neighbors = defaultdict(list)
    for (a,b),count in counts.items():
        if a!=b:
            for key,other,side in ((a,b,"out"),(b,a,"in")):
                neighbors[key].append(dict(id=other,side=side,count=count,sample=samples[a,b]))
    return neighbors,counts


def _build(index,graph,view):
    old = dict(index.db.execute("SELECT id,digest FROM knowledge"))
    pending = []
    nodes = graph.nodes
    evidence = {k:(stamp,json.loads(raw or "[]")) for k,stamp,raw in index.db.execute(
        """SELECT u.id,u.stamp,json_extract(c.data,'$.raises') FROM units u
        JOIN registered r ON r.node=u.id JOIN contracts c ON c.serial=r.serial""")}
    groups = view["groups"]
    modules = {k:dict(label=nodes[k]["name"],kind="module",entry=nodes[k]["leader"],
                      keys=graph.members[k]) for k in graph.kind["module"]}
    for owners,cards in ((view["owner"],groups),({k:nodes[k]["module"] for k in graph.adj},modules)):
        neighbors,counts = _relationship(graph,owners)
        for key,g in cards.items():
            keys = sorted(g["keys"],key=lambda k:(k!=g["entry"],graph.priority(k)))
            writes = sorted({w for k in keys for w in nodes[k]["writes"]})
            raises = sorted({v for k in keys for v in evidence[k][1]})
            related = sorted(neighbors[key],key=lambda r:(-r["count"],r["id"]))
            titles = list(dict.fromkeys(nodes[k]["title"] for k in keys))[:3]
            card = dict(id=key,label=g["label"],kind=g["kind"],entry=g["entry"],size=len(keys),
                        version=g.get("version",0),writes=writes,raises=raises,keys=keys,
                        summary=" · ".join(t[:76] for t in titles),neighbors=related,internal=counts[key,key],
                        files=len(nodes[key]["files"]) if g["kind"]=="module" else len({nodes[k]["path"] for k in keys}))
            digest = fingerprint([VERSION,card,[evidence[k][0] for k in keys]])
            if old.pop(key,None)!=digest:
                pending.append((key,digest,json.dumps(card,ensure_ascii=False)))
    index.db.executemany("DELETE FROM knowledge WHERE id=?",[(k,) for k in old])
    index.db.executemany("INSERT OR REPLACE INTO knowledge VALUES(?,?,?)",pending)
    return len(pending)


def _book(index,stamp):
    graph,view = insight.partition(index,stamp)
    token = fingerprint([VERSION,view["stamp"],graph.stamp])
    saved = index.db.execute("SELECT value FROM metadata WHERE key='book'").fetchone()
    built = 0
    if not saved or saved[0]!=token:
        built = _build(index,graph,view)
        index.db.execute("INSERT OR REPLACE INTO metadata VALUES('book',?)",(token,))
    return graph,view,built


def _cosine(a,b):
    return sum(x*y for x,y in zip(a,b))/(math.hypot(*a)*math.hypot(*b))


def search(index,query="",scope="business",offset=0,stamp="",mode="local",selection="all",packet=None):
    if selection=="deep":
        from . import deep
        if offset<0 or mode!="local":
            raise ValueError("Offline replay only")
        return deep.search(index,query.strip(),scope,offset,stamp,packet)
    if selection not in ("all","precise","hybrid","names","summary"):
        raise ValueError("Invalid result selection")
    if scope not in ("business","module") or offset<0 or len(query)>200 or mode not in ("local","models"):
        raise ValueError("Bad knowledge search")
    query=query.strip()
    vector,records=None,[]
    if mode=="models":
        _authorize(index)
        if not query or not stamp or curation.local_query(index,query):
            raise ValueError("Enter a public question without private labels")
        insight.catalog(index,stamp=stamp)
        if not any(row["vector"] for row in _models(index).values()):
            raise ValueError("Model annotations required")
        session=Session(index,[1])
        result=session.embed("query",[query])
        records=session.records
        if result:
            vector=result[0]
    return _search(index,query,scope,offset,stamp,vector,records,selection)


@consistent
def _search(index,query,scope,offset,stamp,vector,records,selection):
    graph,view,built=_book(index,stamp)
    profiles = _models(index)
    token=None
    if query and selection!="all" and not records and vector is None:
        token=fingerprint([RANKING,VERSION,hybrid.VERSION,selection,graph.stamp,view["stamp"],query,scope,offset,profiles])
        row=index.db.execute("SELECT data FROM local_answers WHERE token=?",(token,)).fetchone()
        if row:
            return dict(json.loads(row[0]),cached=True,built=built,documents=0)
    if query and selection in ("hybrid","names","summary"):
        result=hybrid.search(index,graph,view,query,scope,profiles,vector,selection,offset)
        result.update(stamp=view["stamp"],count=index.db.execute("SELECT count(*) FROM knowledge").fetchone()[0],
                      built=built,offset=offset,cached=False,records=records,claims=len(profiles),
                      vectorized=any(p["vector"] for p in profiles.values()))
        return _cache(index,token,result)
    model_rows = defaultdict(list)
    scores = {}
    def owner(k):
        return graph.nodes[k]["module"] if scope=="module" else view["owner"][k]
    if query:
        ranked=reasoning._rank(index,graph,query,all_matches=True)
        if selection=="precise":
            ranked=precision.rank(graph,query,ranked)
        for hit in ranked:
            scores.setdefault(owner(hit["id"]),(hit["rank"],hit["id"],hit["reasons"][:4]))
    for k,p in profiles.items():
        model_rows[owner(k)].append(p)
        if not query:
            continue
        semantic = query.casefold() in " ".join([p["label"],p["summary"],*p["entities"]]).casefold()
        sim = _cosine(vector,p["vector"]) if vector and p["vector"] else 0
        if semantic or sim>.3:
            group = owner(k)
            val,match,reasons=scores.get(group,(0,k,[]))
            bonus = 4*semantic + max(0,sim)*3
            if match==k:
                scores[group] = (val+bonus,k,reasons+["模型证据 L"+str(p["line"])])
            elif bonus>val:
                scores[group] = (bonus,k,["模型证据 L"+str(p["line"])])
    total=index.db.execute("SELECT count(*) FROM knowledge").fetchone()[0]
    hits = []
    for key,raw in index.db.execute("SELECT id,data FROM knowledge ORDER BY id"):
        if (key in view["groups"])!=(scope=="business"):
            continue
        card=json.loads(raw)
        score,match,why=scores.get(key,(0,card["entry"],[]))
        if query:
            text=query.casefold()
            if text in card["label"].casefold():
                score+=12 if card["kind"]=="manual" else 4
                why=why+["名称匹配"]
            elif text in " ".join([card["summary"],*card["raises"],*card["writes"]]).casefold():
                score+=2
                why=why+["职责或影响匹配"]
            if not score:
                continue
        hits.append(dict(id=key,label=card["label"],entry=card["entry"],kind=card["kind"],match=match,
                         summary=card["summary"],size=card["size"],files=card["files"],why=why,
                         score=round(score,4),claims=len(model_rows[key])))
    hits.sort(key=lambda h:(-h["score"],h["kind"]!="manual",-h["size"],h["id"]))
    candidates=len(hits)
    if query and selection=="precise":
        hits=precision.select(hits,{h["id"]:h for h in ranked})
    result=dict(stamp=view["stamp"],count=total,built=built,offset=offset,total=len(hits),candidates=candidates,cached=False,
                hits=hits[offset:offset+15],records=records,claims=len(profiles),
                vectorized=any(p["vector"] for p in profiles.values()))
    return _cache(index,token,result)


def _cache(index,token,result):
    if token:
        index.db.execute("INSERT OR REPLACE INTO local_answers VALUES(?,?)",(token,json.dumps(result)))
        index.db.execute("DELETE FROM local_answers WHERE rowid NOT IN (SELECT rowid FROM local_answers ORDER BY rowid DESC LIMIT 128)")
    return result


@consistent
def detail(index,key,stamp,offset=0):
    if not stamp or offset<0:
        raise ValueError
    graph,view,_=_book(index,stamp)
    row=index.db.execute("SELECT data FROM knowledge WHERE id=?",(key,)).fetchone()
    if not row:
        raise KeyError(key)
    card=json.loads(row[0])
    profiles=_models(index)
    members=[]
    for k in card.pop("keys")[offset:offset+20]:
        n=graph.nodes[k]
        claim={a:b for a,b in profiles.get(k,{}).items() if a!="vector"}
        members.append(dict(id=k,line=n["line"],title=n["title"],claim=claim))
    links=card["neighbors"]
    for e in links:
        target=e["id"]
        e["label"]=view["groups"][target]["label"] if target in view["groups"] else graph.nodes[target]["name"]
    return dict(card,stamp=stamp,offset=offset,members=members)
