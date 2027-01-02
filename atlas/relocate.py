"""Plan an approved group under its common importable package. No target imports."""
import ast
from pathlib import Path

from . import curation,sandbox
from .snapshot import current


def _root(original,path):
    folder=Path(path).parent
    if folder==Path("."):
        return folder
    if (folder/"__init__.py").as_posix() not in original:
        raise sandbox.Unsupported("需要连续的普通 Python 包，不能跨越命名空间包")
    while folder!=Path(".") and (folder.parent/"__init__.py").as_posix() in original:
        folder=folder.parent
    return folder


def boundary(index,original,keys,module,parts):
    paths={index.node(k)["path"] for k in keys}
    roots={_root(original,p) for p in paths}
    if len(roots)!=1:
        raise sandbox.Unsupported("多个独立导入根没有共同的普通 Python 包")
    base=next(iter(roots))
    sources={}
    for path in sorted(paths):
        parent=Path(path).parent
        depth=len(parent.relative_to(base).parts)
        if depth:
            doc=ast.parse(original[path])
            for node in ast.walk(doc):
                if ((isinstance(node,ast.Name) and node.id=="__package__" and isinstance(node.ctx,ast.Store))
                        or (isinstance(node,ast.Constant) and node.value=="__main__")):
                    raise sandbox.Unsupported("含脚本入口或包名改写，无法保证跨目录相对导入")
        sources[path]=depth
    names={"_atlas_"+module+"__"+part for part in parts.values()}
    existing={p.name.casefold() for p in (index.root/base).iterdir()}
    if any(name in existing or name+".py" in existing for name in names):
        raise sandbox.Unsupported("目标包目录或同名文件已占用")
    return dict(base=base.as_posix(),sources=sources,moved=sum(bool(sources[index.node(k)["path"]]) for k in keys),
                ports=[],strategy="wrapper-late-binding/1")


def ports(index,original,dependencies):
    """A syntactic inventory. The wrapper always resolves the original binding at use time."""
    modules={}
    result=[]
    for key,names in sorted(dependencies.items()):
        n=index.node(key)
        path=n["path"]
        if path not in modules:
            declarations={}
            for stmt in ast.parse(original[path]).body:
                if isinstance(stmt,(ast.Import,ast.ImportFrom)):
                    for item in stmt.names:
                        symbol=item.asname or item.name.split(".")[0]
                        declarations.setdefault(symbol,[]).append(("import",stmt.lineno))
                elif isinstance(stmt,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                    declarations.setdefault(stmt.name,[]).append(("definition",stmt.lineno))
                elif isinstance(stmt,(ast.Assign,ast.AnnAssign)):
                    for target in stmt.targets if isinstance(stmt,ast.Assign) else [stmt.target]:
                        if isinstance(target,ast.Name):
                            declarations.setdefault(target.id,[]).append(("binding",stmt.lineno))
            modules[path]=declarations
        for symbol in names:
            entries=modules[path].get(symbol,[])
            kind=entries[0][0] if len(entries)==1 else ("multiple" if entries else "runtime")
            result.append(dict(source=key,path=path,symbol=symbol,kind=kind,lines=[n for _,n in entries],
                               parameter="_atlas_get_"+symbol))
    return result


def package(index,group,stamp,module,parts,preview=None):
    with index.db:
        index.db.execute("BEGIN" if preview is None else "BEGIN IMMEDIATE")
        current(index)
        if (type(group)!=int or not stamp or stamp!=curation.state(index)["stamp"]
                or not isinstance(parts,dict) or not isinstance(module,str)):
            raise ValueError("Review changed or invalid assignment")
        item=curation.approved(index,group)
        args=(index,item["entry"],item["keys"],module)
        if preview is None:
            return sandbox._prepare(*args,business=item,parts=parts,shared=True)[0]
        return sandbox._create(*args,preview,business=item,parts=parts,shared=True)
