"""Aggregate read-only function evidence. Shared callees and recursion stay references."""
from collections import defaultdict, deque
import json
from .snapshot import consistent

MAX_FUNCTIONS = 40


def title(node):
    return (node["doc"].split("\n")[0].strip() or node["qual"])[:70]


def group_functions(functions, annotations):
    grouped = defaultdict(list)
    for key, fn in functions.items():
        model = annotations.get(key)
        effects = tuple(sorted(fn["writes"]))
        if model:
            label = model["group"]
        elif len(effects) == 1:
            label = "写入 " + effects[0]
        else:
            label = fn["path"].removesuffix(".py")
        grouped[label].append(key)
    return [dict(label=label, members=members) for label, members in grouped.items()]


@consistent
def diagram(index, key, *, annotations=None):
    annotations = annotations or {}
    queue = deque([(key, 0)])
    seen = {key}
    functions = {}
    truncated = False
    while queue:
        current, level = queue.popleft()
        node = index.node(current)
        targets = {json.loads(site)["order"]: dst for site, dst in index.db.execute(
            "SELECT site, dst FROM edges WHERE src=?", (current,))}
        control = node["control"]
        truncated |= control["truncated"]
        steps = []
        for step in control["steps"]:
            calls = []
            for order in step.pop("sites"):
                site = node["calls"][order - 1]
                if site.get("inactive"):
                    continue
                target = targets.get(order)
                if target and target not in seen:
                    if len(seen) >= MAX_FUNCTIONS or level >= 8:
                        truncated = True
                    else:
                        queue.append((target, level+1))
                        seen.add(target)
                calls.append(dict(target=target, line=site["line"], order=order,
                                  expression=site["expression"][:120]))
            steps.append(dict(**step, calls=calls))
        functions[current] = dict(title=title(node), name=node["qual"], path=node["path"],
                                  line=node["line"], steps=steps, level=level,
                                  writes=node["contract"].get("writes") or [],
                                  semantics=annotations.get(current))
    groups = group_functions(functions, annotations)
    entities = defaultdict(list)
    for item in functions:
        for name in annotations.get(item, {}).get("entities", []):
            entities[name].append(item)
    return dict(root=key, snapshot=index.stats["snapshot"], functions=functions,
                groups=groups, entities=dict(entities), truncated=truncated)
