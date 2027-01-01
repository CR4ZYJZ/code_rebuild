"""Exercise a pinned public pandas module inside one test copy, never arbitrary project code."""
import hashlib
import importlib.util
import inspect
import io
import json
from pathlib import Path
import sys


def audit(event,args):
    if event.startswith(("socket.","subprocess.","os.system","os.spawn")):
        raise PermissionError("Offline test")


def probe(root,config):
    sys.addaudithook(audit)
    import pandas
    import pandas.io
    if pandas.__version__!=config["version"]:
        raise ValueError("Version drift")
    pandas.io.__path__.insert(0,str(root/"pandas/io"))
    spec=importlib.util.spec_from_file_location("pandas.io.common",root/"pandas/io/common.py")
    mod=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=mod
    spec.loader.exec_module(mod)
    pandas.io.common=mod
    output=[]
    cases={"text":"files/data.csv","path":Path("sample.csv"),"integer":7,"bytes":b"abc","none":None}
    for key in config["keys"]:
        fn=getattr(mod,key.split("::")[1])
        signature=hashlib.sha256(str(inspect.signature(fn)).encode()).hexdigest()
        for case in config["cases"]:
            arg=io.StringIO("untouched") if case=="filelike" else cases[case]
            row=dict(key=key,case=case,signature=signature)
            trace=[]
            def track(frame,event,value):
                if event=="call":
                    path=Path(frame.f_code.co_filename)
                    if path.is_relative_to(root):
                        trace.append(path.relative_to(root).as_posix()+"::"+frame.f_code.co_name)
            sys.setprofile(track)
            try:
                out=fn(arg)
            except Exception as exc:
                row.update(error=type(exc).__name__)
            else:
                row.update(type=type(out).__name__,identity=out is arg,
                    value=out.getvalue() if isinstance(out,io.StringIO) else repr(out))
            finally:
                sys.setprofile(None)
            if case=="filelike":
                row["stream"]=[arg.getvalue(),arg.tell()]
            output.append(dict(row,trace=trace))
    return output


if __name__=="__main__":
    print(json.dumps(probe(Path.cwd(),json.load(sys.stdin))))
