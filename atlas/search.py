"""Offline lexical retrieval with sparse bilingual concept vectors."""
import json
import math
import re
from collections import defaultdict, deque
from pathlib import Path
from .snapshot import consistent
from . import bilingual

GROUPS = [line.split() for line in Path(__file__).with_name("concepts.txt").read_text(
    encoding="utf8").splitlines() if line.strip()]
LEXICON=bilingual.lexicon(GROUPS)
INTENT=bilingual.lexicon([*GROUPS, *(line.split() for line in
    Path(__file__).with_name("intent.txt").read_text(encoding="utf8").splitlines())])


def tokens(text):
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Z])([A-Z][a-z])", r"\1 \2", text)
    result = set(re.findall(r"[a-z0-9]+", text.lower()))
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        result.update(run[i:i + 2] for i in range(len(run) - 1))
    return result - {"流程", "如何", "什么", "the", "for", "and", "from", "is", "to", "a", "of"}


def concepts(text, words):
    return {i for i, group in enumerate(GROUPS) if any(
        value in words or (not value.isascii() and value in text) for value in group)}


class Catalog:
    """Consult persisted postings. Materialize features for matching functions only."""
    def __init__(self, index):
        self.snapshot = index.stats["snapshot"]
        self.db = index.db

    def candidates(self, query, words, topics):
        terms = ["n"+query.lower(), *("n"+v for v in identifiers(query)),
                 *("w"+w for w in words), *("c"+str(i) for i in topics)]
        rows = self.db.execute("""SELECT id,data FROM units WHERE id IN
            (SELECT node FROM postings WHERE term IN (SELECT value FROM json_each(?)))""",
                               (json.dumps(terms),))
        for key, data in rows:
            name,qual,primary,doc,groups,line,codes,meanings = json.loads(data)
            yield (key,name,qual,set(primary),set(doc),set(groups),line,codes,
                   {int(i):v for i,v in meanings.items()})


def identifiers(query):
    # A full qualified name or phrase outranks a single common verb inside it.
    chunks = re.findall(r"[a-z_][a-z_0-9.]*(?:[ \t]+[a-z0-9_]+)*",query.lower())
    identifiers = set(re.findall(r"[a-z_][a-z_0-9]*(?:\.[a-z_][a-z_0-9]*)*",query.lower()))
    return identifiers | {re.sub(r"[ \t]+","_",chunk.strip(".")) for chunk in chunks}


@consistent
def search(index, query, mode="hybrid", k=8):
    if mode not in ("keyword", "hybrid", "graph","bilingual","intent") or not 1 <= k <= 50:
        raise ValueError("Invalid retrieval settings")
    return _ranked(index,query,mode,k)


def _ranked(index,query,mode,k):
    query = query.strip()
    if not query:
        return []
    if getattr(getattr(index, "catalog", None), "snapshot", None) != index.stats["snapshot"]:
        index.catalog = Catalog(index)
    catalog = index.catalog
    words = tokens(query)
    topics = concepts(query, words) if mode != "keyword" else set()
    hits = {}
    labels_by_id = {}
    names = identifiers(query)

    def hit(key, score, reasons, evidence=(), trace=None):
        if key not in labels_by_id:
            n = index.node(key)
            labels_by_id[key] = n["name"], n["qual"], n["line"]
        name,qual,line = labels_by_id[key]
        hits[key] = dict(id=key, name=name, qual=qual, line=line, score=round(score, 5),
                         reasons=reasons, evidence=list(evidence), trace=trace)

    phrases=bilingual.expand(query,INTENT if mode=="intent" else LEXICON) if mode in ("bilingual","intent") else {}
    expanded=words.union(*phrases.values())
    for key,name,qual,primary,doc,groups,line,codes,meanings in catalog.candidates(query, expanded, topics):
        labels_by_id[key] = name,qual,line
        exact = query.lower() in (name.lower(), qual.lower())
        lexical = (2 * len(words & primary) + len(words & doc)) / max(1, len(words))
        shared = topics & groups
        cosine = len(shared) / math.sqrt(max(1, len(topics) * len(groups)))
        mentioned = not exact and bool(names.intersection((name.lower(),qual.lower())))
        qualified = qual.lower() in names and ('.' in qual or '_' in qual)
        score = 6 * exact + 4 * mentioned + 2 * qualified + lexical + 2 * cosine
        literals = words & codes.keys()
        matched = topics & meanings.keys()
        lines = sorted({codes[t] for t in literals} | {meanings[t] for t in matched})[:6]
        # Function body evidence adds coverage, not another vote for the same name or doc term.
        score += (1.55 * len(literals-doc)/max(1, len(words))
                  + 1.15 * len(matched-groups)/max(1, len(topics)))
        reasons = ["函数名"] if exact else []
        if phrases:
            bonus,labels,sites=bilingual.weight(phrases,name,qual,primary,doc,codes)
            score+=bonus+(20 if mentioned or exact else 0)
            reasons.extend(labels)
            lines=sorted(set(lines)|sites)[:6]
        if mentioned:
            reasons.append("问题中的标识符")
        if lexical:
            reasons.append("关键词 " + " ".join(sorted(words & doc)[:4]))
        if shared:
            reasons.append("概念 " + " · ".join(GROUPS[t][0] for t in sorted(shared)))
        if lines:
            labels = sorted(literals) + [GROUPS[t][0] for t in sorted(matched)]
            reasons.append("函数体 " + " · ".join(labels[:4]) + " L" + ", L".join(map(str, lines)))
        hit(key, score, reasons, lines)

    if mode in ("bilingual","intent"):
        from .curation import matches
        for group in matches(index,query):
            for key in group["keys"]:
                base=hits.get(key,{})
                bonus=(40 if key==group["entry"] else 14)+min(8,len(group["label"]))
                hit(key,bonus+base.get("score",0),["人工校正 · "+group["label"],*base.get("reasons",[])],
                    base.get("evidence",[]))

    def ranked():
        return sorted(hits.values(), key=lambda h: (-h["score"], h["id"]))[:k]

    if mode == "graph":
        for seed in ranked()[:3]:
            for direction in ("out", "in"):
                for key, trace in routes(index, seed, direction):
                    hops = len(trace["lines"])
                    exact_seed = "函数名" in seed["reasons"]
                    decay = (.78 if direction == "out" else .58) if exact_seed else .48
                    candidate = seed["score"] * decay ** hops
                    if candidate > hits.get(key, {}).get("score", 0):
                        side = "上游" if direction == "in" else "下游"
                        chain = " → ".join(k.split("::")[-1] for k in trace["path"])
                        hit(key, candidate, [f'{seed["name"]} {side} {hops} 跳', chain], trace=trace)
    return ranked()


def routes(index, seed, direction):
    """One shortest directed path per reachable result, always in call order."""
    start = seed["id"]
    graph = index.graph(start, direction, 2, 24)
    outgoing = defaultdict(list)
    reverse = direction == "in"
    for edge in graph["edges"]:
        a, b = edge["source"], edge["target"]
        outgoing[b if reverse else a].append((a if reverse else b, edge["line"]))
    queue = deque([(start, [start], [])])
    seen = {start}
    while queue:
        key, path, lines = queue.popleft()
        for other, line in outgoing[key]:
            if other in seen:
                continue
            seen.add(other)
            chain = [other]+path if reverse else path+[other]
            sites = [line]+lines if reverse else lines+[line]
            yield other, dict(direction=direction, path=chain, lines=sites,
                              evidence=seed["evidence"], seed=start, truncated=graph["truncated"])
            queue.append((other, chain, sites))
