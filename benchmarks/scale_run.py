"""Scale pilot. Consume a hash-pinned wheel as data only. Never import or install it."""
import argparse
import hashlib
import json
import platform
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter_ns

from atlas.context import pack, paths, save as checkpoint, resume, route
from atlas.index import Index
from atlas.providers import Session
from atlas.search import search
from atlas.semantic import ask, evidence_slice, respond
from atlas.units import browse
from .run import git, save, timed, utc
from .verify import ROOT, check_files, load, seal, sha

WHEEL_HASH = "3a4ea88a70370557ab1930b332fd2887a9f48654261cdffda663fef5976bb00a"
DJANGO_HASH = "3bb76e8f4545f216f8b72fd25826ff83464c7f6a71b83d4de29088b0439ff1fe"
CASES = ROOT/"benchmarks/scale_cases.json"
CASES_HASH = "e1acc8d6baa269603733ff5050d564ab914d97432775318f0b7b8b7600f26367"


class Quota:
    """Conservative reservation before dispatch. Count failures and interrupted runs."""
    def __init__(self, directory):
        self.used = 0
        self.db = directory/"django-quota.sqlite"
        with closing(sqlite3.connect(self.db)) as conn,conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("CREATE TABLE IF NOT EXISTS budget(used INTEGER)")
            if not conn.execute("SELECT 1 FROM budget").fetchone():
                previous = sum(load(p).get("django_requests",0)
                               for pattern in ("scale-django-*/raw.json","lab-*/raw.json","cycle-*/raw.json")
                               for p in directory.glob(pattern))
                conn.execute("INSERT INTO budget VALUES(?)",(previous,))

    def reserve(self):
        with closing(sqlite3.connect(self.db)) as conn,conn:
            if conn.execute("UPDATE budget SET used=used+1 WHERE used<20").rowcount:
                self.used += 1
                return True
        return False


def permitted(snapshot, query):
    return (snapshot==DJANGO_HASH and sha(CASES)==CASES_HASH
            and query in [q for q,_ in load(CASES)["django"]["questions"]])


def unpack(wheel, target):
    if sha(wheel)!=WHEEL_HASH:
        raise ValueError("Unexpected Django distribution")
    target.mkdir()
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if name.startswith("django/") and name.endswith(".py"):
                path = target/name
                if not path.resolve().is_relative_to(target.resolve()):
                    raise ValueError("Unsafe path")
                path.parent.mkdir(exist_ok=True,parents=True)
                path.write_bytes(archive.read(name))


def sample(index,query,allowance,large):
    # Selection sees only query, graph and budget, never the expected ID.
    start = perf_counter_ns()
    local,ns = timed(search,index,query,"graph",5)
    row = dict(query=query,local=[h["id"] for h in local],search_ns=ns)
    if large and local:
        if not permitted(index.stats["snapshot"],query):
            raise ValueError("Outside public sample")
        plan = pack(index,local[0]["id"],budget=4800)
        nodes,data = evidence_slice(index,plan)
        row.update(functions=list(nodes),used=plan["used"])
        if nodes and local[0]["id"] in nodes:
            result = respond(index,query,Session(index,allowance),(nodes,data))
        else:
            result = ask(index,query)
    else:
        result = ask(index,query)
    answer = result["answer"]
    row.update(ranked=[h["id"] for h in result["hits"][:5]],models=result["models"],
               answer=answer if answer and answer["source"]=="DeepSeek" else None,
               elapsed_ns=perf_counter_ns()-start)
    return row


def state(index):
    """Compare real derived rows with a separate cold build, independent of row ids."""
    result = {}
    for table,cols in [("edges","src,dst,site"),("units","id,path,title,feature,line,stamp,data"),
                       ("postings","term,node"),("refs","src,symbol")]:
        h = hashlib.sha256()
        count = 0
        for row in index.db.execute(f"SELECT {cols} FROM {table} ORDER BY {cols}"):
            h.update(json.dumps(tuple(row)).encode()+b"\n")
            count += 1
        result[table] = dict(count=count,digest=h.hexdigest())
    return result


