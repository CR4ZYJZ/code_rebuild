"""Environment-stripped subprocess for the explicitly pinned smoke cases only."""
from contextlib import closing
import importlib.util
import inspect
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from atlas.capture import recording
from atlas.index import Index
from benchmarks.pandas_probe import audit
from benchmarks.refactor_run import inventory


def sample(root,project):
    if project=="tickets":
        sys.path.insert(0,str(root))
        from review import review_ticket
        def run(pair):
            role,decision=pair
            ticket=dict(team=1,history=[],outbox=[])
            status=review_ticket(ticket,dict(team=1,id=2,roles=[role]),decision)
            return [status,ticket]
        return review_ticket,run,[("reviewer","approve"),("reviewer","reject"),("other","approve")]
    if project=="django":
        sys.path.insert(0,str(root))
        from benchmarks.refactor_run import DEPS,ROOT,sha
        for filename,digest in DEPS.items():
            file=ROOT/".local/probe-deps"/filename
            if sha(file)!=digest:
                raise ValueError("Dependency drift")
            sys.path.insert(1,str(file))
        from django.conf import settings
        settings.configure(USE_I18N=False)
        from django.core.paginator import Paginator
        def run(number):
            page=Paginator(list(range(7)),3).get_page(number)
            return [page.number,list(page)]
        return Paginator.get_page,run,[1,2,3,-1,20,"x",None,1.5]
    if project=="pandas":
        import pandas.io as package
        # A shared package is one level above io. Resolve its helpers from the checked copy.
        sys.modules["pandas"].__path__.insert(0,str(root/"pandas"))
        name="pandas.io.common"
        source=root/"pandas/io/common.py"
    elif project=="plot":
        import matplotlib as package
        name="matplotlib.colors"
        source=root/"matplotlib/colors.py"
    else:
        raise ValueError
    package.__path__.insert(0,str(source.parent))
    spec=importlib.util.spec_from_file_location(name,source)
    mod=importlib.util.module_from_spec(spec)
    sys.modules[name]=mod
    spec.loader.exec_module(mod)
    setattr(package,name.rsplit(".",1)[-1],mod)
    if project=="plot":
        return mod.is_color_like,mod.is_color_like,["C1","red","#abcdef","bad",None,(1,.2,.3)]
    return mod.stringify_path,mod.stringify_path,["dir/book",Path("data.csv"),7,b"path",None,""]


def probe(cfg):
    sys.addaudithook(audit)
    root=Path.cwd()
    if inventory(root)!=cfg["digest"]:
        raise ValueError("Wrong fixture")
    fn,run,cases=sample(root,cfg["project"])
    if Path(fn.__code__.co_filename).resolve()!=root/cfg["entry"].split("::")[0]:
        raise ValueError("Wrong entry")
    outputs=[]
    frames=set()
    def profile(frame,event,arg):
        if event=="call" and "handler.py" in frame.f_code.co_filename:
            path=Path(frame.f_code.co_filename)
            if path.is_relative_to(root):
                frames.add(path.relative_to(root).as_posix()+"::"+frame.f_code.co_name)
    def exercise():
        for value in cases:
            try:
                v=run(value)
                outputs.append([type(v).__name__,repr(v)])
            except Exception as exc:
                outputs.append(["raises",type(exc).__name__])
    report=None
    if cfg["capture"]:
        with closing(Index(root,cfg["cache"])) as idx:
            idx.refresh()
            with recording(idx,cfg["entry"],cfg["keys"]) as report:
                exercise()
    else:
        sys.setprofile(profile)
        try:
            exercise()
        finally:
            sys.setprofile(None)
    if inventory(root)!=cfg["digest"]:
        raise ValueError("Target was modified")
    return dict(outputs=outputs,signature=str(inspect.signature(fn)),frames=sorted(frames),capture=report)


if __name__=="__main__":
    print(json.dumps(probe(json.load(sys.stdin))))
