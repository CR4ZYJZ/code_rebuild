"""Static Python evidence. Never import a module from the target."""
import ast
from collections import Counter
from pathlib import PurePosixPath

from .contracts import arguments, extract_contract
from .control import project


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def module_name(path):
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def join(*parts):
    return ".".join(item for item in parts if item)


def imports(body, package):
    names = {}
    for stmt in body:
        if isinstance(stmt, ast.Import):
            for item in stmt.names:
                root = item.name.split(".")[0]
                names[item.asname or root] = item.name if item.asname else root
        if isinstance(stmt, ast.ImportFrom):
            base = stmt.module or ""
            if stmt.level:
                parts = package.split(".") if package else []
                if stmt.level > len(parts) + 1:
                    continue
                base = join(*parts[:len(parts) + 1 - stmt.level], base)
            for item in stmt.names:
                names[item.asname or item.name] = join(base, item.name)
    return names


class Assignments(ast.NodeVisitor):
    """Collect possible rebindings without leaking nested function scopes."""
    def __init__(self):
        self.names = set()

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.names.add(node.id)

    def visit_FunctionDef(self, node):
        self.names.add(node.name)

    visit_ClassDef = visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_ExceptHandler(self, node):
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    def visit_Import(self, node):
        self.names.update(i.asname or i.name.split(".")[0] for i in node.names)

    visit_ImportFrom = visit_Import


def bindings(body, outer, module, prefix, package, args=None):
    names = outer.copy()
    if args is not None:
        names.update({arg.arg: None for arg in ast.walk(args) if isinstance(arg, ast.arg)})
    unknown = Assignments()
    for stmt in body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            names.update(imports([stmt], package))
        elif isinstance(stmt, FUNCTIONS + (ast.ClassDef,)):
            names[stmt.name] = join(module, prefix, stmt.name)
        else:
            unknown.visit(stmt)
    names.update(dict.fromkeys(unknown.names))
    return names


class Calls(ast.NodeVisitor):
    def __init__(self, module, owner, aliases):
        self.module, self.owner, self.aliases = module, owner, aliases
        self.guards = []
        self.disabled = False
        self.inactive = []
        self.loaded = set()
        self.calls = []
        self.ordinals = {}
        self.terms = {}
        self.context = "value"

    def term(self, node, value):
        if 1 < len(value) <= 96:
            self.terms.setdefault(value, node.lineno)

    def visit_Name(self, node):
        self.term(node, node.id)
        if isinstance(node.ctx, ast.Load):
            self.loaded.add(node.id)

    def visit_Attribute(self, node):
        self.term(node, node.attr)
        if isinstance(node.value, ast.Name):
            self.loaded.add(node.value.id + "." + node.attr)
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            self.term(node, node.value)

    def visit_Expr(self, node):
        if isinstance(node.value, ast.Call):
            self.context = "discard"
        self.generic_visit(node)
        self.context = "value"

    def visit_FunctionDef(self, node):
        # A nested body has its own caller identity.
        pass

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_Call(self, node):
        usage = self.context
        self.context = "value"
        self.generic_visit(node)
        expression = ast.unparse(node.func)
        root, dot, tail = expression.partition(".")
        target = ""
        if all(part.isidentifier() for part in expression.split(".")):
            if root in ("self", "cls") and dot and self.owner:
                target = join(self.module, self.owner, tail)
            elif self.aliases.get(root):
                target = join(self.aliases[root], tail)
        self.calls.append(dict(expression=expression, symbol=target, line=node.lineno, usage=usage,
                               arguments=arguments(node),
                               order=len(self.calls) + 1, condition=" ∧ ".join(self.guards)))
        self.ordinals[node] = len(self.calls)
        if self.disabled:
            self.inactive.append(len(self.calls))

    def visit_BoolOp(self, node):
        # Python evaluates operands left-to-right. Never run a target expression.
        before = len(self.guards)
        previous = self.disabled
        conjunction = isinstance(node.op, ast.And)
        for term in node.values:
            self.visit(term)
            text = ast.unparse(term)
            self.guards.append(text if conjunction else f"not ({text})")
            if isinstance(term, ast.Constant) and bool(term.value) != conjunction:
                self.disabled = True
        del self.guards[before:]
        self.disabled = previous

    def branch(self, body, condition):
        self.guards.append(condition)
        for stmt in body:
            self.visit(stmt)
        self.guards.pop()

    def visit_If(self, node):
        expression = isinstance(node, ast.IfExp)
        if not expression and isinstance(node.test, ast.Call):
            self.context = "predicate"
        self.visit(node.test)
        test = ast.unparse(node.test)
        previous = self.disabled
        # Retain call ordinals for source edits, but don't follow a literal dead arm.
        literal = isinstance(node.test, ast.Constant) and node.test.value is not Ellipsis
        self.disabled = previous or (literal and not node.test.value)
        self.branch([node.body] if expression else node.body, test)
        self.disabled = previous or (literal and bool(node.test.value))
        self.branch([node.orelse] if expression else node.orelse, f"not ({test})")
        self.disabled = previous

    visit_IfExp = visit_If

    def visit_ExceptHandler(self, node):
        self.branch(node.body, "except " + (ast.unparse(node.type) if node.type else "*"))


