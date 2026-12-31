"""Rank localized intents and cite bounded paths, executable syntax and uncertain dispatch."""
import ast
from collections import deque
import textwrap

from . import bilingual, insight, context
from .search import _ranked, tokens, INTENT
from .snapshot import consistent


def _rank(index, graph, query, *, all_matches=False):
    phrases = bilingual.expand(query, INTENT)
    flow = any(q in query for q in ("流程","链路","步骤","过程"))
    hits = _ranked(index, query, "intent", None if all_matches else 40)
    for hit in hits:
        key = hit["id"]
        node = graph.nodes[key]
        own = tokens(node["name"])
        direct = tokens(hit["name"])
        bonus = 0
        reasons = []
        covered = set()
        for phrase, words in phrases.items():
            if words & own:
                covered.add(phrase)
                if words & direct:
                    bonus += 1.6
        if flow:
            outgoing = {e["target"] for e in graph.sites[key]
                        if e["source"] == key and (key,e["order"]) not in graph.inactive}
            if outgoing:
                bonus += min(len(outgoing), 5) * .75
                reasons.append("流程入口 · 直接调用 " + str(len(outgoing)) + " 个函数")
        # One vote per missing concept. A large fan-out alone should not win an action query.
        control = index.node(key)["control"]
        guards = context.guards(control)
        for edge in graph.sites[key]:
            if edge["source"] != key or len(covered) == len(phrases):
                continue
            if not context.guarded(edge, guards, control):
                continue
            target = graph.nodes[edge["target"]]["name"]
            extra = [p for p,v in phrases.items() if p not in covered and v & tokens(target)]
            if extra:
                covered.update(extra)
                bonus += 2.1 * len(extra)
                reasons.append(f'下游 {target} · {" / ".join(extra)} L{edge["line"]}')
        if covered and len(covered) == len(phrases):
            bonus += 1.3
        hit["rank"] = round(hit["score"] + bonus, 4)
        hit["reasons"] = reasons + hit["reasons"]
    hits.sort(key=lambda h: (-h["rank"], h["id"]))
    return hits if all_matches else hits[:5]


def _syntax(node):
    try:
        fn = ast.parse(textwrap.dedent(node["source"])).body[0]
    except (ValueError, SyntaxError, RecursionError):
        return [], [], True
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return [], [], True
    args = {p.arg for p in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)}
    facts, hints = [], []
    lines = node["source"].split("\n")

    def cite(group, kind, item):
        group.append(dict(id=node["id"], line=node["start"]+item.lineno-1, kind=kind,
                          text=lines[item.lineno-1].strip()[:200]))

    for d in fn.decorator_list:
        cite(hints, "decorator", d)
    stack = list(reversed(fn.body))
    while stack:
        item = stack.pop()
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(item, (ast.If, ast.IfExp, ast.While)):
            cite(facts, "condition", item)
        elif isinstance(item, ast.ExceptHandler):
            cite(facts, "except", item)
        elif isinstance(item, ast.Raise):
            cite(facts, "raise", item)
        elif isinstance(item, ast.Return):
            cite(facts, "return", item)
        elif isinstance(item, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            if any(isinstance(t, (ast.Attribute, ast.Subscript)) for t in targets):
                cite(facts, "write", item)
        elif isinstance(item, ast.Call):
            if isinstance(item.func, ast.Name) and item.func.id in args:
                cite(hints, "parameter", item)
            elif isinstance(item.func, ast.Attribute) and item.func.attr in {"append","extend","update","add","remove"}:
                cite(hints, "mutation", item)
        stack.extend(reversed(list(ast.iter_child_nodes(item))))
    return facts, hints, False


def _paths(index, graph, key):
    """One shortest witness for each reached function, including exact call sites."""
    seen, queue = {key}, deque([(key, [])])
    paths, edges = [], []
    bounded = False
    while queue:
        here, before = queue.popleft()
        control = index.node(here)["control"]
        guards = context.guards(control)
        for site in graph.sites[here]:
            target = site["target"]
            if site["source"] != here:
                continue
            site = context.guarded(site, guards, control)
            if not site:
                continue
            if target in seen:
                if len(edges) < 96:
                    edges.append(site)
                else:
                    bounded = True
                continue
            if len(before) >= 4 or len(seen) >= 24:
                bounded = True
                continue
            edges.append(site)
            sites = before + [site]
            seen.add(target)
            paths.append(dict(target=target, sites=sites))
            queue.append((target, sites))
    return paths, edges, bounded


@consistent
def explain(index, query="", key="", stamp=""):
    graph, view = insight.partition(index, stamp)
    if len(query) > 200 or (not query.strip() and not key):
        raise ValueError("Expected a question or a function")
    candidates = _rank(index, graph, query.strip()) if query.strip() else []
    if not key and candidates:
        key = candidates[0]["id"]
    data = dict(key=key or None, candidates=candidates, stamp=view["stamp"],
                paths=[], edges=[], facts=[], hints=[], bounded=False, unresolved=0)
    if not key:
        return data
    if key not in graph.adj:
        raise ValueError("Unknown function")
    paths, edges, bounded = _paths(index, graph, key)
    facts, hints = [], []
    for current in [key] + [p["target"] for p in paths]:
        node = index.node(current)
        rows, clues, skipped = _syntax(node)
        bounded |= skipped or len(rows) > 12 or len(clues) > 6
        facts.extend(rows[:12])
        hints.extend(clues[:6])
        data["unresolved"] += graph.nodes[current]["unresolved"]
    data.update(paths=paths, edges=edges, facts=facts[:60], hints=hints[:24],
                bounded=bounded or len(facts) > 60 or len(hints) > 24)
    return data
