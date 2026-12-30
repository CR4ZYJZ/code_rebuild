"""Versioned feature packages. Recover logical calls from the actual implementation AST."""
import ast
import copy
import io
import json
from pathlib import PurePosixPath
import symtable
import tokenize

from .parser import extract
from .registry import fingerprint


def manifests(index,module,mapping,dependencies):
    groups = {}
    for key,implementation in mapping.items():
        path,name = implementation.split("::")
        folder = PurePosixPath(path).parent
        node = index.node(key)
        items = groups.setdefault(folder,{})
        items[key] = dict(uid="fn-"+fingerprint(key)[:24],entry=node["signature"],
                          handler=name,dependencies=dependencies[key],contract=node["contract"],
                          revision=node["revision"],source=fingerprint(node["source"]))
    result = {}
    for folder,nodes in groups.items():
        data = dict(format="feature/1",module=module,language="python",implementation="handler.py",
                    snapshot=index.stats["snapshot"],nodes=nodes)
        result[(folder/"node.json").as_posix()] = data
    return result


class UndoBindings(ast.NodeTransformer):
    """A getter is supplied by the original wrapper. Its result represents one global read."""
    def __init__(self,names):
        self.names = {"_atlas_get_"+n:n for n in names}

    def visit_Call(self,node):
        if isinstance(node.func,ast.Name) and node.func.id in self.names:
            if node.args or node.keywords:
                raise ValueError("Invalid dependency call")
            return ast.copy_location(ast.Name(self.names[node.func.id],ast.Load()),node)
        return self.generic_visit(node)

    def visit_Name(self,node):
        if node.id.startswith("_atlas_"):
            raise ValueError("Indirect or shadowed dependency")
        return node


def layout(source,path):
    encoded = source.encode("utf8")
    if tokenize.detect_encoding(io.BytesIO(encoded).readline)[0]!="utf-8":
        raise ValueError("Use UTF-8 for implementation files")
    compile(encoded,path,"exec",dont_inherit=True)
    tree = ast.parse(source)
    items = tree.body[int(ast.get_docstring(tree) is not None):]
    if not all(isinstance(fn,ast.FunctionDef) and not fn.decorator_list for fn in items):
        raise ValueError("Unknown module structure")
    names = {fn.name:fn for fn in items}
    if len(names)!=len(items):
        raise ValueError("Duplicate definition")
    tables = symtable.symtable(source,path,"exec").get_children()
    if any(table.get_globals() for table in tables):
        raise ValueError("Undeclared dependency")
    return names,{t.get_name():set(t.get_locals()) for t in tables}


def materialize(index,original,documents,handlers,expected=None):
    """Overlay extracted bodies on original modules for alias and receiver resolution."""
    from .sandbox import locate, FORBIDDEN
    by_path, nodes, contracts = {},{},{}
    for file,data in documents.items():
        path = str(PurePosixPath(file).with_name("handler.py"))
        source = handlers[path]
        implementations,local_names = layout(source,path)
        if set(implementations)!={v["handler"] for v in data["nodes"].values()}:
            raise ValueError("Implementation mapping changed")
        for key,item in data["nodes"].items():
            fn = implementations[item["handler"]]
            if local_names[fn.name].intersection(item["dependencies"]):
                raise ValueError("Recovered dependency shadowed by a local")
            signature = fingerprint([ast.dump(fn.args),ast.unparse(fn.returns) if fn.returns else None,
                                     [ast.dump(p) for p in getattr(fn,"type_params",[])]])
            if expected and signature!=expected[key]["signature"]:
                raise ValueError("Handler signature changed")
            body = [UndoBindings(item["dependencies"]).visit(copy.deepcopy(s)) for s in fn.body]
            if any(isinstance(n,FORBIDDEN) for s in body for n in ast.walk(s)):
                raise ValueError("Unsupported implementation")
            uid = item["uid"]
            unit = index.node(key)
            file = unit["path"]
            if file not in by_path:
                by_path[file] = ast.parse(original[file])
            origin,_,_ = locate(file,original[file].decode("utf8"),unit)
            if expected is None and ast.dump(ast.Module(body,[]))!=ast.dump(ast.Module(origin.body,[])):
                raise ValueError("Body round trip mismatch")
            old = next(n for n in ast.walk(by_path[file])
                       if isinstance(n,ast.FunctionDef) and n.lineno==origin.lineno)
            old.body = body
            contracts[key] = unit
            nodes[key] = dict(uid=uid,handler=item["handler"],line=fn.lineno,signature=signature,
                              body=fingerprint(ast.dump(fn)),source=ast.get_source_segment(source,fn))
    for path,module in by_path.items():
        projected = extract(path,ast.unparse(module))
        for n in projected:
            key = n["id"]
            if key not in nodes:
                continue
            calls = []
            for call in n["calls"]:
                targets = index.db.execute("SELECT id FROM nodes WHERE symbol=? LIMIT 2",
                                           (call["symbol"],)).fetchall() if call["symbol"] else []
                calls.append(dict(expression=call["expression"],order=call["order"],arguments=call["arguments"],
                                  condition=call["condition"],target=targets[0][0] if len(targets)==1 else None))
            nodes[key].update(calls=calls,writes=n["contract"]["writes"],raises=n["contract"]["raises"],
                              output=n["contract"]["output"],entry=contracts[key]["signature"])
            if expected is None and [c["expression"] for c in calls]!=[c["expression"] for c in contracts[key]["calls"]]:
                raise ValueError("Call round trip mismatch")
    if not all("calls" in item for item in nodes.values()):
        raise ValueError("Incomplete graph")
    return nodes


def package(index,module,original,code,mapping,dependencies,expected=None):
    docs = manifests(index,module,mapping,dependencies)
    nodes = materialize(index,original,docs,code,expected)
    for file,doc in docs.items():
        for key,item in doc["nodes"].items():
            item["observed"] = {k:v for k,v in nodes[key].items() if k!="source"}
        code[file] = json.dumps(doc,ensure_ascii=False,indent=2)+"\n"
    return nodes
