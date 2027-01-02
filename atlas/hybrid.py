"""Sparse function descriptions, lexical retrieval and bounded directed evidence."""
from collections import Counter,defaultdict
import json
from math import log,sqrt
from pathlib import Path
from . import bilingual,precision
from .registry import fingerprint
from .search import INTENT,tokens

WORDS=Path(__file__).with_name("phrases.txt").read_text(encoding="utf8")
VERSION=fingerprint([Path(__file__).read_text(encoding="utf8"),WORDS,
                     Path(__file__).with_name("parser.py").read_text(encoding="utf8")])
LANG={k:set(v) for k,v in INTENT.items()}
TRANSLATE={}
for row in WORDS.splitlines():
    parts=row.split()
    words={v for v in parts if v.isascii()}
    for v in words:
        TRANSLATE.setdefault(v,parts[0])
    for v in parts:
        if not v.isascii():
            LANG.setdefault(v,set()).update(words)

TABLES="""
CREATE TABLE IF NOT EXISTS descriptions(id TEXT PRIMARY KEY, stamp TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS description_terms(term TEXT, id TEXT, weight INTEGER,
    PRIMARY KEY(term,id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_description ON description_terms(id);
"""


def terms(text):
    result=tokens(text)
    if not text.isascii():
        result.update(bilingual.expand(text,LANG))
    for word in list(result):
        if word.endswith("s") and len(word)>4:
            result.add(word[:-1])
    return result


def document(node,contract):
    """Describe only explicit local evidence. Line references stay with each description."""
    name=node["name"]
    verbs=list(dict.fromkeys(TRANSLATE[w] for w in name.lower().split("_") if w in TRANSLATE))
    doc=(contract.get("meaning") or node["doc"]).strip()
    lines=[node["line"]]
    parts=[node["qual"]+("（"+"、".join(verbs)+"）" if verbs else "")]
    if doc:
        parts.append(doc.splitlines()[0][:144])
    calls={}
    for c in node["calls"]:
        if not c.get("inactive"):
            calls.setdefault(c["expression"][:80],(c["line"],c["condition"]))
    for call,(n,guard) in list(calls.items())[:4]:
        condition=("在 "+guard[:100]+" 时" if guard else "")
        parts.append(condition+"调用 "+call+"（L"+str(n)+"）")
        lines.append(n)
    for field,label in (("writes","写入"),("raises","抛出")):
        if contract.get(field):
            parts.append(label+"、".join(contract[field][:3])[:110])
    text="。".join(parts)+"。"
    fields={}
    for s,weight in ((node["path"][:-3],2),(" ".join(node["terms"])[:4000],3),
                     (doc,4),(text,5),(" ".join(calls)[:2500],6),
                     (node["qual"],8),(name,12)):
        for term in terms(s):
            if len(term)<=80:
                fields[term]=weight
    # Identifier particles may convey an action even when absent from prose tokens.
    for word in name.lower().split("_"):
        if word in TRANSLATE:
            fields[word]=12
    fields["="+name.casefold()]=15
    fields["="+node["qual"].casefold()]=15
    return dict(description=text,lines=sorted(set(lines)),name=name,qual=node["qual"]),fields


def build(index,stamp):
    db=index.db
    marker=fingerprint([VERSION,stamp])
    last=db.execute("SELECT value FROM metadata WHERE key='descriptions'").fetchone()
    if last and last[0]==marker:
        return 0
    version=db.execute("SELECT value FROM metadata WHERE key='describer'").fetchone()
    if not version or version[0]!=VERSION:
        db.execute("DELETE FROM descriptions")
        db.execute("DELETE FROM description_terms")
    db.execute("DELETE FROM description_terms WHERE id IN (SELECT id FROM descriptions EXCEPT SELECT id FROM units)")
    db.execute("DELETE FROM descriptions WHERE id NOT IN (SELECT id FROM units)")
    pending=db.execute("""SELECT u.id,u.stamp FROM units u LEFT JOIN descriptions d ON d.id=u.id
                          WHERE d.id IS NULL OR d.stamp!=u.stamp ORDER BY u.id""").fetchall()
    for pos,(key,digest) in enumerate(pending):
        if pos%250==0:
            index.progress("describe",pos)
        node=index.node(key)
        row,fields=document(node,node["contract"])
        db.execute("INSERT OR REPLACE INTO descriptions VALUES(?,?,?)",(key,digest,json.dumps(row,ensure_ascii=False)))
        db.execute("DELETE FROM description_terms WHERE id=?",(key,))
        db.executemany("INSERT INTO description_terms VALUES(?,?,?)",((w,key,n) for w,n in fields.items()))
    db.executemany("INSERT OR REPLACE INTO metadata VALUES(?,?)",[("descriptions",marker),("describer",VERSION)])
    return len(pending)


