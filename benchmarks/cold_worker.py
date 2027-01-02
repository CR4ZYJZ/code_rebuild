"""Fresh process probe. No network, provider, subprocess or import of the target."""
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
from time import perf_counter_ns


def main():
    source,project,cache,bundle=map(Path,sys.argv[1:])
    violations=[]
    def block(event):
        violations.append(event)
        raise PermissionError("Blocked by cold-open probe")

    def audit(event,args):
        if event.startswith("socket.") or event in ("subprocess.Popen","os.system","urllib.Request"):
            block(event)
        if event=="import" and args[0].split(".")[0]==project.name:
            block("target-import")
    sys.addaudithook(audit)
    # Prove the guard is effective before starting the measurement.
    try:
        socket.socket().close()
    except PermissionError:
        pass
    if violations!=["socket.__new__"]:
        raise RuntimeError("Missing network guard")
    violations.clear()
    if source.name=="" or cache.exists() or any(k in os.environ for k in ("DEEPSEEK_API_KEY","DASHSCOPE_API_KEY")):
        raise ValueError("Expected empty session and no provider variables")
    sys.path.insert(0,str(bundle))
    from atlas import desktop,providers
    if Path(desktop.__file__).resolve().parent.parent!=bundle.resolve():
        raise ValueError("Unexpected runtime")
    providers.post=lambda *a,**kw: block("provider")
    ws=desktop.Workspace(cache,private=True)
    try:
        start=perf_counter_ns()
        state=ws.open(source)
        def request(route,**args):
            return ws.handle(dict(action="api",route=route,args=args,session=state["session"]))
        info=request("desk",replay=False)
        ms=round((perf_counter_ns()-start)/1e6,3)
        if not info["private"] or info["consultations"] or not info["entries"]:
            raise ValueError("Missing offline entry")
        key=info["entries"][0]["id"]
        view=request("investigate",key=key,stamp=info["layers"]["stamp"])
        graph=hashlib.sha256()
        def add(data):
            graph.update(json.dumps(data,sort_keys=True,separators=(",",":")).encode()+b"\n")
        db=ws.index.db
        memory=all(not r[2] for r in db.execute("PRAGMA database_list"))
        calls=0
        for k,raw in db.execute("SELECT id,data FROM nodes ORDER BY id"):
            n=json.loads(raw)
            add([k,n["line"],n["start"],n["end"],n["signature"]])
            calls+=len(n["calls"])
        for a,b,raw in db.execute("SELECT src,dst,site FROM edges ORDER BY src,dst,site"):
            add([a,b,json.loads(raw)])
        stats=info["stats"]
        layers=info["layers"]
        report=dict(python=sys.version.split()[0],sqlite=sqlite3.sqlite_version,ms=ms,snapshot=stats["snapshot"],
                    files=stats["files"],parsed=stats["parsed"],functions=stats["nodes"],calls=stats["edges"],
                    missing=calls-stats["edges"],warnings=layers["warnings"],model=layers["model"],
                    dbMemory=memory,offlineGuard=True,archive=bool(layers["archive"]),digest=graph.hexdigest(),
                    entry=key,sites=view["verified"],view=hashlib.sha256(json.dumps(
                    [[n["id"],n["line"]] for n in view["nodes"]]+view["edges"],sort_keys=True).encode()).hexdigest())
    finally:
        ws.close()
    if any(k.split(".")[0]==project.name for k in sys.modules):
        block("target-import")
    print(json.dumps(dict(report,violations=violations,cache=cache.exists())))


if __name__=="__main__":
    main()
