"""Bidirectional code for the standalone quote chain. Incoming code is only parsed."""
import ast
import hashlib
import json

from .business import REGISTRY,validate

HEADER="""from examples.dispatch_demo.business import HANDLERS


def quote(lines, approve, record):
    # lines contains the priced item amounts in cents.
"""


def statement(k):
    if k=="review":
        return "if not approve(amount):\n    return None"
    if k=="log":
        return "record(amount)"
    prefix="return " if k=="quote" else "amount = "
    return prefix+"HANDLERS["+repr(k)+"]("+("lines" if k=="sum" else "amount")+")"


def encode(route):
    validate(route)
    return HEADER+"".join("    "+statement(k).replace("\n","\n    ")+"\n" for k in route)


def decode(code):
    if not isinstance(code,str) or not 1<=len(code)<=8000:
        raise ValueError("Invalid size")
    permitted={ast.dump(ast.parse(statement(k)).body[0]):k for k in REGISTRY}
    try:
        tree=ast.parse(code)
        if len(tree.body)!=2 or not isinstance(tree.body[1],ast.FunctionDef):
            raise ValueError
        route=[permitted[ast.dump(stmt)] for stmt in tree.body[1].body]
        if ast.dump(tree)!=ast.dump(ast.parse(encode(route))):
            raise ValueError
        return route
    except (KeyError,SyntaxError,RecursionError,ValueError) as exc:
        raise ValueError("Unsupported quote code") from exc


def export(app,key):
    s=app.get(key)
    return dict(code=encode(s["route"]),route=s["route"],revision=s["revision"])


def preview(app,key,revision,code):
    state=app.get(key)
    route=decode(code)
    cursor=state["cursor"]
    if (type(revision)!=int or state["revision"]!=revision or state["engine"]!=app.version
            or state["status"]!="ready" or state["route"][:cursor]!=route[:cursor]):
        raise ValueError("Stale or executed step")
    proposal=dict(key=key,revision=revision,before=state["route"],route=route,engine=state["engine"])
    proposal["stamp"]=hashlib.sha256(json.dumps(proposal,sort_keys=True).encode()).hexdigest()
    return proposal


def apply(app,key,revision,code,actor,stamp):
    if actor!="operator":
        raise PermissionError
    with app.db:
        app.db.execute("BEGIN IMMEDIATE")
        plan=preview(app,key,revision,code)
        if plan["stamp"]!=stamp or plan["route"]==plan["before"]:
            raise ValueError("No reviewed change")
        state=app.get(key)
        state["route"]=plan["route"]
        state["revision"]+=1
        app.event(state,actor,"code","input",before=plan["before"],route=plan["route"],stamp=stamp)
        app.db.execute("UPDATE quotes SET body=? WHERE id=?",(json.dumps(state),key))
        return state
