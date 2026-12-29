"""Conservative impact paths from the indexed snapshot, including off-screen callers."""
import json
from collections import Counter, defaultdict, deque

from .compatibility import call_site, require_snapshot

DEPTH = 3
LIMIT = 100


def analyze(index, snapshot, added=(), removed=(), moves=None):
    require_snapshot(index, snapshot)
    if moves is None:
        moves = {}
    if not isinstance(moves, dict) or not all(isinstance(v, str) and 0 < len(v.strip()) <= 80
                                              for v in moves.values()):
        raise ValueError("Invalid module names")
    if not isinstance(added, (list, tuple)) or not isinstance(removed, (list, tuple)):
        raise ValueError("Expected edge lists")
    if max(len(added), len(removed), len(moves)) > 300:
        raise ValueError("Draft too large")
    if any(not isinstance(r, list) or len(r) != n or not all(type(i) is str for i in r[:2])
           for rows, n in ((added, 2), (removed, 3)) for r in rows):
        raise ValueError("Invalid edge")
    keys = set(moves)
    for edge in [*added, *removed]:
        keys.update(edge[:2])
    if len(keys) > LIMIT:
        raise ValueError("Too many changed nodes")
    direct = sorted(keys)
    deleted, evidence = set(), []
    for src, dst, order in removed:
        if type(order) is not int or order < 1 or (src, dst, order) in deleted:
            raise ValueError("Invalid baseline site")
        site = call_site(index, src, dst, order)
        deleted.add((src, dst, order))
        evidence.append(dict(source=src, target=dst, order=order, line=site["line"],
                             condition=site["condition"]))
    reasons, truncated = {}, set()
    if deleted:
        reasons["remove"] = "原调用将被移除或改道，请核对原条件、返回值用途与错误路径。"
    if moves:
        reasons["move"] = "模块归属改变，需核对图外导入、共享状态与测试替身。"
    cache = {}

    def neighbors(key, reverse=False):
        tag = key, reverse
        if tag not in cache:
            column = "dst" if reverse else "src"
            records = index.db.execute(f"SELECT src,dst,site FROM edges WHERE {column}=? "
                                       "ORDER BY rowid LIMIT 301", (key,))
            rows = []
            for i, (src, dst, raw) in enumerate(records):
                if i == 300:
                    truncated.add("edges")
                    break
                site = json.loads(raw)
                rows.append((src if reverse else dst, site["order"], site["line"]))
            cache[tag] = rows
        return cache[tag]

    def trace(reverse):
        seen, results = set(direct), []
        queue = deque((key, [key], []) for key in direct)
        while queue:
            key, path, lines = queue.popleft()
            for other, _, line in neighbors(key, reverse):
                if other in seen:
                    continue
                if len(lines) >= DEPTH:
                    truncated.add("depth")
                    continue
                if len(results) >= LIMIT:
                    truncated.add("nodes")
                    return results
                seen.add(other)
                chain = [other]+path if reverse else path+[other]
                sites = [line]+lines if reverse else lines+[line]
                results.append(dict(id=other, path=chain, lines=sites))
                queue.append((other, chain, sites))
        return results

    upstream, downstream = trace(True), trace(False)
    extra = defaultdict(list)
    for a, b in added:
        extra[a].append(b)
    cycles = []
    # Check the proposed graph, respecting removal of individual call sites.
    for start in sorted(set(b for _, b in added)):
        paths = {start: [start]}
        queue = deque([start])
        while queue:
            key = queue.popleft()
            outgoing = [b for b, order, _ in neighbors(key) if (key, b, order) not in deleted]
            for dst in outgoing + extra[key]:
                if dst in paths:
                    continue
                if len(paths) >= LIMIT or len(paths[key]) > DEPTH:
                    truncated.add("cycle_search")
                    continue
                paths[dst] = paths[key]+[dst]
                queue.append(dst)
        for a in sorted(extra):
            if start in extra[a] and a in paths:
                cycles.append([a]+paths[a])
    if cycles:
        reasons["cycle"] = "拟新增边位于环路中，需核对终止条件。"
    for a, targets in extra.items():
        original = [b for b, order, _ in neighbors(a) if (a, b, order) not in deleted]
        counts = Counter(original + targets)
        if any(counts[b] > 1 for b in targets):
            reasons["duplicate"] = "拟议图存在重复调用，请核对重复写入及幂等性。"

    affected = keys | {r["id"] for r in upstream + downstream}
    modules, writes, exceptions, uncertain = set(moves.values()), set(), set(), []
    for key in sorted(affected):
        node = index.node(key)
        modules.add(node["path"][:-3])
        contract = node["contract"]
        exceptions.update(contract["raises"])
        writes.update(contract["writes"])
        if not contract["profile"]:
            uncertain.append(key)
    if writes:
        reasons["write"] = "关联范围内存在写入，请检查先后顺序、回滚及重复操作。"
    if uncertain:
        reasons["unknown"] = "部分节点缺少副作用声明，静态分析无法排除其他影响。"
    if truncated:
        reasons["truncated"] = "已达到分析上限，仍可能有其他影响。"
    return dict(snapshot=snapshot, direct=direct, upstream=upstream, downstream=downstream,
                cycles=cycles, removed=evidence, modules=sorted(modules), writes=sorted(writes),
                raises=sorted(exceptions), uncertain=uncertain, depth=DEPTH,
                truncated=bool(truncated), limits=sorted(truncated), codes=list(reasons),
                notes=list(reasons.values()))
