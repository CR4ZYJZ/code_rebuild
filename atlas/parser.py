"""Static Python evidence. Never import a module from the target."""
import ast
from collections import Counter
from pathlib import PurePosixPath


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


class Calls(ast.NodeVisitor):
    def __init__(self, module, owner, aliases, fn):
        self.module, self.owner, self.aliases = module, owner, aliases
        self.shadow = {arg.arg for arg in ast.walk(fn.args) if isinstance(arg, ast.arg)}
        self.guards = []
        self.calls = []

    def visit_FunctionDef(self, node):
        # A nested body has its own caller identity.
        self.shadow.add(node.name)

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self.shadow.add(node.id)

    def visit_Call(self, node):
        self.generic_visit(node)
        expression = ast.unparse(node.func)
        root, dot, tail = expression.partition(".")
        target = ""
        if all(part.isidentifier() for part in expression.split(".")):
            if root in ("self", "cls") and dot and self.owner:
                target = join(self.module, self.owner, tail)
            elif root not in self.shadow:
                if root in self.aliases:
                    target = join(self.aliases[root], tail)
                else:
                    target = join(self.module, expression)
        self.calls.append(dict(expression=expression, symbol=target, line=node.lineno,
                               order=len(self.calls) + 1, condition=" ∧ ".join(self.guards)))

    def branch(self, body, condition):
        self.guards.append(condition)
        for stmt in body:
            self.visit(stmt)
        self.guards.pop()

    def visit_If(self, node):
        self.visit(node.test)
        test = ast.unparse(node.test)
        self.branch(node.body, test)
        self.branch(node.orelse, f"not ({test})")

    def visit_IfExp(self, node):
        self.visit(node.test)
        test = ast.unparse(node.test)
        self.branch([node.body], test)
        self.branch([node.orelse], f"not ({test})")

    def visit_ExceptHandler(self, node):
        self.branch(node.body, "except " + (ast.unparse(node.type) if node.type else "*"))


def extract(path, text):
    """Call order is syntax traversal order, not a runtime timeline."""
    tree = ast.parse(text, filename=path)
    lines = text.splitlines()
    module = module_name(path)
    package = module if path.endswith("__init__.py") else module.rpartition(".")[0]
    found = []
    occurrences = Counter()

    def scan(body, prefix, owner, aliases):
        local = {**aliases, **imports(body, package)}
        for item in body:
            if isinstance(item, ast.ClassDef):
                qual = join(prefix, item.name)
                scan(item.body, qual, qual, local)
            elif isinstance(item, FUNCTIONS):
                qual = join(prefix, item.name)
                occurrences[qual] += 1
                suffix = "" if occurrences[qual] == 1 else f"@{item.lineno}"
                args = ast.unparse(item.args)
                visitor = Calls(module, owner, {**local, **imports(item.body, package)}, item)
                for stmt in item.body:
                    visitor.visit(stmt)
                start = min([item.lineno] + [d.lineno for d in item.decorator_list])
                found.append(dict(id=f"{path}::{qual}{suffix}", path=path, name=item.name,
                                  qual=qual, symbol=join(module, qual), line=item.lineno,
                                  start=start, end=item.end_lineno, signature=f"{qual}({args})",
                                  doc=(ast.get_docstring(item) or "")[:500],
                                  source="\n".join(lines[start - 1:item.end_lineno]),
                                  calls=visitor.calls))
                scan(item.body, qual + ".<locals>", "", visitor.aliases)

    scan(tree.body, "", "", {})
    return found
