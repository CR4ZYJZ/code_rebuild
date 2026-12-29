"""Offline lexical retrieval with sparse bilingual concept vectors."""
import json
import math
import re
from collections import defaultdict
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
        for (data,) in index.db.execute("SELECT data FROM nodes"):
            n = json.loads(data)
            name = tokens(n["name"])
            text = n["qual"] + " " + n["doc"]
            words = tokens(text)
            topics = concepts(text, words)
            key = n["id"]
            for exact in (n["name"], n["qual"]):
                self.by_name[exact.lower()].add(key)
            self.docs[key] = (n["name"], n["qual"], name, words, topics, n["line"])
            for w in words:
                self.by_word[w].add(key)
            for t in topics:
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

    def hit(key, score, reasons):
        name, qual, _, _, _, line = catalog.docs[key]
        hits[key] = dict(id=key, name=name, qual=qual, line=line, score=round(score, 5),
                         reasons=reasons)

    for key in keys:
        name, qual, primary, doc, groups, line = catalog.docs[key]
        exact = query.lower() in (name.lower(), qual.lower())
        lexical = (2 * len(words & primary) + len(words & doc)) / max(1, len(words))
        shared = topics & groups
        cosine = len(shared) / math.sqrt(max(1, len(topics) * len(groups)))
        score = 6 * exact + lexical + 2 * cosine
        reasons = ["函数名"] if exact else []
        if lexical:
            reasons.append("关键词 " + " ".join(sorted(words & doc)[:4]))
        if shared:
            reasons.append("概念 " + " · ".join(GROUPS[t][0] for t in sorted(shared)))
        hit(key, score, reasons)

    def ranked():
        return sorted(hits.values(), key=lambda h: (-h["score"], h["id"]))[:k]

    if mode == "graph":
        for seed in ranked()[:3]:
            for n in index.graph(seed["id"], "out", 2, 24)["nodes"][1:]:
                candidate = seed["score"] * .48 ** n["level"]
                if candidate > hits.get(n["id"], {}).get("score", 0):
                    hit(n["id"], candidate, [f'{seed["name"]} 下游 {n["level"]} 跳'])
    return ranked()
