"""Opt-in, current-thread tracing inside trusted tests. No argument or return values."""
from contextlib import contextmanager
import dis
import inspect
import os
import sys
from types import CodeType
from .observations import addresses


@contextmanager
def recording(index,entry,keys):
    if (sys.gettrace() is not None or entry not in keys or not 1<=len(keys)<=75
            or not index.matches_disk()):
        raise ValueError("Select an indexed entry in an untraced thread")
    targets={}
    compiled={}
    for key in keys:
        node=index.node(key)
        file=(index.root/node["path"]).resolve()
        name=os.path.normcase(str(file))
        if name not in compiled:
            module=compile(file.read_bytes(),str(file),"exec",dont_inherit=True)
            todo=[module]
            while todo:
                code=todo.pop()
                compiled[name,code.co_firstlineno,code.co_name]=code
                todo.extend(x for x in code.co_consts if isinstance(x,CodeType))
            compiled[name]=True
        lookup=(name,node["start"],node["name"])
        if lookup not in compiled:
            lookup=(name,node["line"],node["name"])
        code=compiled.get(lookup)
        if not code or code.co_flags & (inspect.CO_GENERATOR|inspect.CO_COROUTINE|inspect.CO_ASYNC_GENERATOR):
            raise ValueError("Select synchronous functions with source locations")
        targets[lookup]=(key,addresses(node),code)
    active={}
    report=dict(snapshot=index.stats["snapshot"],entry=entry,rows=[],dropped=0)
    row=None
    root=None
    events=0
    reject=False

    def observe(frame,event,arg):
        nonlocal row,root,events,reject
        code=frame.f_code
        if event=="call":
            target=targets.get((os.path.normcase(os.path.abspath(code.co_filename)),
                                code.co_firstlineno,code.co_name))
            if not target:
                return None
            k,_,expected=target
            if code!=expected:
                if row is not None:
                    reject=True
                elif k==entry:
                    report["dropped"]+=1
                return None
            if row is None:
                if k!=entry:
                    return None
                reject=False
                root=frame
                row=dict(trace=[],branches=[],direct=[],sites=[],raised=False)
                events=0
            active[frame]=target
            events+=1
            if events<=2000:
                row["trace"].append(k)
                if frame.f_back in active:
                    row["direct"].append([active[frame.f_back][0],k])
                    row["sites"].append(frame.f_back.f_lineno)
        elif event=="line":
            events+=1
            token=active[frame][1].get(frame.f_lineno)
            if token and events<=2000:
                row["branches"].append(token)
        elif event=="return":
            active.pop(frame,None)
            if frame is root:
                row["raised"]=dis.opname[code.co_code[frame.f_lasti]] not in ("RETURN_VALUE","RETURN_CONST")
                if not reject and events<=2000 and len(report["rows"])<500:
                    report["rows"].append(row)
                else:
                    report["dropped"]+=1
                root=row=None
        return observe

    try:
        sys.settrace(observe)
        yield report
    finally:
        sys.settrace(None)
        active.clear()
        if index.stats["snapshot"]!=report["snapshot"] or not index.matches_disk():
            report["rows"].clear()
            raise ValueError("Source changed during capture")
