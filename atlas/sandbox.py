"""Graph-selected extraction into a new Python-only review tree. Never execute target code."""
import ast
import copy
import difflib
import io
import json
from pathlib import Path
import re
import symtable
import tempfile
import textwrap

from . import features, memory, versions
from .index import digest, is_link
from .parser import overload_groups
from .registry import fingerprint
from .snapshot import consistent, current


class Unsupported(Exception):
    pass


FORBIDDEN = (ast.Global, ast.Nonlocal, ast.Yield, ast.YieldFrom, ast.Lambda,
             ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ImportFrom, ast.Import,
             ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
REFLECTIVE = {"self.__class__", "super", "__class__", "locals", "globals", "vars", "dir", "eval", "exec",
              "inspect", "__import__", "currentframe", "_getframe", "f_globals", "f_locals", "stack"}


def from_draft(index,snapshot,epoch,state):
    if not isinstance(state.get("events"),list) or any(
            not isinstance(e,dict) or e.get("kind")!="move" for e in state["events"]):
        raise ValueError("Only graph moves may enter extraction")
    view = versions.replay(index,snapshot,epoch,state)
    modules = set(view["moves"].values())
    if len(modules)!=1:
        raise ValueError("Select one feature per extraction")
    return dict(key=view["key"],keys=sorted(view["moves"]),module=modules.pop())


def tree(index):
    result = {}
    for name,stamp in index.db.execute("SELECT path,hash FROM files ORDER BY path"):
        file = index.root/name
        if (file.resolve()!=file or not file.resolve().is_relative_to(index.root)
                or is_link(file) or file.suffix!=".py" or not file.is_file()):
            raise ValueError("Invalid file")
        data = file.read_bytes()
        if digest(data)!=stamp:
            raise ValueError("Source changed")
        result[name] = data
    return result


def locate(path,source,node):
    module = ast.parse(source)
    name = node["qual"].split(".")
    if len(name)>2 or not all(part.isidentifier() and part.isascii() for part in name):
        raise Unsupported("仅支持顶层函数和普通类方法")
    table = symtable.symtable(source,path,"exec")
    owner = module
    for part in name:
        found = [s for s in owner.body if getattr(s,"name",None)==part]
        if len(found)>1 and owner is module and found[-1] in overload_groups(module.body):
            found=found[-1:]
        if len(found)!=1:
            raise Unsupported("同名或条件定义需要核验")
        owner = found[0]
        tables = [v for v in table.get_children() if v.get_lineno()==owner.lineno and v.get_name()==part]
        if len(tables)!=1:
            raise Unsupported("无法唯一定位词法作用域")
        table = tables[0]
        if part!=name[-1] and not isinstance(owner,ast.ClassDef):
            raise Unsupported("暂不拆分闭包")
    fn = owner
    if not isinstance(fn,ast.FunctionDef) or fn.decorator_list or fn.lineno!=node["line"]:
        raise Unsupported("不支持装饰器、异步函数或重复定义")
    if fn.name.startswith("__") or getattr(fn,"type_params",None) or table.get_frees():
        raise Unsupported("特殊方法、泛型或闭包")
    # Allow the path protocol only as a direct zero-argument call on a parameter.
    paths={call.func for call in ast.walk(fn) if isinstance(call,ast.Call)
           and isinstance(call.func,ast.Attribute) and call.func.attr=="__fspath__"
           and isinstance(call.func.value,ast.Name) and call.func.value.id in table.get_parameters()
           and not call.args and not call.keywords}
    for stmt in fn.body:
        for item in ast.walk(stmt):
            if item in paths:
                continue
            identifier = getattr(item,"id",getattr(item,"attr",""))
            if (isinstance(item,FORBIDDEN) or identifier in REFLECTIVE
                    or identifier.startswith(("__","_atlas_"))):
                raise Unsupported("含嵌套作用域、动态反射、私有名称或生成器")
    params = list(table.get_parameters())
    if any(p.startswith(("__","_atlas_")) for p in params):
        raise Unsupported("参数名称与私有绑定冲突")
    external = sorted(table.get_globals())
    if any(not x.isascii() for x in external):
        raise Unsupported("全局依赖需要单独核验")
    return fn, params, external


class LateBindings(ast.NodeTransformer):
    def __init__(self,names):
        self.names = set(names)

    def visit_Name(self,node):
        if isinstance(node.ctx,ast.Load) and node.id in self.names:
            return ast.copy_location(ast.Call(ast.Name("_atlas_get_"+node.id,ast.Load()),[],[]),node)
        return node


def physical_lines(source):
    # Python line numbers only advance on CR, LF and CRLF, even in literals.
    return io.StringIO(source,newline="").readlines()


def transfer(source,path,node,module,base=None):
    fn, params, deps = locate(path,source,node)
    parts = fn.name.strip("_").split("_")
    stem = Path(path).stem.strip("_").lower() or "module"
    name = parts[0]+"".join(s[:1].upper()+s[1:] for s in parts[1:])+"_"+stem
    if fn.name.startswith("_"):
        name = "private"+name[:1].upper()+name[1:]
    if not name.isidentifier() or not name.isascii():
        raise Unsupported("无法生成实现名称")
    folder = Path(path).parent
    package = Path(base) if base is not None else folder
    levels = len(folder.relative_to(package).parts)
    file = (package/module/"handler.py").as_posix()
    call = params+["_atlas_get_"+d+"=lambda: "+d for d in deps]
    bindings = (", *, "+", ".join("_atlas_get_"+d for d in deps)) if deps else ""
    if not params:
        bindings = bindings.removeprefix(", ")
    helper = ast.parse("def "+name+"("+", ".join(params)+bindings+"):\n    pass").body[0]
    helper.body = [LateBindings(deps).visit(copy.deepcopy(s)) for s in fn.body]
    implementation = ast.unparse(helper)
    if len(implementation.partition("\n")[0])>92:
        signature = params+(["*"]+["_atlas_get_"+d for d in deps] if deps else [])
        implementation = ("def "+name+"(\n    "+",\n    ".join(signature)+",\n):\n"
                          +implementation.split("\n",1)[1])
    if ast.dump(ast.parse(implementation).body[0])!=ast.dump(helper):
        raise Unsupported("实现语法往返校验失败")
    doc = fn.body[:1] if ast.get_docstring(fn) is not None else []
    arguments = ", ".join(call)
    if len(arguments)>68:
        arguments = "\n    "+",\n    ".join(call)+",\n"
    binding = f"{module}.handler import {name} as _atlas_impl"
    body = (f"if __package__:\n    from .{binding}\nelse:\n    from {binding}\n"
            f"return _atlas_impl({arguments})")
    if levels:
        body = "from "+"."*(levels+1)+binding+f"\nreturn _atlas_impl({arguments})"
    statements = fn.body[len(doc):]
    fn.body = doc+ast.parse(body).body
    code = ast.unparse(fn)
    if ast.dump(ast.parse(code).body[0])!=ast.dump(fn):
        raise Unsupported("入口语法往返校验失败")
    lines = physical_lines(source)
    original = lines[fn.lineno-1]
    indentation = original[:len(original)-len(original.lstrip())]
    wrapper = textwrap.indent(code,indentation)
    if statements:
        at = statements[0].lineno-1
        prefix = lines[at].encode("utf8")[:statements[0].col_offset].decode("utf8")
        if prefix.isspace():
            wrapper = "".join(lines[fn.lineno-1:at])+textwrap.indent(body,prefix)
    return dict(file=file,name=name,start=fn.lineno,end=fn.end_lineno,implementation=implementation,
                wrapper=wrapper,dependencies=deps,expected=fn)


def slot(path,module,split):
    folder=Path(path).parent
    if not split:
        return folder.parent.as_posix()
    prefix="_atlas_"+module+"__"
    if not folder.name.startswith(prefix):
        raise ValueError("Unexpected part")
    return (folder.parent/folder.name[len(prefix):]).as_posix()


def _prepare(index,key,keys,module,prior=None,business=None,parts=None,shared=False):
    if prior:
        business=prior["plan"].get("business")
        parts=prior["plan"].get("parts")
        shared="relocation" in prior["plan"]
    if parts is not None and (not business or set(parts)!=set(keys)
            or any(not isinstance(v,str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,29}",v)
                   for v in parts.values()) or (not shared and len(set(parts.values()))<2)):
        raise ValueError("Each reviewed function needs one valid part")
    if (not isinstance(keys,list) or not 1<=len(keys)<=24 or not all(isinstance(k,str) for k in keys)
            or len(keys)!=len(set(keys)) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}",module)):
        raise ValueError("Invalid selection")
    allowed = {n["id"] for n in index.graph(key,"both",3,75)["nodes"]}
    if (not shared and not set(keys)<=allowed) or not index.matches_disk():
        raise ValueError("Unrelated or modified source")
    original = tree(index)
    destination = "_atlas_"+module
    protected = memory.frozen(index,keys)
    blocked,code,helpers,rewrites,dependencies,mapping = [],{},{},{},{},{}
    existing = {p.casefold() for p in original}
    move = None
    if shared:
        if not business or set(business["keys"])!=set(keys) or not parts:
            raise ValueError("Missing approved relocation")
        from . import relocate
        try:
            move = relocate.boundary(index,original,keys,module,parts)
        except Unsupported as exc:
            blocked.append(dict(id=key,reason=str(exc)))
    for uid in sorted(keys) if not blocked else []:
        node = index.node(uid)
        path = node["path"]
        try:
            if uid in protected:
                raise Unsupported("已确认的冻结约束，需先复核工程记忆")
            raw = original[path]
            source = raw.decode("utf8")
            item = transfer(source,path,node,destination+("__"+parts[uid] if parts else ""),
                            move["base"] if move else None)
            file = item["file"]
            base = Path(file).parent.as_posix().casefold()
            if (base+".py" in existing or any(p.startswith(base+"/") for p in existing)
                    or any(n.casefold()==item["name"].casefold() for n in helpers.get(file,{}))):
                raise Unsupported("目标模块或实现名称已占用")
            if Path(path).parent!=Path(".") and (Path(path).parent/"__init__.py").as_posix() not in original:
                raise Unsupported("需要普通 Python 包，暂不处理命名空间包")
            helpers.setdefault(file,{})[item["name"]] = item["implementation"]
            rewrites.setdefault(path,[]).append(item)
            mapping[uid] = file+"::"+item["name"]
            dependencies[uid] = item["dependencies"]
        except (Unsupported,SyntaxError,UnicodeError,RecursionError) as exc:
            blocked.append(dict(id=uid,reason=str(exc) if isinstance(exc,Unsupported) else "仅支持可核验的 UTF-8 源码"))
    if index.stats["warnings"]:
        blocked.append(dict(id=key,reason="源项目存在未解析文件"))
    nodes = {}
    links = prior.get("links",[]) if prior else []
    if not blocked:
        for path,items in rewrites.items():
            lines = physical_lines(original[path].decode("utf8"))
            for item in sorted(items,key=lambda item:-item["start"]):
                lines[item["start"]-1:item["end"]] = [item["wrapper"]+"\n"]
            code[path] = "".join(lines)
        for name,functions in helpers.items():
            code[Path(name).with_name("__init__.py").as_posix()] = '"""Feature package."""\n'
            code[name] = '"""Extracted implementations. Public entry points stay in the source modules."""\n\n\n' + \
                         "\n\n\n".join(functions.values())+"\n"
            if prior:
                code[name] = prior["handlers"][slot(name,module,parts)]
        try:
            nodes = features.package(index,module,original,code,mapping,dependencies,
                                     prior["nodes"] if prior else None)
            if move:
                move["ports"]=relocate.ports(index,original,dependencies)
            if business:
                for name in [k for k in code if k.endswith("/node.json")]:
                    manifest=json.loads(code[name])
                    manifest["business"]=business
                    if move:
                        manifest["relocation"]=dict(move,ports=[p for p in move["ports"]
                                                               if p["source"] in manifest["nodes"]])
                    if parts:
                        manifest["part"]=parts[next(iter(manifest["nodes"]))]
                    code[name]=json.dumps(manifest,ensure_ascii=False,indent=2)+"\n"
            if prior and nodes!=prior["nodes"]:
                raise ValueError
            if links:
                from .links import attach
                attach(code,links,mapping,nodes,dependencies)
        except (KeyError,TypeError,Unsupported,ValueError,SyntaxError,RecursionError):
            blocked.append(dict(id=key,reason="实现、依赖或调用图未通过往返核验"))
            code.clear()
    changes = []
    for path,text in sorted(code.items()):
        try:
            if path.endswith(".py"):
                compile(text.encode("utf8"),path,"exec",dont_inherit=True)
            if path in rewrites:
                expected = ast.parse(original[path])
                functions = {s.lineno:s for s in ast.walk(expected) if isinstance(s,ast.FunctionDef)}
                for item in rewrites[path]:
                    functions[item["start"]].body = item["expected"].body
                if ast.dump(expected)!=ast.dump(ast.parse(text.encode("utf8"))):
                    raise Unsupported
        except (KeyError,Unsupported,SyntaxError,UnicodeError,RecursionError):
            blocked.append(dict(id=key,reason="候选文件编译或改写范围核验失败"))
            changes.clear()
            break
        old = original.get(path,b"").decode("utf8")
        changes.extend(difflib.unified_diff([line.rstrip("\r\n") for line in physical_lines(old)],
                       [line.rstrip("\r\n") for line in physical_lines(text)],
                       fromfile="a/"+path if path in original else "/dev/null",tofile="b/"+path,lineterm=""))
    diff = "\n".join(changes)+("\n" if changes else "")
    plan = dict(key=key,keys=sorted(keys),module=module,snapshot=index.stats["snapshot"],epoch=index.stats["epoch"],
                mapping=mapping,dependencies=dependencies,blocked=blocked,diff=diff,
                files=len(original),changed=sorted(code),executed=False)
    plan.update(links=links,origin=prior["parent"] if prior else None)
    if business:
        plan["business"]=business
    if parts:
        plan["parts"]=parts
        folders={k:Path(address.split("::")[0]).parent.as_posix() for k,address in mapping.items()}
        plan["packages"]=sorted(set(folders.values()))
        plan["crossings"]=[]
        for k in sorted(nodes):
            inactive=index.node(k)["control"].get("inactive",[])
            for call in nodes[k]["calls"]:
                target=call["target"]
                if (target in folders and folders[k]!=folders[target] and call["order"] not in inactive):
                    plan["crossings"].append(dict(source=k,target=target,order=call["order"],
                        before=parts[k],after=parts[target],source_package=folders[k],target_package=folders[target]))
        if not blocked:
            from .migration import schedule
            plan["migration"]=schedule(plan["packages"],plan["crossings"])
    if move:
        plan["relocation"]=move
    if prior and "arrangement" in prior:
        plan["arrangement"] = prior["arrangement"]
    plan["stamp"] = fingerprint(plan)
    return plan,original,code,nodes


@consistent
def preview(index,key,keys,module):
    return _prepare(index,key,keys,module)[0]


def create(index,key,keys,module,stamp):
    return _create(index,key,keys,module,stamp)


def _create(index,key,keys,module,stamp,prior=None,business=None,parts=None,shared=False):
    with index.db:
        if not index.db.in_transaction:
            index.db.execute("BEGIN IMMEDIATE")
        current(index)
        plan,original,code,nodes = _prepare(index,key,keys,module,prior,business,parts,shared)
        if plan["blocked"] or plan["stamp"]!=stamp:
            raise ValueError("Preview changed or blocked")
        parent = index.cache/"sandboxes"
        if parent.resolve()!=parent or parent.resolve().is_relative_to(index.root):
            raise ValueError("Output must be outside source")
        parent.mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix=module+"-",dir=parent))
        hashes = {}
        for name,content in original.items():
            if name not in code:
                code[name] = content
        for label,files in (("baseline",original),("candidate",code)):
            digests = {}
            for name,data in files.items():
                if isinstance(data,str):
                    data = data.encode("utf8")
                path = folder/label/name
                path.parent.mkdir(exist_ok=True,parents=True)
                with path.open("xb") as handle:
                    handle.write(data)
                digests[name] = digest(path.read_bytes())
                if digests[name]!=digest(data):
                    raise ValueError("Copy mismatch")
            hashes[label] = fingerprint(digests)
        if not index.matches_disk() or hashes["baseline"]!=plan["snapshot"]:
            raise ValueError("Source changed during copy")
        (folder/"change.diff").write_bytes(plan.pop("diff").encode("utf8"))
        plan.update(hashes=hashes,status="review",format="sandbox/2",job=folder.name,
                    parent=prior["parent"] if prior else None)
        (folder/"manifest.json").write_bytes((json.dumps(plan,ensure_ascii=False,indent=2)+"\n").encode())
        record = dict(plan=plan,nodes=nodes,files=digests)
        if plan["links"]:
            record["clean_handlers"] = prior["handlers"]
        index.db.execute("INSERT INTO sandbox_graphs(job,revision,record) VALUES(?,1,?)",
                         (folder.name,json.dumps(record)))
        if prior and "experience" in prior:
            from .learning import capture
            capture(index,folder.name,prior["experience"])
    return dict(**plan,directory=str(folder))
