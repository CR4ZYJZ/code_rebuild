"""Local differential tests for two fixed public sources. No arbitrary command interface."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from time import perf_counter_ns

from atlas import memory, sandbox
from atlas.context import pack
from atlas.contracts import TICKETS
from atlas.domains import aggregate
from atlas.index import Index
from atlas.regions import inspect_flow
from atlas.registry import fingerprint
from .run import git, save, utc
from .scale_run import DJANGO_HASH, unpack
from .verify import ROOT, check_files, load, seal, sha

CASES = ROOT/"benchmarks/refactor_cases.json"
DEPS = {
    "asgiref-3.8.1-py3-none-any.whl":"3e1e3ecc849832fe52ccf2cb6686b7a55f82bb1d6aee72a58826471390335e47",
    "sqlparse-0.5.3-py3-none-any.whl":"cf2196ed3418f3ba5de6af7e82c694a9fbdbfecccdfc72e281548517081f16ca",
    "typing_extensions-4.12.2-py3-none-any.whl":"04e5ca0351e0f3f85c6853954072df659d0d13fac324d0072316b67d7794700d"
}


def compare(cases,baseline,candidate):
    for rows in (baseline,candidate):
        if [r["case"] for r in rows]!=[c[0] for c in cases]:
            raise ValueError("Missing, duplicate or reordered cases")
    failures = []
    for case,before,after in zip(cases,baseline,candidate):
        if (not before["trace"] or before["result"]!=case[-1]
                or type(before["result"])!=type(case[-1]) or fingerprint(before)!=fingerprint(after)):
            failures.append(case[0])
    return dict(matched=len(cases)-len(failures),total=len(cases),failures=failures)


def inventory(root):
    return fingerprint({p.relative_to(root).as_posix():sha(p) for p in root.rglob("*") if p.is_file()})


def probe(project,spec,root,expected):
    deps = []
    if project=="django":
        for file,digest in DEPS.items():
            wheel = ROOT/".local/probe-deps"/file
            if sha(wheel)!=digest:
                raise ValueError("Unverified dependency")
            deps.append(str(wheel))
    if inventory(root)!=expected:
        raise ValueError("Copy changed before probe")
    env = {k:os.environ[k] for k in ("SYSTEMROOT","WINDIR") if k in os.environ}
    env.update(TEMP=str(root.parent),TMP=str(root.parent))
    cmd = [sys.executable,"-I","-B","-S","-X","utf8",str(ROOT/"benchmarks/refactor_probe.py"),project,*deps]
    start = perf_counter_ns()
    proc = subprocess.run(cmd,cwd=root,env=env,input=json.dumps(spec).encode(),capture_output=True,timeout=30)
    ns = perf_counter_ns()-start
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode,project)
    return dict(json.loads(proc.stdout),elapsed_ns=ns,exit=proc.returncode,unchanged=inventory(root)==expected)


def summarize(project,raw):
    if "error" in raw:
        return dict(failures=[raw["error"]],checks={"completed":False},matched=0,
                    total=len(load(CASES)[project]["cases"]))
    spec = load(CASES)[project]
    before,after = raw["baseline"],raw["candidate"]
    comparison = compare(spec["cases"],before["rows"],after["rows"])
    expected = TICKETS["snapshot"] if project=="tickets" else DJANGO_HASH
    checks = dict(api=before["api"]==after["api"] and sorted(before["api"])==sorted(spec["keys"]),
                  source=raw["snapshot"]==raw["after"]==raw["hashes"]["baseline"]==expected,
                  changed=raw["hashes"]["candidate"]!=expected,verified_copies=before["unchanged"] and after["unchanged"],
                  exit=before["exit"]==after["exit"]==0,selected=sorted(raw["mapping"])==sorted(spec["keys"]),
                  recalled=raw["recalled"],archived=raw["archived"],blocked=raw["blocked"])
    return dict(comparison,checks=checks,files=raw["files"],extracted=len(raw["mapping"]),
                modules=len(raw["domain"]["modules"]),bundles=len(raw["domain"]["bundles"]),
                paths=len(raw["paths"]),control_kinds=raw["kinds"])


def verify(path):
    check_files(path)
    meta = load(path/"manifest.json")
    if meta["dirty"] or meta["format"]!="refactor/1" or sha(CASES)!=meta["cases"]:
        raise ValueError("Unexpected run")
    summary = summarize(meta["project"],load(path/"raw.json"))
    if summary!=load(path/"summary.json"):
        raise ValueError("Summary mismatch")
    print(path.name,summary)
    if summary["failures"] or not all(summary["checks"].values()):
        raise ValueError("Retained failure")


def exercise(project,root,cache,raw=None):
    if raw is None:
        raw = {}
    raw["stage"] = "index"
    spec = load(CASES)[project]
    key = spec["key"]
    expected = TICKETS["snapshot"] if project=="tickets" else DJANGO_HASH
    with closing(Index(root,cache)) as idx:
        if idx.refresh()["snapshot"]!=expected:
            raise ValueError("Unexpected target")
        proposal = memory.propose(idx,key,"preserve API and control flow",kind="freeze")
        protected = memory.decide(idx,proposal["id"],"confirm")
        graph = aggregate(idx,spec["domain"])
        data = inspect_flow(idx,key)
        # Only relative identifiers, structural labels and line numbers enter the public record.
        public = dict(modules=[m["path"] for m in graph["modules"]],
                      members=[n["id"] for m in graph["modules"] for n in m["members"]],
                      bundles=[dict(kind=b["kind"],members=b["members"]) for b in graph["bundles"]],
                      calls=[{k:e[k] for k in ("source","target","line","order")} for e in graph["links"]])
        args = (key,spec["keys"],spec["module"])
        raw.update(snapshot=expected,domain=public,paths=data["paths"],bounded=data["bounded"],
                   kinds=sorted({n["kind"] for n in data["nodes"]}),
                   blocked=bool(sandbox.preview(idx,*args)["blocked"]))
    raw["stage"] = "sandbox"
    with closing(Index(root,cache)) as idx:
        idx.refresh()
        raw["recalled"] = protected["id"] in pack(idx,key)["memory"]
        memory.decide(idx,protected["id"],"archive")
        raw["archived"] = protected["id"] not in pack(idx,key)["memory"]
        preview = sandbox.preview(idx,*args)
        if preview["blocked"]:
            raise ValueError(preview["blocked"])
        job = sandbox.create(idx,*args,preview["stamp"])
        folder = Path(job["directory"])
        print("Local copies",folder,flush=True)
        raw.update({k:job[k] for k in ("files","changed","mapping","dependencies","hashes","stamp")})
        raw["patch_hash"] = sha(folder/"change.diff")
        for name in ("baseline","candidate"):
            raw["stage"] = name
            raw[name] = probe(project,spec,folder/name,job["hashes"][name])
        raw["stage"] = "refresh"
        raw["after"] = idx.refresh()["snapshot"]
    raw.pop("stage")
    return raw


def run(project):
    if git("status","--porcelain"):
        raise ValueError("Clean working tree required")
    name = datetime.now(timezone.utc).strftime("refactor-"+project+"-%Y%m%dT%H%M%SZ")
    output = ROOT/"benchmarks/runs"/name
    storage = ROOT/".local"/name
    output.mkdir(parents=True)
    storage.mkdir(parents=True)
    meta = dict(format="refactor/1",revision=git("rev-parse","HEAD"),project=project,cases=sha(CASES),
                start=utc(),python=sys.version,platform=platform.system(),deps=DEPS if project=="django" else {},
                clock="perf_counter_ns",inputs={p:sha(ROOT/p) for p in git(
                    "ls-files","atlas","tests","examples","benchmarks").splitlines()})
    save(output/"manifest.json",meta)
    record(project,output,storage,meta)
    verify(output)


def record(project,output,storage,meta):
    raw = {"stage":"source"}
    try:
        root = ROOT/"examples/tickets"
        if project=="django":
            root = storage/"unpacked"
            unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",root)
        exercise(project,root,storage/"cache",raw)
        summary = summarize(project,raw)
    except (Exception,KeyboardInterrupt) as exc:
        # Keep completed rows. Paths, subprocess arguments and stderr stay private.
        raw["error"] = dict(stage=raw.pop("stage","compare"),type=type(exc).__name__)
        if isinstance(exc,subprocess.CalledProcessError):
            raw["error"]["exit"] = exc.returncode
        summary = summarize(project,raw)
        raise
    finally:
        save(output/"raw.json",raw)
        save(output/"summary.json",summary)
        meta.update(end=utc(),dirty=bool(git("status","--porcelain","--untracked-files=no")
                                        or git("rev-parse","HEAD")!=meta["revision"]))
        save(output/"manifest.json",meta)
        seal(output)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    parser.add_argument("--project",choices=("tickets","django"),default="tickets")
    args = parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        run(args.project)
