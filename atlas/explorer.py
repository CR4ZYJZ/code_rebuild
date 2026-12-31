"""Bounded neighbourhoods over the indexed call graph and current human review."""
from collections import defaultdict

from . import insight
from .snapshot import consistent


def _parent_at(graph, key, level):
    node = graph.nodes[key]
    return key if level == "function" else node["module" if level == "module" else "parent"]


def _neighbors(graph, key, offset, limit):
    incoming, outgoing = defaultdict(list), defaultdict(list)
    internal = 0
    level = graph.nodes[key]["level"]
    for site in graph.sites[key]:
        if (site["source"],site["order"]) in graph.inactive:
            continue
        a = _parent_at(graph, site["source"], level)
        b = _parent_at(graph, site["target"], level)
        if a == b:
            internal += 1
        elif a == key:
            outgoing[b].append(site)
        else:
            incoming[a].append(site)

    def page(rows):
        keys = sorted(rows, key=lambda k: (-len(rows[k]), rows[k][0]["line"], k))
        return dict(total=len(keys), items=[
            dict(node=graph.card(k), count=len(rows[k]), sample=rows[k][0])
            for k in keys[offset:offset + limit]])
    return page(incoming), page(outgoing), internal


@consistent
def explore(index, key="", stamp="", offset=0, limit=6, child_offset=0, find=""):
    if min(offset, child_offset) < 0 or not 1 <= limit <= 12 or len(find) > 100:
        raise ValueError("Invalid explorer page")
    graph, view = insight.partition(index, stamp)
    if key and (key not in graph.nodes or graph.nodes[key]["level"] == "business"):
        raise ValueError("Unknown architecture node")
    trail, parent = [], key
    while parent:
        trail.insert(0, graph.card(parent))
        parent = graph.nodes[parent]["parent"]
    children = graph.children.get(key, [])
    if find.strip():
        needle = find.strip().casefold()
        children = [k for k in children if needle in
                    " ".join((graph.nodes[k]["name"],graph.card(k)["path"],graph.nodes[k]["title"])).casefold()]
    children = sorted(children, key=graph.priority)
    source = group = None
    if key:
        incoming, outgoing, internal = _neighbors(graph, key, offset, limit)
        if graph.nodes[key]["level"] == "function":
            node = index.node(key)
            group = insight.brief(view["groups"][view["owner"][key]])
            source = dict(lines=node["source"].split("\n"), start=node["start"],
                          raises=node["contract"]["raises"], signature=node["signature"],
                          unbound=index.unresolved(node)[:20])
    else:
        incoming, outgoing, internal = None, None, len(graph.calls)
    return dict(key=key, trail=trail, stamp=view["stamp"], map=graph.stamp, stats=graph.stats,
                pending=view["pending"], source=source, group=group, internal=internal,
                child_total=len(children), child_offset=child_offset,
                children=[graph.card(k) for k in children[child_offset:child_offset + 24]],
                incoming=incoming, outgoing=outgoing, offset=offset, limit=limit)