def refresh(index):
    stats,ns = timed(index.refresh)
    return dict(stats=stats,ns=ns)


def mutate(root,idx,path):
    # Only a disposable copy. Rename a single leaf definition without altering its callers.
    key = idx.db.execute("SELECT id FROM units WHERE path=? ORDER BY line DESC LIMIT 1",(path,)).fetchone()[0]
    node = idx.node(key)
    file = root/path
    lines = file.read_bytes().splitlines(keepends=True)
    name = node["name"].encode()
    line = node["line"]-1
    old = b"def "+name+b"("
    if old not in lines[line]:
        raise ValueError("Unexpected definition")
    lines[line] = lines[line].replace(old,b"def "+name+b"_scale_probe(",1)
    file.write_bytes(b"".join(lines))
    return key


def record(raw,output):
    save(output/"raw.json",raw)


def collect(project,wheel,online,out):
    large = project=="django"
    spec = load(CASES)[project]
    allowance = Quota(out.parent) if large else None
    raw = dict(online=online,queries=[],replay=[],routes=[])
    with tempfile.TemporaryDirectory() as tmp:
        temp = Path(tmp)
        root,cache = temp/project,temp/"cache"
        if large:
            unpack(wheel,root)
        else:
            shutil.copytree(ROOT/"examples/tickets",root)
        with closing(Index(root,cache)) as idx:
            raw["cold"] = refresh(idx)
            print("cold",idx.stats["files"],idx.stats["nodes"],flush=True)
            raw["modules"] = browse(idx)["total"]
            raw["features"] = idx.db.execute("SELECT count(*) FROM (SELECT DISTINCT path,feature FROM units)").fetchone()[0]
            raw["warm"] = refresh(idx)
            key = spec["primary"]
            plan = pack(idx,key,spec["pin"],1500)
            raw["pack"] = {k:plan[k] for k in ("used","budget","items","omitted","stamp","truncated")}
            version = checkpoint(idx,key,"pilot",plan["stamp"],spec["pin"],1500)
            raw["paths"] = paths(idx,key)["paths"]
            for source,target,_ in spec["routes"]:
                chain = route(idx,source,target)
                raw["routes"].append(dict(source=source,target=target,found=chain["found"],
                    truncated=chain["truncated"],lines=[e["line"] for e in chain["edges"]]))
            record(raw,out)
            for i,(question,_) in enumerate(spec["questions"]):
                idx.online = online and (large or i==0)
                raw["queries"].append(sample(idx,question,allowance,large))
                raw["django_requests"] = allowance.used if large else 0
                record(raw,out)
                print("query",len(raw["queries"]),"Django requests",raw["django_requests"],flush=True)
        with closing(Index(root,cache)) as idx:
            raw["reopen"] = refresh(idx)
            raw["restored"] = resume(idx,version["id"])["context"]==plan
            for question,_ in spec["questions"]:
                raw["replay"].append(sample(idx,question,allowance,large))
            raw["changed_id"] = mutate(root,idx,spec["change"])
            raw["incremental"] = refresh(idx)
            raw["stale"] = resume(idx,version["id"])["stale"]
            raw["derived"] = state(idx)
            record(raw,out)
        with closing(Index(root,temp/"cold")) as clean:
            raw["rebuild"] = refresh(clean)
            raw["reference"] = state(clean)
        record(raw,out)
    return raw


