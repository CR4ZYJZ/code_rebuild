"""Read-only data binding checks for an original call or a proposed connection."""
import json
import re

KNOWN = {"int", "str", "None", "bool", "float", "bytes", "list", "tuple", "dict", "set"}
TICKET_TYPES = {"User", "Ticket", "Roles"}


def require_snapshot(index, snapshot):
    if snapshot != index.stats["snapshot"]:
        raise ValueError("Stale source snapshot")


def compare(actual, expected, profile=False):
    """A deliberately small type vocabulary, with unknowns kept visible."""
    if not actual or not expected or actual in ("Any", "typing.Any") or expected in ("Any", "typing.Any"):
        return "unknown"

    def parts(name):
        optional = re.fullmatch(r"(?:typing\.)?Optional\[(\w+)]", name)
        if optional:
            return {optional[1], "None"}
        return {v.strip() for v in name.split("|")}

    source, target = parts(actual), parts(expected)
    vocabulary = KNOWN | (TICKET_TYPES if profile else set())
    if not (source | target) <= vocabulary:
        return "unknown"
    if source <= target:
        return "match"
    if source & target or ("int" in source and "float" in target) or ("bool" in source and "int" in target):
        return "unknown"
    return "conflict"


def call_site(index, source, target, order):
    if type(order) is not int or order < 0:
        raise ValueError("Invalid call order")
    if not order:
        return dict(line=None, condition="", arguments=[], expression="")
    for (raw,) in index.db.execute("SELECT site FROM edges WHERE src=? AND dst=?", (source, target)):
        site = json.loads(raw)
        if site["order"] == order:
            return site
    raise ValueError("No such indexed call")


def assess(index, snapshot, source, target, order=0, via="", bindings=None):
    require_snapshot(index, snapshot)
    site = call_site(index, source, target, order)
    return check_arguments(index, snapshot, source, target, order, via, bindings, site)