def topics(query):
    groups=bilingual.expand(query,LANG)
    for label in list(groups):
        if len(label)>2 and label.endswith("表") and label[:-1] in LANG and "table" not in groups[label]:
            groups.setdefault("表",{"table","tables"})
    # Merge equivalent translations before adding literal Chinese search terms.
    result={}
    for name,options in groups.items():
        result.setdefault(frozenset(options),name)
    coords={name:set(options) for options,name in result.items()}
    for name,options in groups.items():
        coords[result[frozenset(options)]].add(name)
    remaining=query
    for label in groups:
        remaining=remaining.replace(label,' ')
    for word in sorted(tokens(remaining)):
        if len(coords)>=24:
            break
        if not any(word in values for values in coords.values()):
            coords.setdefault(word,{word})
    return coords


def candidates(index,graph,query,lexical=False):
    """Weighted sparse query coordinates, max one vote per concept per function."""
    coords=topics(query)
    if lexical:
        coords={w:{w} for w in tokens(query)}
    synonyms=defaultdict(list)
    for t,options in coords.items():
        for w in options:
            synonyms[w].append(t)
    hits=defaultdict(dict)
    db=index.db
    if synonyms:
        sql="SELECT term,id,weight FROM description_terms WHERE term IN ("+",".join("?"*len(synonyms))+")"
        for w,k,n in db.execute(sql,list(synonyms)):
            if lexical and n<12:
                continue
            for t in synonyms[w]:
                if n>hits[k].get(t,(0,""))[0]:
                    hits[k][t]=(n,w)
    for k, in db.execute("SELECT id FROM description_terms WHERE term=?",("="+query.casefold(),)):
        hits[k][query]=(40,query)
    df=Counter(t for match in hits.values() for t in match)
    weights={t:1+log((len(graph.adj)+1)/(num+1)) for t,num in df.items()}
    return hits,weights