def scores(project,raw):
    spec = load(CASES)[project]
    questions = [q for q,_ in spec["questions"]]
    if not all([row["query"] for row in raw.get(k,[])]==questions for k in ("queries","replay")):
        raise ValueError("Unexpected set of questions")
    if [(r["source"],r["target"]) for r in raw["routes"]]!=[(a,b) for a,b,_ in spec["routes"]]:
        raise ValueError("Unexpected routes")
    if raw["django_requests"]>20 or any(r["state"]=="live" for q in raw["replay"] for r in q["models"]):
        raise ValueError("Request boundary exceeded")
    phases = ("cold","warm","reopen","incremental","rebuild")
    counts = {k:raw[k]["stats"] for k in phases}
    baseline = counts["cold"]
    timings = {k:round(raw[k]["ns"]/1e6,2) for k in phases}
    matches = [a["lines"]==b[2] for a,b in zip(raw["routes"],spec["routes"])]
    same = [all(a[k]==b[k] for k in ("ranked","answer","local"))
            for a,b in zip(raw["queries"],raw["replay"])]
    checks = dict(same_graph=raw["derived"]==raw["reference"],
                  same_snapshot=counts["incremental"]["snapshot"]==counts["rebuild"]["snapshot"],
                  baseline=all(counts[k]["snapshot"]==baseline["snapshot"] for k in ("warm","reopen")),
                  one_file=counts["incremental"]["parsed"]==1,
                  clean_reopen=all(counts[k]["semantic"]["built"]==0 for k in ("warm","reopen")),
                  restored=raw["restored"],stale=raw["stale"],budget=raw["pack"]["used"]<=raw["pack"]["budget"])
    models = [m for row in raw["queries"] for m in row["models"]]
    return dict(files=baseline["files"],functions=baseline["nodes"],calls=baseline["edges"],
                warnings=len(baseline["warnings"]),modules=raw["modules"],features=raw["features"],
                incremental=counts["incremental"]["semantic"],milliseconds=timings,
                assertions=checks, routes_matched=matches,replay_equal=same,
                questions=len(questions),answers=sum(r["answer"] is not None for r in raw["queries"]),
                top1={mode:sum(r[mode][:1]==[target] for r,(_,target) in zip(raw["queries"],spec["questions"]))
                      for mode in ("local","ranked")},
                live=sum(m["state"]=="live" for m in models),
                tokens={key:sum(m.get("tokens",{}).get("total_tokens",0) for m in models if m["model"]==key)
                        for key in sorted({m["model"] for m in models})})


def verify(path):
    check_files(path)
    meta = load(path/"manifest.json")
    raw = load(path/"raw.json")
    if (meta["format"]!="scale/1" or meta["dirty"] or sha(CASES)!=CASES_HASH
            or meta["inputs"]["benchmarks/scale_cases.json"]!=CASES_HASH
            or (meta["project"]=="django" and (meta["wheel"]!=WHEEL_HASH
                or raw["cold"]["stats"]["snapshot"]!=DJANGO_HASH))):
        raise ValueError("Wrong source or benchmark")
    summary = scores(meta["project"],raw)
    if summary!=load(path/"summary.json"):
        raise ValueError("Summary mismatch")
    print("Verified",path.name,summary)
    if not all(summary["assertions"].values()):
        raise ValueError("Retained failed checks")


def run(wheel,online):
    if git("status","--porcelain") or sha(CASES)!=CASES_HASH:
        raise ValueError("Use clean checkout and fixed cases")
    project = "django" if wheel else "tickets"
    name = datetime.now(timezone.utc).strftime(f"scale-{project}-%Y%m%dT%H%M%SZ")
    out = ROOT/"benchmarks/runs"/name
    out.mkdir(parents=True)
    print(name,flush=True)
    meta = dict(format="scale/1",revision=git("rev-parse","HEAD"),project=project,online=online,
                start=utc(),clock="perf_counter_ns",python=sys.version,os=platform.system(),
                sqlite=sqlite3.sqlite_version,wheel=sha(wheel) if wheel else None,
                inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","tests","examples","benchmarks").splitlines()})
    save(out/"manifest.json",meta)
    raw = collect(project,wheel,online,out)
    save(out/"summary.json",scores(project,raw))
    meta["dirty"] = bool(git("status","--porcelain","--untracked-files=no")
                         or git("rev-parse","HEAD")!=meta["revision"])
    meta["end"] = utc()
    save(out/"manifest.json",meta)
    seal(out)
    verify(out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--wheel",type=Path)
    parser.add_argument("--online",action="store_true")
    parser.add_argument("--verify",type=Path)
    options=parser.parse_args()
    if options.verify:
        verify(options.verify)
    else:
        run(options.wheel,options.online)
