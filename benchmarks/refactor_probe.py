"""Run only via refactor_run on its two pinned fixtures and generated copies."""
import inspect
import ast
import importlib
import json
import sys
import textwrap
from pathlib import Path


def locations(implementations):
    """Label executable lines by statement position inside each logical function."""
    tables = {}
    for key,fn in implementations.items():
        lines,start = inspect.getsourcelines(fn)
        definition = ast.parse(textwrap.dedent("".join(lines))).body[0]
        lookup = {}
        def visit(item,address):
            if isinstance(item,(ast.stmt,ast.ExceptHandler)):
                lookup[start+item.lineno-1] = key+"@"+address+"."+type(item).__name__
            for field in ("body","orelse","handlers","finalbody"):
                for ordinal,child in enumerate(getattr(item,field,[])):
                    visit(child,address+"."+field+str(ordinal))
        for i,item in enumerate(definition.body):
            visit(item,str(i))
        tables[fn.__code__] = lookup
    return tables


FORWARDERS = {}
HITS = []


def observe(functions, invoke, tables=None,observe_direct=False):
    ids = {fn.__code__:name for name,fn in functions.items()}
    trace = []
    direct = []
    sites = []
    owners = {code:next(iter(lines.values())).split("@")[0] for code,lines in (tables or {}).items()
              if observe_direct and lines}
    branches = []

    def log(frame,event,_arg):
        if event=="call" and frame.f_code in ids:
            trace.append(ids[frame.f_code])
            if frame.f_back and frame.f_back.f_code in owners:
                direct.append([owners[frame.f_back.f_code],ids[frame.f_code]])
                sites.append(frame.f_back.f_lineno)
        if event=="call" and frame.f_code in FORWARDERS:
            HITS.append(FORWARDERS[frame.f_code])

    def watch(frame,event,arg):
        lines = tables.get(frame.f_code)
        if not lines:
            return None
        if event=="line" and frame.f_lineno in lines:
            branches.append(lines[frame.f_lineno])
        return watch

    if tables:
        sys.settrace(watch)
    sys.setprofile(log)
    try:
        result = invoke()
        error = None
    except Exception as exc:
        result = type(exc).__name__
        error = dict(type=type(exc).__name__,message=str(exc))
    finally:
        sys.setprofile(None)
        if tables:
            sys.settrace(None)
    data = dict(trace=trace,result=result,exception=error)
    if tables:
        data.update(branches=branches)
        if observe_direct:
            data["direct"]=direct
            data["sites"]=sites
    return data


def ticket(functions,case,tables=None,observe_direct=False):
    name,decision,mode,_ = case
    ticket = dict(team=1,status="pending",history=[],outbox=[])
    reviewer = dict(team=1,id=7,roles=["reviewer"])
    if mode=="role":
        reviewer["roles"] = []
    elif mode=="team":
        reviewer["team"] = 2
    elif mode=="missing_roles":
        del reviewer["roles"]
    elif mode.startswith("missing_"):
        del ticket[mode[8:]]
    elif mode=="prior":
        ticket["history"].append((4,"pending"))
    run = functions["review.py::review_ticket"]
    row = observe(functions,lambda:run(ticket,reviewer,decision),tables,observe_direct)
    return dict(row,case=name,state=ticket,reviewer=reviewer)


def django_case(functions,case,tables=None,observe_direct=False):
    from django.core.paginator import Paginator
    name,method,value,total,orphans,allow,_ = case
    items = list(range(total))
    pages = Paginator(items,4,orphans=orphans,allow_empty_first_page=allow)
    state = dict(input=items)

    def invoke():
        page = getattr(pages,method)(value)
        state.update(page=list(page),total=pages.num_pages,previous=page.has_previous(),
                     next=page.has_next(),owner=page.paginator is pages)
        return page.number

    return dict(observe(functions,invoke,tables,observe_direct),case=name,state=state)


def main():
    project = sys.argv[1]
    root = Path.cwd()
    sys.path[:0] = [str(root),*sys.argv[2:]]

    def restrict(event,args):
        if event.startswith(("socket.","subprocess.","os.system","os.exec","os.spawn")):
            raise RuntimeError("External effects disabled during probe")

    sys.addaudithook(restrict)
    spec = json.load(sys.stdin)
    if project=="tickets":
        import access, actions, review
        functions = {k:getattr({"access":access,"actions":actions,"review":review}[k.split(".")[0]],
                         k.split("::")[1]) for k in spec["keys"]}
        probe = ticket
    elif project=="django":
        from django.conf import settings
        settings.configure(USE_I18N=False,INSTALLED_APPS=[])
        from django.core.paginator import Paginator
        functions = {k:getattr(Paginator,k.split(".")[-1]) for k in spec["keys"]}
        probe = django_case
    else:
        raise ValueError
    if not all(Path(inspect.getfile(fn)).resolve().is_relative_to(root) for fn in functions.values()):
        raise ValueError("Wrong package source")
    api = {key:dict(signature=str(inspect.signature(fn)),module=fn.__module__,name=fn.__qualname__,
                    doc=fn.__doc__) for key,fn in functions.items()}
    import hashlib
    for item in api.values():
        item["doc"] = hashlib.sha256((item["doc"] or "").encode()).hexdigest()
    tables = None
    if spec.get("observe_paths"):
        implementations = dict(functions)
        for key,address in spec.get("mapping",{}).items():
            path,name = address.split("::")
            module = importlib.import_module(path[:-3].replace("/","."))
            if Path(module.__file__).resolve()!=root/path:
                raise ValueError("Wrong implementation")
            implementations[key] = getattr(module,name)
            for link in spec.get("links",[]):
                if link["source"]==key:
                    FORWARDERS[getattr(module,link["name"]).__code__]=link["name"]
        tables = locations(implementations)
    rows,hits = [],[]
    for case in spec["cases"]:
        HITS.clear()
        rows.append(probe(functions,case,tables,spec.get("observe_direct",False)))
        hits.append(HITS.copy())
    data = dict(api=api,rows=rows)
    if spec.get("observe_direct"):
        data["sites"]=[r.pop("sites",[]) for r in rows]
    if "links" in spec:
        data["forwarding"]=hits
    print(json.dumps(data,ensure_ascii=True))


if __name__=="__main__":
    main()
