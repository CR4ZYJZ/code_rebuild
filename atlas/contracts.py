"""Static signature evidence. Never evaluate annotations, defaults or call arguments."""
import ast
import json
from pathlib import Path

TICKETS = json.loads(Path(__file__).with_name("ticket-contracts.json").read_text(encoding="utf8"))


def label(node):
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ast.unparse(node)


def literal(node):
    if isinstance(node, ast.Constant):
        return "None" if node.value is None else type(node.value).__name__
    if isinstance(node, (ast.List, ast.Dict, ast.Set, ast.Tuple)):
        return type(node).__name__.lower()
    return None


def arguments(call):
    def arg(value, keyword=None, spread=False):
        return dict(text=ast.unparse(value), keyword=keyword, spread=spread, type=literal(value))
    return ([arg(value, spread=isinstance(value, ast.Starred)) for value in call.args] +
            [arg(k.value, k.arg, k.arg is None) for k in call.keywords])


def ports(args):
    def port(item, kind, default=None):
        required = default is None and kind not in ("varargs", "kwargs")
        return dict(name=item.arg, kind=kind, required=required, type=label(item.annotation),
                    default=ast.unparse(default) if default is not None else None)

    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
    for i, (item, default) in enumerate(zip(positional, defaults)):
        yield port(item, "positional_only" if i < len(args.posonlyargs) else "normal", default)
    if args.vararg:
        yield port(args.vararg, "varargs")
    for item, default in zip(args.kwonlyargs, args.kw_defaults):
        yield port(item, "keyword_only", default)
    if args.kwarg:
        yield port(args.kwarg, "kwargs")


class Evidence(ast.NodeVisitor):
    def __init__(self):
        self.raises = set()
        self.writes = set()
        self.assigned = set()
        self.returns = False
        self.generator = False

    def visit_FunctionDef(self, node):
        pass

    visit_AsyncFunctionDef = visit_ClassDef = visit_Lambda = visit_FunctionDef

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.assigned.add(node.id)

    def visit_Return(self, node):
        self.returns |= node.value is not None
        self.generic_visit(node)

    def visit_Yield(self, node):
        self.generator = True

    visit_YieldFrom = visit_Yield

    def visit_Raise(self, node):
        exc = node.exc
        self.raises.add(label(exc.func if isinstance(exc, ast.Call) else exc) or "raise")

    def visit_Subscript(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.writes.add(ast.unparse(node))
        self.generic_visit(node)

    visit_Attribute = visit_Subscript

    def visit_Call(self, node):
        if isinstance(node.func, ast.Attribute) and node.func.attr in {
                "append", "extend", "add", "remove", "pop", "clear", "update", "write"}:
            self.writes.add(ast.unparse(node.func.value))
        self.generic_visit(node)


def extract_contract(fn, owner):
    facts = Evidence()
    for item in fn.body:
        facts.visit(item)
    output = label(fn.returns)
    basis = "annotation" if output else "unknown"
    if not output and not facts.returns and not facts.generator:
        output, basis = "None", "implicit"
    elif not output and fn.body and isinstance(fn.body[-1], ast.Return) and not facts.generator:
        # Only infer the simple, single-return literal case.
        if sum(isinstance(n, ast.Return) for n in ast.walk(fn)) == 1:
            output = literal(fn.body[-1].value)
            if output:
                basis = "literal"
    inputs = list(ports(fn.args))
    rebound = sorted(facts.assigned.intersection(p["name"] for p in inputs))
    descriptors = {ast.unparse(d) for d in fn.decorator_list}
    receiver = "instance" if owner else None
    if owner and "staticmethod" in descriptors:
        receiver = None
    elif owner and "classmethod" in descriptors:
        receiver = "class"
    return dict(schema=1, profile=None, inputs=inputs, output=output, rebound=rebound,
                output_basis=basis, method=bool(owner), receiver=receiver, decorated=bool(fn.decorator_list),
                mode="async" if isinstance(fn, ast.AsyncFunctionDef) else "sync",
                generator=facts.generator, raises=sorted(facts.raises), writes=sorted(facts.writes))


def apply_profile(node, snapshot):
    spec = TICKETS["nodes"].get(node["id"]) if TICKETS["snapshot"] == snapshot else None
    if spec:
        contract = node["contract"]
        for port in contract["inputs"]:
            port["type"] = spec["inputs"][port["name"]]
        contract.update(profile=TICKETS["version"], output=spec["output"],
                        output_basis="profile", writes=spec["writes"])
    return node
