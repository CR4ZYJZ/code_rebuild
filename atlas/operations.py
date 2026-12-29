"""Preview replacements, field adapters and safe wrapper removal on indexed call sites."""
import json

from .compatibility import assess, check_arguments, compare, call_site, require_snapshot
from .contracts import TICKETS

FIELDS = {
    "ticket.status": ("Ticket", "str"),
    "ticket.team": ("Ticket", "str"),
    "user.roles": ("User", "Roles"),
    "user.team": ("User", "str"),
}


def templates(index):
    snapshot = index.stats["snapshot"]
    builtins = FIELDS if snapshot == TICKETS["snapshot"] else {}
    result = [dict(template=key, label=key, input=a, output=b, version=1, origin="tickets/1")
              for key, (a,b) in builtins.items()]
    for kind, field, output in index.db.execute(
            "SELECT kind,field,output FROM field_adapters WHERE snapshot=? ORDER BY kind,field", (snapshot,)):
        key = kind+"."+field
        result.append(dict(template=key,label=key,input=kind,output=output,version=1,origin="manual"))
    return result


def adapt(index, supplied):
    if not supplied:
        return None
    if (not isinstance(supplied, dict) or set(supplied) != {"source","template","port"}
            or not all(isinstance(x, str) for x in supplied.values())):
        raise ValueError("Invalid field adapter")
    for spec in templates(index):
        if spec["template"] == supplied["template"]:
            return {**supplied, **spec}
    raise ValueError("Unknown adapter")


def bridge(index, src, target, order, site):
    """Only forward a single expression statement with simple parameters or literals."""
    wrapper = index.node(target)
    if not wrapper["calls"]:
        return "", None
    if not wrapper.get("forwarder") or len(wrapper["calls"]) != 1:
        return "", None
    next_edge = index.db.execute("SELECT dst FROM edges WHERE src=?", (target,)).fetchone()
    if not next_edge or next_edge[0] in (src, target):
        return "", None
    original = assess(index, index.stats["snapshot"], src, target, order)
    if original["status"] == "blocked":
        return "", None
    values = {r["port"][7:]: r["selected"] for r in original["bindings"]}
    args = []
    for arg in wrapper["calls"][0]["arguments"]:
        if arg["spread"]:
            return "", None
        if arg["text"] in values:
            key = values[arg["text"]]
            if not key.startswith("arg."):
                return "", None
            parent = site["arguments"][int(key[4:])]
            arg = dict(parent, keyword=arg["keyword"])
        elif not arg["type"] or arg["type"] in ("dict","list","set","tuple"):
            return "", None
        args.append(arg)
    return next_edge[0], dict(site, arguments=args, expression=wrapper["calls"][0]["expression"])


def evaluate(index, action, src, target, site, replacement, adapter, bindings):
    order = site["order"]
    old = index.node(target)
    before = old["contract"]
    notes, hard = {}, set()

    def flag(code, message, block=False):
        notes[code] = message
        if block:
            hard.add(code)

    check = None
    endpoint = replacement
    proposed = site
    if action == "remove":
        if site["usage"] != "discard":
            flag("required_output", "返回值被条件或表达式使用，不能直接拔除。", True)
        endpoint, proposed = bridge(index, src, target, order, site)
        if endpoint:
            flag("bridge", "保留原路由条件，透传包装函数的实参和字面量。")
        elif old["calls"] and not before["profile"]:
            flag("unresolved", "存在未能安全转接的内部调用，需明确替代路径。", True)
        else:
            flag("detach", "删除此处调用，需复核该步骤的职责和异常路径。")
    else:
        flag("semantics", "函数职责变化，即使签名相同也要核对业务含义。")
    after = index.node(endpoint)["contract"] if endpoint else None
    if after:
        check = check_arguments(index, index.stats["snapshot"], src, endpoint, order, "",
                                bindings, proposed, adapter)
        notes.update(zip(check["codes"], check["notes"]))
        if check["status"] == "blocked":
            hard.add("arguments")
        if site["usage"] != "discard":
            output = compare(after["output"], before["output"], bool(before["profile"]))
            if output != "match":
                flag("output", "原调用需要返回值，替代输出与原契约不符或未知。", output=="conflict")
        if before["mode"] != after["mode"] or before["generator"] != after["generator"]:
            flag("protocol", "同步、异步或迭代协议发生改变。", True)
        if set(after["writes"]) - set(before["writes"]):
            flag("extra_write", "可能增加写入或外部操作。")
        if endpoint == src:
            flag("cycle", "替换会使调用方直接调用自身。")
    lost = set(before["writes"]) - set(after["writes"] if after else ())
    if lost:
        flag("lost_write", "缺少原写入 · "+"、".join(sorted(lost)), bool(before["profile"]))
    if before["raises"] != (after["raises"] if after else []):
        flag("exceptions", "显式异常路径发生变化，需核对上游处理。")
    if not before["profile"]:
        flag("unknown", "副作用或前后条件尚未完整声明。")
    return dict(source=src, target=target, order=order, line=site["line"], condition=site["condition"],
                usage=site["usage"], next=endpoint, check=check, adapter=adapter,
                codes=list(notes), notes=list(notes.values()), status="blocked" if hard else "review")


def plan(index, snapshot, epoch, action, source, target, order, scope="site", replacement="",
         adapter=None, bindings=None):
    require_snapshot(index, snapshot)
    if (epoch != index.stats["epoch"] or action not in ("replace","remove")
            or scope not in ("site","all") or type(order) is not int or order < 1):
        raise ValueError("Invalid or outdated operation")
    if action == "replace":
        if not replacement or replacement == target:
            raise ValueError("Select another function")
        index.node(replacement)
    elif replacement or adapter or bindings:
        raise ValueError("Unplug uses the original forwarded values")
    adapter = adapt(index, adapter)
    site = call_site(index, source, target, order)
    rows = [(source,site)]
    if scope == "all":
        rows = [(src, json.loads(raw)) for src,raw in index.db.execute(
            "SELECT src,site FROM edges WHERE dst=? ORDER BY src,rowid LIMIT 101", (target,))]
        if len(rows) > 100:
            raise ValueError("More than 100 sites, use per-site inspection")
    sites = [evaluate(index,action,src,target,call,replacement,adapter,bindings) for src,call in rows]
    blocked = any(s["status"] == "blocked" for s in sites)
    return dict(action=action, scope=scope, sites=sites, status="blocked" if blocked else "review",
                snapshot=snapshot, epoch=epoch)