def check_arguments(index, snapshot, source, target, order, via, bindings, site, adapter=None):
    if bindings is None:
        bindings = {}
    if not isinstance(bindings, dict) or not all(isinstance(v, str) for v in bindings.values()):
        raise ValueError("Invalid bindings")
    if via and via in (source, target):
        raise ValueError("Select a third node")
    caller, callee = (index.node(k)["contract"] for k in (source, target))
    middle = index.node(via)["contract"] if via else None
    notes, rows = {}, []

    def warn(code, message):
        notes[code] = message

    choices = {}
    for p in caller["inputs"]:
        kind = p["kind"]
        typ = {"varargs": "tuple", "kwargs": "dict"}.get(kind, p["type"])
        choices["input."+p["name"]] = dict(label="入口 · "+p["name"], type=typ)

    def ports(contract, bound=False):
        inputs = contract["inputs"]
        implicit = contract["receiver"] == "class" or (bound and contract["receiver"] == "instance")
        if implicit and inputs and inputs[0]["kind"] in ("normal", "positional_only"):
            return inputs[1:]
        return inputs

    bound = site["expression"].startswith("self.")
    dest = ports(callee, bound)
    positionals = [p for p in dest if p["kind"] in ("normal", "positional_only")]
    named = {p["name"] for p in dest if p["kind"] in ("normal", "keyword_only")}
    kinds = {p["kind"] for p in dest}
    original = {}
    expressions = {}
    dynamic = False
    pos = 0
    for i, arg in enumerate(site["arguments"]):
        if arg["spread"]:
            dynamic = True
            warn("spread", "动态展开的实参需要核对数量、关键字和类型。")
            continue
        key = f"arg.{i}"
        expressions[key] = arg["text"]
        if arg["text"] in caller["rebound"]:
            typ = None
            warn("rebound", "入口变量存在重新赋值，原实参类型需核对。")
        else:
            typ = choices.get("input."+arg["text"], {}).get("type", arg["type"])
        choices[key] = dict(label="原实参 · "+arg["text"], type=typ)
        name = arg["keyword"]
        if name is None:
            if dynamic:
                continue
            if pos >= len(positionals):
                if "varargs" not in kinds:
                    warn("shape", "原调用包含过多位置参数。")
                continue
            name = positionals[pos]["name"]
            pos += 1
        elif name not in named:
            if "kwargs" not in kinds:
                warn("shape", "原调用含不支持的关键字或仅限位置的参数 · "+name)
            continue
        if name in original:
            warn("shape", "同一参数被重复传入 · "+name)
        else:
            original[name] = key
    if middle:
        choices["result"] = dict(label="插入节点返回值", type=middle["output"])
    if adapter:
        src = choices.get(adapter["source"])
        if not src or compare(src["type"], adapter["input"], True) != "match":
            warn("type", "适配器输入不存在或类型无法确认。")
        choices["adapter"] = dict(label="适配器 · "+adapter["label"], type=adapter["output"])
        bindings = {**bindings, "target."+adapter["port"]: "adapter"}
        warn("adapter", "字段映射仅为草案，请核对取值时点、空值及业务含义。")

    def match(stage, contract, inputs):
        for p in inputs:
            name, expected = p["name"], p["type"]
            port = stage+"."+name
            if p["kind"] in ("kwargs", "varargs"):
                warn("variadic", "可变参数需要人工核对，暂不自动展开。")
                continue
            automatic = original.get(name, "")
            if (stage == "via" or not order) and "input."+name in choices and name not in caller["rebound"] and (
                    not automatic or expressions[automatic] == name):
                automatic = "input."+name
            selected = bindings.get(port, automatic)
            if selected and (selected not in choices or selected == "result" and stage != "target"):
                raise ValueError("Invalid source for "+port)
            actual = choices.get(selected, {}).get("type")
            if selected:
                status = compare(actual, expected, bool(contract["profile"]))
            elif dynamic and stage == "target" and port not in bindings:
                status = "unknown"
            else:
                status = "missing" if p["required"] else "default"
            if status == "conflict":
                warn("type", "类型冲突，需重新绑定或提供经过核验的适配器。")
            if status == "missing":
                warn("missing", "缺少必填参数。")
            if status == "unknown":
                warn("unknown", "类型依据不足，需人工核验。")
            if stage == "target" and order and selected != automatic:
                warn("rebind", "下游参数来源改变，请核对值、单位及业务语义。")
            if stage == "via" and selected and selected != automatic:
                warn("mapping", "手动映射需要核对字段含义，类型一致也可能存在语义差异。")
            rows.append(dict(port=port, expected=expected, selected=selected, actual=actual,
                             required=p["required"], default=p["default"], status=status))
        if contract["decorated"] or contract["generator"] or contract["mode"] == "async":
            warn("execution", "装饰器、异步或生成器的实际调用协议需要核验。")
        if contract["raises"]:
            warn("raises", "存在显式异常，请核对原错误处理路径。")

    if middle:
        match("via", middle, ports(middle))
    match("target", callee, dest)
    if set(bindings) - {r["port"] for r in rows}:
        raise ValueError("Unrecognized input port")

    inserted = middle or callee
    if via or not order:
        if inserted["writes"]:
            warn("write", "可能产生写入 · "+"、".join(inserted["writes"]))
        if not inserted["profile"]:
            warn("effects", "缺少已确认的副作用与事务声明。")
        if index.db.execute("SELECT 1 FROM edges WHERE src=? AND dst=? LIMIT 1",
                            (source, via or target)).fetchone():
            warn("duplicate", "已有相同目标的调用，核对是否重复执行。")
        if via and inserted["output"] != "None" and not any(r["selected"] == "result" for r in rows):
            warn("unused", "插入节点的结果未被下游使用，请核对拒绝分支和控制条件。")
        if not order:
            warn("routing", "新增调用未指定路由条件及执行顺序。")
    status = "blocked" if {"type", "missing", "shape"} & notes.keys() else "review" if notes else "match"
    return dict(schema=1, status=status, codes=list(notes), notes=list(notes.values()), choices=choices,
                bindings=rows, source=source, target=target, via=via, order=order,
                line=site["line"], condition=site["condition"], snapshot=snapshot)