def overload_groups(body):
    """Recognize consecutive, unambiguous module-level typing overload stubs."""
    if not any(isinstance(stmt,ast.ImportFrom) and stmt.module=="typing"
               and any(alias.name=="overload" for alias in stmt.names) for stmt in body):
        return {}
    imports_at={}
    counts=Counter()
    names={}
    for i,stmt in enumerate(body):
        bindings=Assignments()
        bindings.visit(stmt)
        if "*" in bindings.names:
            return {}
        counts.update(bindings.names)
        if isinstance(stmt,ast.ImportFrom) and not stmt.level and stmt.module=="typing":
            for name in stmt.names:
                if name.name=="overload" and not name.asname:
                    imports_at["overload"]=i
        if isinstance(stmt,ast.FunctionDef):
            names.setdefault(stmt.name,[]).append(i)
    if counts["overload"]!=1 or "overload" not in imports_at:
        return {}

    def placeholder(n):
        return (len(n.body)==1 and isinstance(n.body[0],ast.Expr)
                and isinstance(n.body[0].value,ast.Constant) and n.body[0].value.value is Ellipsis)

    def stub(n):
        return (len(n.decorator_list)==1 and isinstance(n.decorator_list[0],ast.Name)
                and n.decorator_list[0].id=="overload" and placeholder(n))

    result={}
    for name,ids in names.items():
        if (len(ids)<3 or counts[name]!=len(ids) or ids[0]<=imports_at["overload"]
                or ids[-1]-ids[0]+1!=len(ids)):
            continue
        actual=body[ids[-1]]
        declarations=[body[i] for i in ids[:-1]]
        # Keep decorators on the concrete body. They can alter runtime behavior
        # and still disqualify a function from automatic relocation.
        markers=(d.func if isinstance(d,ast.Call) else d for d in actual.decorator_list)
        if (not placeholder(actual) and all(map(stub,declarations)) and
                not any(getattr(d,"id",getattr(d,"attr",""))=="overload" for d in markers)):
            result[actual]=declarations
    return result


def extract(path, text, definitions=None):
    """Call order is syntax traversal order, not a runtime timeline."""
    tree = ast.parse(text, filename=path)
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    module = module_name(path)
    package = module if path.endswith("__init__.py") else module.rpartition(".")[0]
    found = []
    occurrences = Counter()
    overloads = overload_groups(tree.body)
    declarations = {fn for rows in overloads.values() for fn in rows}
    aliases = imports(tree.body, package)
    if definitions is not None:
        for stmt in tree.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        definitions.setdefault(join(module, target.id), []).append(ast.dump(stmt))

    def scan(body, prefix, owner, local):
        for item in body:
            if isinstance(item, ast.ClassDef):
                qual = join(prefix, item.name)
                scan(item.body, qual, qual, local)
            elif isinstance(item, FUNCTIONS):
                if item in declarations:
                    continue
                qual = join(prefix, item.name)
                occurrences[qual] += 1
                suffix = "" if occurrences[qual] == 1 else f"@{item.lineno}"
                args = ast.unparse(item.args)
                inner = bindings(item.body, local, module, qual + ".<locals>", package, item.args)
                visitor = Calls(module, owner, inner)
                skip = 1 if ast.get_docstring(item) is not None else 0
                for stmt in item.body[skip:]:
                    visitor.visit(stmt)
                start = min([item.lineno] + [d.lineno for d in item.decorator_list])
                body = item.body[skip:]
                simple = (len(body)==1 and isinstance(body[0], ast.Expr)
                          and isinstance(body[0].value, ast.Call) and not item.decorator_list
                          and not owner and not isinstance(item, ast.AsyncFunctionDef))
                control = project(body, visitor.ordinals)
                reached = {i for s in control["steps"] for i in s["sites"]} | set(control["opaque_sites"])
                inactive = set(visitor.inactive)
                if not control["truncated"]:
                    inactive.update(set(visitor.ordinals.values()) - reached)
                if inactive:
                    control["inactive"] = sorted(inactive)
                    for order in inactive:
                        visitor.calls[order-1]["inactive"] = True
                references = set()
                for name in visitor.loaded:
                    root, _, attr = name.partition(".")
                    references.add(join(aliases.get(root, join(module,root)), attr))
                found.append(dict(id=f"{path}::{qual}{suffix}", path=path, name=item.name,
                                  qual=qual, symbol=join(module, qual), line=item.lineno,
                                  start=start, end=item.end_lineno, signature=f"{qual}({args})",
                                  doc=(ast.get_docstring(item) or "")[:500],
                                  source="\n".join(lines[start - 1:item.end_lineno]),
                                  contract=extract_contract(item, owner), calls=visitor.calls,
                                  control=control, references=sorted(references),
                                  terms=visitor.terms, forwarder=simple))
                if item in overloads:
                    found[-1]["contract"]["overloads"]=[
                        dict(line=stub.lineno,signature=ast.unparse(stub)) for stub in overloads[item]]
                scan(item.body, qual + ".<locals>", "", visitor.aliases)

    scan(tree.body, "", "", bindings(tree.body, {}, module, "", package))
    return found
