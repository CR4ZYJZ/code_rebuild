"""Project-local query evidence over named functions and actual directed call sites."""
from collections import Counter
from math import log
from . import bilingual
from .search import INTENT,tokens


def _topics(query):
    words=bilingual.expand(query,INTENT)
    # A compound may hide a more specific verb, e.g. send + mail.
    for word in list(words):
        for split in range(2,len(word)-1):
            prefix,suffix=word[:split],word[split:]
            if prefix in INTENT and suffix in INTENT:
                del words[word]
                words.update({prefix:INTENT[prefix],suffix:INTENT[suffix]})
                break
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
        # Paths supply weaker context than a class or function name.
        folder=tokens(graph.nodes[key]["path"][:-3])
        context={t for t in df.keys()-direct if any(
            v in folder or (len(v)>2 and v+"s" in folder) for v in topics[t])}
        if context:
            h["reasons"].insert(0,"文件路径 · "+" / ".join(sorted(context)))
        public=not h["name"].startswith("_") and h["qual"]==h["name"]
        bonus=1.25 if direct and public and "." not in query else 0
        h["rank"]+=round(1.6*sum(weights[t] for t in sorted(direct))+gain+bonus+
                         sum(weights[t] for t in sorted(context)),4)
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
