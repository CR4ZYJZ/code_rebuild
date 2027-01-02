"""Compare candidate edits against the last accepted local graph, never against a live runtime."""
import json
import os
from pathlib import Path

from . import features, sandbox, memory, curation
from .compatibility import check_arguments
from .index import digest, is_link
from .registry import fingerprint
from .snapshot import consistent, current


@consistent
def jobs(index):
    return [dict(row) for row in index.db.execute(
        "SELECT job,max(revision) AS revision,created FROM sandbox_graphs GROUP BY job ORDER BY max(rowid) DESC LIMIT 100")]


def _files(index,job,base):
    root = index.cache/"sandboxes"/job/"candidate"
    if root.resolve()!=root or root.resolve().is_relative_to(index.root) or not root.is_dir():
        raise ValueError("Invalid location")
    names = set(base["files"])
    texts,hashes = {},{}
    handlers = {v.split("::")[0] for v in base["plan"]["mapping"].values()}
    def fail(err):
        raise err
    for parent,dirs,files in os.walk(root,onerror=fail):
        for child in dirs+files:
            p = Path(parent)/child
            if is_link(p) or p.resolve()!=p:
                raise ValueError("Unexpected link")
        for name in files:
            p = Path(parent)/name
            rel = p.relative_to(root).as_posix()
            if rel not in names or not p.is_file():
                raise ValueError("Unexpected file")
            content = p.read_bytes()
            hashes[rel] = digest(content)
            if rel in handlers:
                texts[rel] = content.decode("utf8")
            elif hashes[rel]!=base["files"][rel]:
                raise ValueError("Protected file changed")
    if set(hashes)!=names:
        raise ValueError("File missing")
    return hashes,texts


def _compare(index,job):
    row = index.db.execute("SELECT revision,record FROM sandbox_graphs WHERE job=? ORDER BY revision DESC LIMIT 1",
                           (job,)).fetchone()
    if not row:
        raise KeyError(job)
    rev,base = row[0],json.loads(row[1])
    plan = base["plan"]
    links = plan.get("links",[])
    result = dict(job=job,key=plan["key"],revision=rev,module=plan["module"],parent=plan["parent"],blocked=[],
                  nodes=base["nodes"],changed=[],dirty=False,stamp="",mapping=plan["mapping"],links=links)
    business=plan.get("business")
    if business:
        result["business"]=business
        if "relocation" in plan:
            result["relocation"]=plan["relocation"]
        if "parts" in plan:
            result.update(parts=plan["parts"],crossings=plan["crossings"],packages=plan.get("packages",[]))
        try:
            if curation.approved(index,business["id"])!=business:
                raise ValueError
        except ValueError:
            result["blocked"].append("已确认的业务边界发生变化，请重新提取")
            return result,None
    if (plan["snapshot"]!=index.stats["snapshot"] or plan["epoch"]!=index.stats["epoch"]
            or not index.matches_disk()):
        result["blocked"].append("源项目或契约版本已变化，请重新建立副本")
        return result,None
    try:
        hashes,texts = _files(index,job,base)
        if links:
            if hashes!=base["files"]:
                raise ValueError("A linked package is immutable")
            texts={p:base["clean_handlers"][Path(p).parent.parent.as_posix()] for p in texts}
        docs = features.manifests(index,plan["module"],plan["mapping"],plan["dependencies"])
        nodes = features.materialize(index,sandbox.tree(index),docs,texts,base["nodes"])
    except (SyntaxError,UnicodeError,ValueError,TypeError,KeyError,OSError,RecursionError,sandbox.Unsupported):
        result["blocked"].append("文件、签名、依赖或目录不符合约定，仅允许编辑 handler.py 中的函数体")
        return result,None
    for key,n in nodes.items():
        prev = base["nodes"][key]
        fields = [k for k in ("body","calls","writes","raises","output","source") if n[k]!=prev[k]]
        if fields:
            result["changed"].append(dict(key=key,fields=fields,before=prev))
        if "calls" in fields:
            for call in n["calls"]:
                if not call["target"] or call in prev["calls"]:
                    continue
                binding = check_arguments(index,plan["snapshot"],key,call["target"],call["order"],
                                          "",None,dict(call,line=n["line"]))
                if binding["status"]=="blocked":
                    result["blocked"].append(key+" → "+call["target"]+" · "+" ".join(binding["notes"]))
    result.update(nodes=nodes,dirty=hashes!=base["files"],stamp=fingerprint([job,rev,hashes,plan["stamp"]]))
    if business:
        boundary=dict(internal=[],outside=[],unresolved=[])
        for key,node in nodes.items():
            if node["body"]!=base["nodes"][key]["body"]:
                result["blocked"].append(key+" 的实现语法树已变化，保留差异供检查，禁止同步")
            for call in node["calls"]:
                target=call["target"]
                kind="internal" if target in nodes else "outside" if target else "unresolved"
                boundary[kind].append(dict(source=key,**call))
        result["boundary"]=boundary
    return result,dict(nodes=nodes,files=hashes,plan=plan,links=links,handlers={
        sandbox.slot(p,plan["module"],plan.get("parts")):t for p,t in texts.items()},parent=dict(job=job,revision=rev))


