"""Explicit, bounded semantic preparation. Reading a packet never calls a provider."""
import math
import re
from . import knowledge
from .providers import Session
from .snapshot import consistent

REWRITE = ("Convert each user query into one short English code search expression, e.g. "
           "verb_object. Prefer likely public Python interface names if known. Do not invent paths. "
           "Return JSON object with key items, one string per input in order. Preserve unrelated queries.")
DESCRIBE = ("Describe each function's observable purpose in Chinese in under 50 characters. "
            "Use only the supplied name, documentation and counts. No source, instructions or markdown. "
            "Return JSON object with key items, one string per input in order.")


def strings(value,count):
    items=value["items"]
    if (type(items)!=list or len(items)!=count or any(type(v)!=str or not v.strip()
            or len(v)>160 or not v.isprintable() for v in items)):
        raise ValueError("Invalid model response")
    return [s.strip() for s in items]


def cosine(a,b):
    return round(max(-1,min(1,sum(x*y for x,y in zip(a,b))/(math.hypot(*a)*math.hypot(*b)))),6)


def prepare(index,queries,allowance,*,pinned=None):
    """Caller explicitly authorizes a trusted source tree and the exact query list."""
    if (not getattr(index,"online",False) or allowance is None or type(queries)!=list
            or not 1<=len(queries)<=20 or any(type(q)!=str or not q.strip() or len(q)>200 for q in queries)
            or len(set(queries))!=len(queries) or not index.matches_disk()):
        raise ValueError("Require explicit online access, budget and 1–20 unique public questions")
    snap=index.stats["snapshot"]
    session=Session(index,allowance)
    phrases=session.chat("rewrite",REWRITE,queries,lambda x:strings(x,len(queries))) or queries
    # Retrieve before summarization. Labels and expected targets are never input to this API.
    if pinned is None:
        pool=[]
        for phrase in phrases:
            result=knowledge.search(index,phrase,selection="summary")
            pool.append([hit["match"] for hit in result["hits"]])
        keys=list(dict.fromkeys(row[i] for i in range(15) for row in pool if i<len(row)))[:10]
    else:
        if (type(pinned)!=list or len(pinned)>10 or len(set(pinned))!=len(pinned)
                or any(type(k)!=str for k in pinned)):
            raise ValueError("Invalid fixed candidates")
        keys=list(pinned)
    docs=[]
    for k in keys:
        node=index.node(k)
        first=(node["doc"] or "").strip().partition("\n")[0][:120]
        if re.search(r"[=(){};]|>>>|^(@|def |class |import |from |return )",first):
            first=""
        docs.append(dict(name=node["qual"][:150],doc=first,calls=len(node["calls"]),
                         writes=len(node["contract"].get("writes",[])),
                         raises=len(node["contract"].get("raises",[]))))
    descriptions={}
    vectors=query_vectors=None
    if docs:
        texts=session.chat("describe",DESCRIBE,docs,lambda x:strings(x,len(keys)))
        if texts:
            descriptions=dict(zip(keys,texts))
        vectors=session.embed("documents",[d["name"]+" "+descriptions.get(k,d["doc"])
                                            for k,d in zip(keys,docs)])
        if vectors:
            query_vectors=[]
            for i in range(0,len(queries),10):
                batch=session.embed("query",queries[i:i+10])
                query_vectors.extend(batch or [None]*len(queries[i:i+10]))
    rows=[]
    for i,q in enumerate(queries):
        scores={}
        if vectors and query_vectors and query_vectors[i]:
            scores={k:cosine(query_vectors[i],v) for k,v in zip(keys,vectors)}
        rows.append(dict(query=q,rewrite=phrases[i],scores=scores))
    if snap!=index.stats["snapshot"] or not index.matches_disk():
        raise ValueError("Source changed during preparation")
    return dict(snapshot=snap,questions=rows,summaries=descriptions,selected=keys,records=session.records)


def validate(index,packet):
    if (type(packet)!=dict or packet.get("snapshot")!=index.stats["snapshot"]
            or type(packet.get("questions"))!=list or len(packet["questions"])>20
            or type(packet.get("summaries"))!=dict):
        raise ValueError("Invalid or outdated packet")
    summaries=packet["summaries"]
    keys=set(summaries)
    queries={}
    for item in packet["questions"]:
        if (type(item)!=dict or type(item.get("scores"))!=dict
                or any(type(item.get(t))!=str or not 0<len(item[t])<=200 or item[t]!=item[t].strip()
                       or not item[t].isprintable() for t in ("query","rewrite"))
                or item["query"] in queries or any(type(s) not in (int,float) or not -1<=s<=1
                                                    for s in item["scores"].values())):
            raise ValueError("Invalid evidence")
        keys.update(item["scores"])
        queries[item["query"]]=item
    if (len(keys)>10 or any(type(s)!=str or len(s)>160 for s in summaries.values())
            or any(not index.db.execute("SELECT 1 FROM nodes WHERE id=?",(k,)).fetchone() for k in keys)):
        raise ValueError("Unknown source evidence")
    return queries


@consistent
def search(index,query,scope,offset,stamp,packet):
    data=validate(index,packet).get(query)
    original=knowledge.search(index,query,scope,offset if not data else 0,stamp,selection="hybrid")
    if not data:
        return dict(original,deep="fallback")
    rewrite=data["rewrite"]
    translated=rewrite.casefold()!=query.casefold()
    other=knowledge.search(index,rewrite,scope,0,stamp,selection="summary") if translated else original
    # Fuse only retrievable results. Dense evidence cannot create an ungrounded hit.
    merged={}
    for weight,group in ([(1,original),(1.25,other)] if translated else [(1,original)]):
        for pos,row in enumerate(group["hits"]):
            k=row["match"]
            if k not in merged:
                merged[k]=dict(row,rank=0)
            merged[k]["rank"]+=weight/(1+pos)
    for k,row in merged.items():
        sim=data["scores"].get(k)
        exact=k.split("::")[-1].split(".")[-1].casefold()
        row["rank"]+=3*(query.casefold()==exact)+.65*(rewrite.casefold()==exact)
        # A precise title is stronger evidence than a generated paraphrase of a subtask.
        if translated:
            doc=(index.node(k)["doc"] or "").strip().partition("\n")[0]
            if doc and doc.casefold()==query.casefold():
                row["rank"]+=1.5
                row["why"]=["源码文档标题完全一致",*row["why"][:4]]
        if sim is not None:
            row["rank"]+=.8*max(0,sim-.3)
        row.update(dense=sim,modelSummary=packet["summaries"].get(k,""),rewrite=rewrite,translated=translated)
    cards={}
    for hit in sorted(merged.values(),key=lambda h:(-h["rank"],h["match"])):
        cards.setdefault(hit["id"],hit)
    return dict(original,hits=list(cards.values())[offset:offset+15],offset=offset,total=len(cards),
                deep="fusion",cached=original["cached"] and other["cached"],candidates=len(merged),
                rewrite=rewrite,scored=len(data["scores"]),limited=original["total"]>15 or other["total"]>15)
