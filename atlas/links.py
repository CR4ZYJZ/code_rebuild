"""Reversible, single-call forwarding nodes for trusted generated packages."""
import ast
import copy
import json
from pathlib import PurePosixPath

from . import sandbox, sync
from .compatibility import check_arguments
from .features import UndoBindings
from .parser import Calls
from .registry import fingerprint
from .snapshot import consistent, current


def _locate(fn,edge,deps):
    restored=UndoBindings(deps).visit(copy.deepcopy(fn))
    visitor=Calls("","",{})
    for statement in restored.body:
        visitor.visit(statement)
    order=edge["order"]
    target=next((n for n,i in visitor.ordinals.items() if i==order),None)
    if target is None:
        raise ValueError("Missing call")
    observed=visitor.calls[order-1]
    if any(observed[field]!=edge[field] for field in ("expression","arguments","condition")):
        raise ValueError("Call changed")
    # An injected global getter starts at the same column as the outer call.
    matches=[c for c in ast.walk(fn) if isinstance(c,ast.Call) and
             (c.lineno,c.col_offset,c.end_lineno,c.end_col_offset)==
             (target.lineno,target.col_offset,target.end_lineno,target.end_col_offset)]
    if len(matches)!=1 or any(a["spread"] for a in edge["arguments"]):
        raise ValueError("Ambiguous call")
    return matches[0]


def render(text,edges,nodes,dependencies):
    tree=ast.parse(text)
    funcs={fn.name:fn for fn in tree.body if isinstance(fn,ast.FunctionDef)}
    lines=[line.encode("utf8") for line in sandbox.physical_lines(text)]
    edits=[]
    targets=[]
    for edge in edges:
        key,name=edge["source"],edge["name"]
        if name in text:
            raise ValueError("Name collision")
        fn=funcs[nodes[key]["handler"]]
        c=_locate(fn,edge,dependencies[key])
        targets.append((c,name))
    for c,name in targets:
        if c.func.end_lineno!=c.lineno or c.func.col_offset!=c.col_offset:
            raise ValueError("Unsupported call layout")
        line=c.lineno-1
        end=c.func.end_col_offset
        if lines[line][end:end+1]!=b"(":
            raise ValueError("Unsupported call layout")
        edits.extend([(line,c.col_offset,0,(name+"(").encode()),
                      (line,end,1,b", " if c.args or c.keywords else b"")])
        c.args.insert(0,c.func)
        c.func=ast.Name(name,ast.Load())
    for line,at,skip,data in sorted(edits,reverse=True):
        lines[line]=lines[line][:at]+data+lines[line][at+skip:]
    output=b"".join(lines).decode("utf8")
    for edge in edges:
        bridge = ("\n\ndef "+edge["name"]+"(_target, /, *args, **kwargs):\n"
                  "    return _target(*args, **kwargs)\n")
        tree.body.append(ast.parse(bridge).body[0])
        output+=bridge
    if ast.dump(ast.parse(output))!=ast.dump(tree):
        raise ValueError("Unexpected code change")
    return output


def attach(code,edges,mapping,nodes,dependencies):
    grouped={}
    for edge in edges:
        file=mapping[edge["source"]].split("::")[0]
        grouped.setdefault(file,[]).append(edge)
    for file,items in grouped.items():
        code[file]=render(code[file],items,nodes,dependencies)
        meta=str(PurePosixPath(file).with_name("node.json"))
        doc=json.loads(code[meta])
        doc["links"]=items
        code[meta]=json.dumps(doc,ensure_ascii=False,indent=2)+"\n"


def _change(index,job,stamp,source,order,action,preview=None):
    result,data=sync._require(index,job,stamp,False)
    if result.get("business"):
        raise ValueError("Reviewed boundaries preserve original calls")
    if type(order)!=int or order<1 or source not in data["nodes"] or action not in ("insert","remove"):
        raise ValueError("Invalid edge")
    sites={(e["source"],e["order"]):e for e in result["links"]}
    key=(source,order)
    if action=="remove":
        if key not in sites:
            raise ValueError("Only generated links can be removed")
        selected=sites.pop(key)
    else:
        if key in sites or len(sites)>=12:
            raise ValueError("Duplicate or too many links")
        node=data["nodes"][source]
        call=next((c for c in node["calls"] if c["order"]==order),None)
        if not call or call["target"] not in data["nodes"] or source==call["target"]:
            raise ValueError("Select a resolved internal edge")
        binding=check_arguments(index,index.stats["snapshot"],source,call["target"],order,"",None,
                                dict(call,line=node["line"]))
        if binding["status"]=="blocked":
            raise ValueError("Invalid binding")
        selected=dict(call,source=source,name="_atlas_via_"+fingerprint(key)[:12],
                      kind="forward/1",binding=binding["bindings"],warnings=binding["notes"])
        sites[key]=selected
    data["links"]=[sites[k] for k in sorted(sites)]
    if action=="insert":
        data["experience"]=selected
    plan=data["plan"]
    args=(index,plan["key"],plan["keys"],plan["module"])
    if preview is None:
        proposal=sandbox._prepare(*args,prior=data)[0]
        return dict(proposal,selected=selected,action=action)
    return sandbox._create(*args,preview,prior=data)


@consistent
def propose(index,job,stamp,source,order,action):
    return _change(index,job,stamp,source,order,action)


def apply(index,job,stamp,source,order,action,preview):
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        return _change(index,job,stamp,source,order,action,preview)