@consistent
def scan(index,job):
    return _compare(index,job)[0]


def _require(index,job,stamp,dirty):
    result,data = _compare(index,job)
    if (not data or result["blocked"] or result["stamp"]!=stamp or result["dirty"]!=dirty
            or memory.frozen(index,data["nodes"])):
        raise ValueError("Resolve conflicts before sync")
    return result,data


def accept(index,job,stamp):
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        result,data = _require(index,job,stamp,True)
        record = {k:data[k] for k in ("plan","files","nodes")}
        index.db.execute("INSERT INTO sandbox_graphs(job,revision,record) VALUES(?,?,?)",
                         (job,result["revision"]+1,json.dumps(record)))
        return scan(index,job)


def _arrange(data):
    """Move whole handler definitions only. Existing wrapper calls stay untouched."""
    from collections import deque
    if not data["plan"].get("business") or data["links"]:
        raise ValueError("Use an approved unlinked business package")
    nodes = data["nodes"]
    todo = deque([data["plan"]["key"]])
    order = []
    while todo:
        key = todo.popleft()
        if key not in nodes or key in order:
            continue
        order.append(key)
        todo.extend(c["target"] for c in nodes[key]["calls"])
    order.extend(sorted(set(nodes)-set(order)))
    data["arrangement"] = order
    for folder, text in data["handlers"].items():
        plan = data["plan"]
        keys = [k for k in order if sandbox.slot(plan["mapping"][k].split("::")[0],
                                                   plan["module"],plan.get("parts")) == folder]
        defs, _ = features.layout(text, folder)
        lines = sandbox.physical_lines(text)
        header = lines[:min(f.lineno for f in defs.values())-1]
        parts = {}
        # Keep comments and whitespace with their preceding definition, even on the last line.
        by_line = sorted(keys, key=lambda k: defs[nodes[k]["handler"]].lineno)
        for i,k in enumerate(by_line):
            stop = defs[nodes[by_line[i+1]]["handler"]].lineno-1 if i+1 < len(by_line) else len(lines)
            parts[k] = lines[defs[nodes[k]["handler"]].lineno-1:stop]
        for k in keys:
            if header and not header[-1].endswith(("\n","\r")):
                header[-1] += "\n"
            nodes[k]["line"] = len(header) + 1
            header.extend(parts[k])
        data["handlers"][folder] = "".join(header)


def _repack(index,job,stamp,module,preview=None,layout="keep"):
    result,data = _require(index,job,stamp,False)
    if result["module"]==module:
        raise ValueError
    if layout == "flow":
        _arrange(data)
    elif layout != "keep":
        raise ValueError("Invalid layout")
    args = (index,data["plan"]["key"],data["plan"]["keys"],module)
    if preview is None:
        return sandbox._prepare(*args,prior=data)[0]
    return sandbox._create(*args,preview,prior=data)


@consistent
def plan(index,job,stamp,module,layout="keep"):
    return _repack(index,job,stamp,module,layout=layout)


def apply(index,job,stamp,module,preview,layout="keep"):
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        return _repack(index,job,stamp,module,preview,layout)

def redistribute(index,job,business,parts):
    """Regroup accepted definitions. The file header belongs to the package, not a function."""
    scan,data=_compare(index,job)
    if not data or scan["blocked"] or scan["dirty"] or memory.frozen(index,data["nodes"]):
        raise ValueError("Resolve conflicts before reassignment")
    if (scan.get("business")!=business or not scan.get("parts") or data["links"]
            or set(parts)!=set(scan["nodes"]) or parts==scan["parts"]):
        raise ValueError("Select a changed, complete partition of the same approved group")
    blocks={}
    header='"""Extracted implementations. Public entry points stay in the source modules."""\n\n\n'
    for folder,text in data["handlers"].items():
        defs,_=features.layout(text,folder)
        lines=sandbox.physical_lines(text)
        keys=sorted((k for k,loc in scan["mapping"].items()
                     if sandbox.slot(loc.split("::")[0],scan["module"],scan["parts"])==folder),
                    key=lambda k:defs[scan["nodes"][k]["handler"]].lineno)
        starts=[defs[scan["nodes"][k]["handler"]].lineno-1 for k in keys]+[len(lines)]
        if "".join(lines[:starts[0]]).replace("\r\n","\n").replace("\r","\n")!=header:
            raise ValueError("Cannot attribute package header changes")
        for k,start,end in zip(keys,starts,starts[1:]):
            blocks[k]=lines[start:end]
    files={}
    for k in sorted(parts):
        parent=Path(k.split("::")[0]).parent
        if "relocation" in data["plan"]:
            parent=Path(data["plan"]["relocation"]["base"])
        dest=(parent/parts[k]).as_posix()
        lines=files.setdefault(dest,sandbox.physical_lines(header))
        if not lines[-1].endswith(("\n","\r")):
            lines[-1]+="\n"
        data["nodes"][k]["line"]=len(lines)+1
        lines.extend(blocks[k])
    data["handlers"]={k:"".join(v) for k,v in files.items()}
    data["plan"]["parts"]=parts
    return data,sorted(k for k in parts if scan["parts"][k]!=parts[k]),scan["stamp"]
