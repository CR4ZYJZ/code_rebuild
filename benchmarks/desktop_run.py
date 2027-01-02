"""Local paired retrieval, restart, isolated migration and pre-registered holdout."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
from importlib.metadata import distribution
from pathlib import Path
import shutil
import sqlite3
from statistics import median
import sys
from unittest.mock import patch

from atlas import curation,hybrid,investigation,relocate,strata,sync
from atlas.index import Index
from atlas.registry import fingerprint
from . import deep_run,replay_run as prior
from .refactor_run import inventory
from .run import git,save,timed,utc
from .verify import ROOT,check_files,load,seal,sha

SPEC=ROOT/"benchmarks/unfamiliar.json"
SPEC_SHA="3f362c38ed4b21671564f98d38dd1b0a97789ea1f726096d448181ba927be081"
KNOWN=tuple(prior.PROJECTS)
MODES=("names","hybrid","agent")


def specs():
    if sha(SPEC)!=SPEC_SHA:
        raise ValueError("Holdout changed")
    return {r["name"]:r for r in load(SPEC)["projects"]}


def questions(project):
    if project in KNOWN:
        return [("known",q,expected) for q,expected in deep_run.questions(project)]
    return [(lang,row[j],row[2]) for lang,j in (("zh",0),("en",1)) for row in specs()[project]["questions"]]


def stage(project,root):
    if project in KNOWN:
        prior.stage(project,root)
        return prior.PROJECTS[project]
    spec=specs()[project]
    dist=distribution(spec["name"])
    if dist.version!=spec["version"]:
        raise ValueError("Install the pre-registered distribution version")
    count=0
    for p in dist.files:
        if (p.parts[0]!=spec["pkg"] or p.suffix!=".py" or
                any(s in p.parts for s in ("test","tests","_tests","testing","examples","__pycache__"))):
            continue
        if ".." in p.parts or p.is_absolute():
            raise ValueError("Invalid distribution member")
        dest=root/p
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open("xb") as f:
            f.write(p.locate().read_bytes())
        count+=1
    if count!=spec["files"] or inventory(root)!=spec["snapshot"]:
        raise ValueError("Holdout snapshot mismatch")
    return spec["snapshot"]


def score(rows,mode):
    ranks=[]
    absent=neg=abstain=0
    for row in rows:
        expected=row["expected"]
        hits=row[mode]["hits"]
        if (len(hits)>5 or len(set(hits))!=len(hits) or any(type(k)!=str or not k for k in hits)
                or (not row["present"] and expected in hits) or row[mode]["ns"]<=0):
            raise ValueError("Invalid result page")
        if expected is None:
            neg+=1
            abstain+=int(not hits)
        else:
            absent+=int(not row["present"])
            ranks.append(hits.index(expected)+1 if expected in hits else 0)
    return dict(positive=len(ranks),missing=absent,top1=ranks.count(1),top5=sum(bool(i) for i in ranks),
                mrr5=round(sum(1/i for i in ranks if i)/max(1,len(ranks)),6),negative=neg,abstained=abstain,
                medianMs=round(median(q[mode]["ns"] for q in rows)/1e6,4),
                warmMs=round(median(q[mode]["warm_ns"] for q in rows)/1e6,4) if mode in ("agent","replay") else None)


def index_pass(i):
    stats,parse=timed(i.refresh)
    layers,build=timed(strata.prepare,i)
    return dict(stats=stats,layers=layers,parse_ns=parse,layers_ns=build)


def investigate(i,q,replay):
    def call():
        return investigation.ask(i,query=q,replay=replay)
    result,ns=timed(call)
    warm,warm_ns=timed(call)
    return dict(hits=[r["id"] for r in result["candidates"][:5]],ns=ns,warm_ns=warm_ns,
                same=not result["cached"] and warm["cached"] and dict(result,cached=True)==warm,
                key=result["key"],status=result["status"],verified=result["verified"],limits=result["limits"],
                unresolved=result["unresolved"],nodes=[[n["id"],n["line"]] for n in result["nodes"]],
                sites=[[e["source"],e["order"],e["line"],e["target"],bool(e["condition"])] for e in result["edges"]],
                replayed=bool(result["rewrite"]),dense=sum(h["dense"] is not None for h in result["candidates"]))


def rankings(i,project):
    _,graph,view,_=strata.context(i)
    rows=[]
    for lang,q,expected in questions(project):
        row=dict(language=lang,query=q)
        for mode in MODES[:2]:
            def run():
                ranked=hybrid.ranked(i,graph,view,q,{},None,mode)
                return [t[0] for t in sorted(ranked,key=lambda t:(-t[1],t[0]))[:5]]
            hits,ns=timed(run)
            row[mode]=dict(hits=hits,ns=ns)
        row["agent"]=investigate(i,q,False)
        row.update(expected=expected,present=expected in graph.adj)
        rows.append(row)
    return rows


def migrate(i,project,work):
    entry,parts=prior.assignment(project)
    keys=sorted(parts)
    proof=curation.preview(i,stamp=curation.state(i)["stamp"],action="assign",label="迁移核验",
                           entry=entry,keys=keys,reason="固定公开样例的脚本化隔离迁移评测")
    live=curation.apply(i,**proof["input"],preview=proof["preview"])
    args=dict(group=proof["revision"],stamp=live["stamp"],module="shared",parts=parts)
    draft,plan_ns=timed(lambda:relocate.package(i,**args))
    if draft["blocked"]:
        raise ValueError(str(draft["blocked"]))
    job,copy_ns=timed(lambda:relocate.package(i,**args,preview=draft["stamp"]))
    folder=Path(job["directory"])
    scan=sync.scan(i,job["job"])
    r=dict(mapping=job["mapping"],packages=job["packages"],migration=job["migration"],
           relocation=job["relocation"],crossings=job["crossings"],hashes=job["hashes"],
           clean=not scan["dirty"] and not scan["blocked"],entry=entry,patch=sha(folder/"change.diff"),
           plan_ns=plan_ns,copy_ns=copy_ns)
    for side,label in (("baseline","before"),("candidate","after")):
        trace=prior.exercise(folder/side,project,entry,keys,work/"probe",job["hashes"][side],False)
        trace.pop("capture")
        r[label]=trace
    return r


def trial(project,work):
    work.mkdir(parents=True)
    source,analysis,cache=work/"source",work/"analysis",work/"cache"
    snapshot=stage(project,source)
    shutil.copytree(source,analysis)
    r=dict(snapshot=snapshot)
    with closing(Index(analysis,cache)) as i:
        r["cold"]=index_pass(i)
        if i.stats["snapshot"]!=snapshot:
            raise ValueError("Unexpected Python source set")
        r["indexBytes"]=sum(p.stat().st_size for p in cache.rglob("*.sqlite"))
        r["rows"]=rankings(i,project)
    with closing(Index(analysis,cache)) as i:
        r["warm"]=index_pass(i)
        r["restart"]=investigation.ask(i,r["rows"][0]["query"])["cached"]
        if project in KNOWN:
            layers,ns=timed(strata.prepare,i,True)
            r["packet"]=dict(layers=layers,ns=ns)
            for row in r["rows"]:
                row["replay"]=investigate(i,row["query"],True)
            strata.prepare(i,False)
        # A single blank line shifts definition and call locations in this analysis copy only.
        key=i.db.execute("SELECT id FROM nodes ORDER BY id LIMIT 1").fetchone()[0]
        node=i.node(key)
        path=analysis/node["path"]
        buf=path.read_bytes()
        lines=buf.split(b"\n")
        lines.insert(node["start"]-1,b"")
        try:
            path.write_bytes(b"\n".join(lines))
            r["edit"]=dict(path=node["path"],line=node["start"],before=sha(source/node["path"]),after=sha(path))
            r["incremental"]=index_pass(i)
        finally:
            path.write_bytes(buf)
        r["restored"]=index_pass(i)
        if project in KNOWN:
            r["migration"]=migrate(i,project,work)
        r["unchanged"]=[inventory(root) for root in (source,analysis)]
    return r


def witness(data):
    defs={k:line for k,line in data["nodes"]}
    sites=data["sites"]
    return (data["verified"]==len(sites) and len(set((e[0],e[1]) for e in sites))==len(sites)
            and len(defs)==len(data["nodes"])<=24 and all(line>0 for line in defs.values())
            and all(a in defs and b in defs and line>=defs[a] and order>0 for a,order,line,b,_ in sites)
            and (data["key"]==data["hits"][0] and data["key"] in defs if data["hits"] else not defs))


def assess(project,r):
    known=project in KNOWN
    snapshot=prior.PROJECTS[project] if known else specs()[project]["snapshot"]
    rows=r["rows"]
    if [(row["language"],row["query"],row["expected"]) for row in rows]!=questions(project):
        raise ValueError("Wrong labels or incomplete query set")
    modes=(*MODES,"replay") if known else MODES
    scores={lang:{m:score([q for q in rows if q["language"]==lang],m) for m in modes}
            for lang in (("known",) if known else ("zh","en"))}
    cold,warm,inc,restored=[r[k] for k in ("cold","warm","incremental","restored")]
    calls=[row[m] for row in rows for m in modes[2:]]
    gates=dict(snapshot=r["snapshot"]==snapshot and r["unchanged"]==[snapshot,snapshot] and
               all(s["stats"]["snapshot"]==s["layers"]["snapshot"]==snapshot for s in (cold,warm,restored)),
               full=all(s["layers"]["counts"]["function"]==s["stats"]["nodes"] and
                        s["layers"]["counts"]["file"]==s["stats"]["files"] and
                        s["layers"]["built"]+s["layers"]["reused"]==sum(s["layers"]["counts"].values())
                        for s in (cold,warm,inc,restored)),
               restart=r["restart"] and not warm["stats"]["parsed"] and not warm["layers"]["built"]
                    and warm["layers"]["reused"]==cold["layers"]["built"],
               incremental=inc["stats"]["parsed"]==1 and inc["stats"]["snapshot"]!=snapshot
                    and inc["layers"]["rebuilt"]["function"]>0
                    and (inc["layers"]["rebuilt"]["function"]==cold["stats"]["nodes"] if project=="tickets"
                         else inc["layers"]["reused"]>0)
                    and r["edit"]["before"]!=r["edit"]["after"],
               witness=all(witness(x) for x in calls),cache=all(x["same"] for x in calls),
               local=all(not row["agent"]["replayed"] and not row["agent"]["dense"] for row in rows)
                     and not any(s["layers"]["archive"] for s in (cold,warm,inc,restored)))
    data=dict(files=cold["stats"]["files"],functions=cold["stats"]["nodes"],calls=cold["stats"]["edges"],
              layers=cold["layers"]["counts"],indexBytes=r["indexBytes"],gates=gates,scores=scores,
              ms={k:round((r[k]["parse_ns"]+r[k]["layers_ns"])/1e6,2) for k in ("cold","warm","incremental")},
              rebuilt=inc["layers"]["rebuilt"],reused=inc["layers"]["reused"],warnings=warm["layers"]["warnings"])
    if known:
        m=r["migration"]
        before,after=m["before"],m["after"]
        entry,parts=prior.assignment(project)
        n=prior.SIZES[project]
        replay=r["packet"]["layers"]
        gates.update(packet=replay["archive"]==strata.PACKETS[snapshot][1] and replay["questions"]==len(rows)
                     and all(row["replay"]["replayed"] for row in rows),
                     isolated=m["clean"] and m["hashes"]["baseline"]==snapshot!=m["hashes"]["candidate"]
                        and entry==m["entry"] and set(parts)==set(m["mapping"]),
                     executed=m["mapping"][entry] in after["frames"] and not before["frames"],
                     matched=before["signature"]==after["signature"] and before["outputs"]==after["outputs"]
                        and len(before["outputs"])==n and any(v[0]!="raises" for v in before["outputs"]))
        data.update(cases=n,packages=len(m["packages"]),moved=m["relocation"]["moved"],
                    ports=len(m["relocation"]["ports"]),model=replay["model"],
                    handlers=len(set(m["mapping"].values())&set(after["frames"])))
    else:
        gates["no_replay"]=not any("replay" in row for row in rows) and "packet" not in r
    return data


def inputs():
    files=sorted(p for folder in ("atlas","benchmarks") for p in (ROOT/folder).iterdir()
                 if p.is_file() and p.suffix in (".py",".json",".txt"))
    files.extend(strata.ARCHIVE/(name+".json") for name in KNOWN)
    return {p.relative_to(ROOT).as_posix():sha(p) for p in files}


def verify(folder,kind=None):
    check_files(folder)
    meta=load(folder/"manifest.json")
    if meta["kind"] not in ("desktop","holdout") or (kind and meta["kind"]!=kind):
        raise ValueError("Wrong cohort")
    order=list(KNOWN) if meta["kind"]=="desktop" else list(specs())
    raw=load(folder/"raw.json")
    if (meta["order"]!=order or list(raw)!=order or meta["dirty"] or meta["drift"] or meta["requests"]
            or meta["preregistered"]!=SPEC_SHA or meta["failure"] or sha(SPEC)!=SPEC_SHA):
        raise ValueError("Cannot verify input provenance or run order")
    if meta["kind"]=="holdout":
        original=folder.parent/meta["after"]
        if not recheck_parent(folder,original,meta):
            raise ValueError("Invalid predecessor")
    scores={p:assess(p,raw[p]) for p in order}
    if scores!=load(folder/"summary.json") or not all(all(row["gates"].values()) for row in scores.values()):
        raise ValueError("Metric or execution gate failed")
    return meta


def recheck_parent(folder,original,meta):
    if original.parent!=folder.parent or original==folder:
        return False
    prev=verify(original,"desktop")
    return (prev["end"]<=meta["start"] and prev["inputs"]==meta["inputs"] and
            prev["revision"]==meta["revision"] and sha(original/"SHA256SUMS")==meta["afterSeal"])


def run(after=None):
    kind="holdout" if after else "desktop"
    name=datetime.now(timezone.utc).strftime(kind+"-%Y%m%dT%H%M%SZ")
    folder=ROOT/"benchmarks/runs"/name
    meta=dict(start=utc(),revision=git("rev-parse","HEAD"),dirty=bool(git("status","--porcelain")),
              python=sys.version.split()[0],sqlite=sqlite3.sqlite_version,kind=kind,inputs=inputs(),
              order=list(specs()) if after else list(KNOWN),preregistered=SPEC_SHA,failure="")
    if meta["dirty"]:
        raise ValueError("Use a clean checkout")
    if after:
        meta.update(after=after.name,afterSeal=sha(after/"SHA256SUMS"))
        if not recheck_parent(folder,after.resolve(),meta):
            raise ValueError("Require verified known-project results from this revision")
    folder.mkdir(parents=True)
    print(name,flush=True)
    raw,scores={},{}
    with patch("atlas.providers.post",side_effect=RuntimeError("Offline")) as guard:
        try:
            for p in meta["order"]:
                print("Starting",p,utc(),flush=True)
                raw[p]=trial(p,ROOT/".local"/name/p)
                scores[p]=assess(p,raw[p])
                save(folder/"raw.json",raw)
                save(folder/"summary.json",scores)
                print(p,scores[p],flush=True)
        except Exception as exc:
            meta["failure"]=type(exc).__name__
            raise
        finally:
            meta.update(end=utc(),requests=guard.call_count,drift=meta["inputs"]!=inputs() or
                        meta["revision"]!=git("rev-parse","HEAD") or bool(git("status","--porcelain")))
            save(folder/"manifest.json",meta)
            seal(folder)
    verify(folder)
    print("Verified",folder.name,flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    which=cli.add_mutually_exclusive_group()
    which.add_argument("--verify",type=Path,help="recompute the scores and integrity checks")
    which.add_argument("--holdout",type=Path,help="verified four-project run directory from this revision")
    args=cli.parse_args()
    if args.verify:
        verify(args.verify.resolve())
        print("Verified",args.verify.name)
    else:
        run(args.holdout)
