"""Offline lexical retrieval with sparse bilingual concept vectors."""
import json
import math
import re
from collections import defaultdict, deque
from pathlib import Path

GROUPS = [line.split() for line in Path(__file__).with_name("concepts.txt").read_text(
    encoding="utf8").splitlines() if line.strip()]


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
    def __init__(self, index):
        self.snapshot = index.stats["snapshot"]
        self.by_word = defaultdict(set)
        self.by_topic = defaultdict(set)
        self.by_name = defaultdict(set)
        self.docs = {}
        self.body = {}
        for data, contract in index.db.execute("""SELECT n.data,c.data FROM nodes n JOIN registered r
                ON r.node=n.id JOIN contracts c ON c.serial=r.serial"""):
            n = json.loads(data)
            name = tokens(n["name"])
            text = n["qual"] + " " + n["doc"] + " " + json.loads(contract).get("meaning","")
            words = tokens(text)
            topics = concepts(text, words)
            key = n["id"]
            for exact in (n["name"], n["qual"]):
                self.by_name[exact.lower()].add(key)
            codes, meanings = {}, {}
            for term, line in n["terms"].items():
                pieces = tokens(term)
                for word in pieces:
                    codes.setdefault(word, line)
                for concept in concepts(term, pieces):
                    meanings.setdefault(concept, line)
            self.body[key] = codes, meanings
            self.docs[key] = (n["name"], n["qual"], name, words, topics, n["line"])
            for w in words | codes.keys():
                self.by_word[w].add(key)
            for t in topics | meanings.keys():
                self.by_topic[t].add(key)


def search(index, query, mode="hybrid", k=8):
    if mode not in ("keyword", "hybrid", "graph") or not 1 <= k <= 50:
        raise ValueError("Invalid retrieval settings")
    query = query.strip()
    if not query:
        return []
    if getattr(getattr(index, "catalog", None), "snapshot", None) != index.stats["snapshot"]:
        index.catalog = Catalog(index)
    catalog = index.catalog
    words = tokens(query)
    topics = concepts(query, words) if mode != "keyword" else set()
    keys = set(catalog.by_name.get(query.lower(), ()))
    for w in words:
        keys.update(catalog.by_word.get(w, ()))
    for t in topics:
        keys.update(catalog.by_topic.get(t, ()))
    hits = {}

    def hit(key, score, reasons, evidence=(), trace=None):
        name, qual, _, _, _, line = catalog.docs[key]
        hits[key] = dict(id=key, name=name, qual=qual, line=line, score=round(score, 5),
                         reasons=reasons, evidence=list(evidence), trace=trace)

    for key in keys:
        name, qual, primary, doc, groups, line = catalog.docs[key]
        exact = query.lower() in (name.lower(), qual.lower())
        lexical = (2 * len(words & primary) + len(words & doc)) / max(1, len(words))
        shared = topics & groups
        cosine = len(shared) / math.sqrt(max(1, len(topics) * len(groups)))
        score = 6 * exact + lexical + 2 * cosine
        codes, meanings = catalog.body[key]
        literals = words & codes.keys()
        matched = topics & meanings.keys()
        lines = sorted({codes[t] for t in literals} | {meanings[t] for t in matched})[:6]
        # Function body evidence adds coverage, not another vote for the same name or doc term.
        score += (1.55 * len(literals-doc)/max(1, len(words))
                  + 1.15 * len(matched-groups)/max(1, len(topics)))
        reasons = ["函数名"] if exact else []
        if lexical:
            reasons.append("关键词 " + " ".join(sorted(words & doc)[:4]))
        if shared:
            reasons.append("概念 " + " · ".join(GROUPS[t][0] for t in sorted(shared)))
        if lines:
            labels = sorted(literals) + [GROUPS[t][0] for t in sorted(matched)]
            reasons.append("函数体 " + " · ".join(labels[:4]) + " L" + ", L".join(map(str, lines)))
        hit(key, score, reasons, lines)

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
