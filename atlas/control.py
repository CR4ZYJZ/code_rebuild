"""A bounded control-flow projection. References reuse parser call-site ordinals."""
import ast

LIMIT = 80
MAX_CALLS = 16


def project(body, ordinals):
    steps = []
    opaque_sites = []
    truncated = False

    def block(items, pending):
        nonlocal truncated
        for stmt in items:
            if not pending and steps:
                break
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            for row, branch in pending:
                if row is not None:
                    steps[row]["next"][branch] = len(steps)
            here = len(steps)
            if here >= LIMIT - 1:
                truncated = True
                steps.append(dict(kind="limit", text="超出展示范围", line=stmt.lineno, sites=[], next=[]))
                return []
            part = stmt
            if isinstance(stmt, ast.If):
                kind, part = "branch", stmt.test
            elif isinstance(stmt, ast.Return):
                kind = "return"
            elif isinstance(stmt, ast.Raise):
                kind = "raise"
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Expr, ast.Pass, ast.Delete)):
                kind = "call" if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) else "action"
            else:
                kind = "opaque"
            opaque = kind == "opaque"
            if opaque:
                opaque_sites.extend(ordinals[n] for n in ast.walk(stmt) if n in ordinals)
            text = type(stmt).__name__ if opaque else ast.unparse(part)
            sites = [] if opaque else sorted(ordinals[n] for n in ast.walk(part) if n in ordinals)
            if len(sites) > MAX_CALLS:
                truncated = True
            step = dict(kind=kind, text=text[:500], line=stmt.lineno, sites=sites[:MAX_CALLS], next=[])
            step["direct"] = isinstance(part, ast.Call) or kind == "call"
            steps.append(step)
            if kind == "branch":
                step["next"] = [None, None]
                yes = block(stmt.body, [(here, 0)])
                if len(steps) >= LIMIT:
                    # Remaining destinations are unknown, never redirect them to normal completion.
                    for row, branch in yes + [(here, 1)]:
                        steps[row]["next"][branch] = LIMIT - 1
                    return []
                pending = yes + block(stmt.orelse, [(here, 1)])
                if len(steps) >= LIMIT:
                    for row, branch in pending:
                        steps[row]["next"][branch] = LIMIT - 1
                    return []
            elif kind in ("return", "raise"):
                return []
            else:
                step["next"] = [None]
                pending = [(here, 0)]
        return pending

    block(body, [(None, 0)])
    return dict(steps=steps, truncated=truncated, opaque_sites=sorted(opaque_sites))
