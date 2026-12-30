"""Run only via refactor_run on its two pinned fixtures and generated copies."""
import inspect
import json
import sys
from pathlib import Path


def observe(functions, invoke):
    ids = {fn.__code__:name for name,fn in functions.items()}
    trace = []

    def log(frame,event,_arg):
        if event=="call" and frame.f_code in ids:
            trace.append(ids[frame.f_code])

    sys.setprofile(log)
    try:
        result = invoke()
        error = None
    except Exception as exc:
        result = type(exc).__name__
        error = dict(type=type(exc).__name__,message=str(exc))
    finally:
        sys.setprofile(None)
    return dict(trace=trace,result=result,exception=error)


def ticket(functions,case):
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
    row = observe(functions,lambda:run(ticket,reviewer,decision))
    return dict(row,case=name,state=ticket,reviewer=reviewer)


def django_case(functions,case):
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

    return dict(observe(functions,invoke),case=name,state=state)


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
    rows = [probe(functions,case) for case in spec["cases"]]
    print(json.dumps(dict(api=api,rows=rows),ensure_ascii=True))


if __name__=="__main__":
    main()
