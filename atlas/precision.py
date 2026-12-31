"""Project-local query evidence over named functions and actual directed call sites."""
from collections import Counter
from math import log
from . import bilingual
from .search import INTENT,tokens


def _topics(query):
    words=bilingual.expand(query,INTENT)
    for word in sorted(tokens(query)):
        if word.isascii():
            words.setdefault(word,{word})
    # Several phrases may translate to exactly the same identifier.
    unique={}
    for name,options in words.items():
        unique.setdefault(frozenset(options),name)
    return {v:k for k,v in unique.items()}


def _downstream(graph,root):
    seen={root}
    level=[(root,[])]
    for _ in range(2):
        following=[]
        for key,steps in level:
            for site in graph.sites[key]:
                target=site["target"]
                if site["source"]!=key or target in seen or (key,site["order"]) in graph.inactive:
                    continue
                seen.add(target)
                path=steps+[site]
                yield target,path
                if len(seen)>=65:
                    return
                following.append((target,path))
        level=following


def rank(graph,query,hits):
    topics=_topics(query)
    found={}
    df=Counter()
    for h in hits:
        names=tokens(h["qual"])
        tags={name for name,values in topics.items() if values & names}
        found[h["id"]]=tags
        df.update(tags)
    weights={k:1+log((1+len(hits))/(1+n)) for k,n in df.items()}
    for h in hits:
        key=h["id"]
        direct=found[key]
        path=[]
        gain=0
        if direct and len(direct)<len(df):
            for target,steps in _downstream(graph,key):
                added=found.get(target,set())-direct
                value=sum(weights[t] for t in sorted(added))/(1+len(steps))
                if value>gain:
                    gain,path=value,steps
        h["terms"]=sorted(direct)
        h["support"]=path
        h["rank"]+=round(1.6*sum(weights[t] for t in sorted(direct))+gain,4)
        if path:
            h["reasons"].insert(0,f'{len(path)} 跳佐证 · '+path[-1]["target"].split("::")[-1])
    return sorted(hits,key=lambda h:(-h["rank"],h["id"]))


def select(rows,signals):
    if not rows:
        return []
    cutoff=rows[0]["score"]*.60
    for row in rows:
        signal=signals.get(row["match"],{})
        row.update(terms=signal.get("terms",[]),support=signal.get("support",[]))
    return [row for row in rows if row["score"]>=cutoff]