def ranked(index,graph,view,query,profiles,vector,mode,allowed=None):
    hits,idf=candidates(index,graph,query,mode=="names")
    scores={}
    semantic={}
    norm=sqrt(sum(w*w for w in idf.values())) or 1
    for key,row in hits.items():
        if allowed is not None and key not in allowed:
            continue
        name=key.split("::",1)[1]
        direct={t for t,(w,_) in row.items() if w>=12}
        n=len(terms(name.split(".")[-1]))
        exact=any(w==40 for w,_ in row.values())
        # Cosine over the matched query concepts, not a dense neural embedding.
        dot=sum(idf[t]*row[t][0] for t in sorted(row))
        cosine=dot/(norm*sqrt(sum(w*w for w,_ in row.values())))
        semantic[key]=round(cosine,4)
        val=dot*(1+.12*cosine) if mode!="names" else dot
        val*=1+.22*(len(row)-1)
        # A complete verb/object match in an actual call outweighs an isolated generic verb.
        if not direct and len(row)>1 and len(row)==len(idf) and min(w for w,_ in row.values())>=6:
            val*=2.0
        if mode=="hybrid" and direct and any(s in query for s in ("流程","过程","链路","步骤")):
            val*=1+.08*min(6,len(graph.adj[key]))
        if direct:
            val*=1+.64*min(len(direct),n)/max(n,1)+.32*(len(direct)-1)
            if "." in name and any(w==8 for w,_ in row.values()):
                val*=1.23
            if len(terms(name.split(".")[-1]))==1 and name.split(".")[-1].lower() in tokens(query):
                val*=1.25
            if "." not in name and not name.startswith("_") and "." not in query:
                val*=1.7 if name.casefold() in tokens(query) else 1.42
            if any(part.startswith("_") or part.lower().endswith("mixin") for part in name.split(".")):
                val*=.72
            if mode=="hybrid":
                # Bounded tie breaker for public entry points reused by callers.
                val*=1+.05*min(4,log(1+sum(1 for e in graph.sites[key]
                                         if e["target"]==key and (e["source"],e["order"]) not in graph.inactive)))
            if "." in name:
                val/=1+.04*len(terms(name.rsplit(".",1)[0]))
        if exact:
            val+=1000
        if ".<locals>." in name:
            val*=.66
        scores[key]=val
    notes={}
    if mode!="names":
        for k,group in view["groups"].items():
            if group["kind"]=="manual" and (query.casefold() in group["label"].casefold()
                    or group["label"].casefold() in query.casefold()):
                entry=group["entry"]
                scores[entry]=scores.get(entry,0)+500
                notes[entry]="人工校正"
        for key,p in profiles.items():
            if key not in graph.adj:
                continue
            text=" ".join([p["label"],p["summary"],*p["entities"]])
            sim=0
            if vector and len(vector)==len(p["vector"]):
                v=p["vector"]
                norm=sqrt(sum(a*a for a in v)*sum(a*a for a in vector))
                sim=sum(a*b for a,b in zip(v,vector))/norm if norm else 0
            matching=query.casefold() in text.casefold()
            if sim>.3 or matching:
                scores[key]=scores.get(key,0)+max(0,sim)*38+30*matching
                notes[key]="模型摘要 L"+str(p["line"])
    if allowed is not None:
        scores={k:v for k,v in scores.items() if k in allowed}
    pool=sorted(scores,key=lambda k:(-scores[k],k))[:160]
    for key in pool:
        row=hits[key]
        best,path=0,[]
        if mode=="hybrid" and row and len(row)<len(idf):
            for k,edges in precision._downstream(graph,key):
                gain=sum(idf[t]*hits[k][t][0] for t in sorted(hits.get(k,{}).keys()-row.keys())
                         if hits[k][t][0]>=8)/(1+len(edges))
                if gain>best:
                    best,path=gain,edges
        value=scores[key]+min(scores[key]*.18,best)
        reasons=[]
        if key in notes:
            reasons.append(notes[key])
        for t,(weight,word) in sorted(row.items(),key=lambda item:(-item[1][0],item[0])):
            kind="名称" if weight>=8 else "摘要" if weight>=4 else "函数体" if weight==3 else "路径"
            reasons.append(kind+" · "+t+(" → "+word if t!=word else ""))
        if path:
            reasons.insert(0,str(len(path))+" 跳佐证 · "+path[-1]["target"].split("::")[-1])
        yield key,round(value,4),reasons,path,sorted(row),len(scores),semantic.get(key,0)


def search(index,graph,view,query,scope,profiles,vector,mode,offset):
    documents=build(index,graph.stamp)
    db=index.db
    selected={}
    pool=0
    for key,score,why,path,labels,pool,similarity in ranked(index,graph,view,query,profiles,vector,mode):
        owner=graph.nodes[key]["module"] if scope=="module" else view["owner"][key]
        if owner in selected and selected[owner]["score"]>=score:
            continue
        selected[owner]=dict(id=owner,match=key,score=score,why=why[:5],support=path,terms=labels,similarity=similarity)
    rows=sorted(selected.values(),key=lambda row:(-row["score"],row["match"]))
    page=rows[offset:offset+15]
    for row in page:
        card=json.loads(db.execute("SELECT data FROM knowledge WHERE id=?",(row["id"],)).fetchone()[0])
        row.update({k:card[k] for k in ("label","entry","kind","size","summary","files")})
        row["claims"]=sum(k in profiles for k in card["keys"])
        info=json.loads(db.execute("SELECT data FROM descriptions WHERE id=?",(row["match"],)).fetchone()[0])
        row.update(description=info["description"],lines=info["lines"])
    return dict(total=len(rows),hits=page,candidates=pool,documents=documents,limited=pool>160)
