"""Held-out, offline paired questions. Parse the fixed distribution without importing it."""
from importlib.metadata import distribution
import argparse
from datetime import datetime,timezone
from contextlib import closing
from pathlib import Path
import sys
from unittest.mock import patch
from atlas.index import Index
from . import hybrid_run as study
from .run import git,save,utc
from .verify import ROOT,check_files,load,seal,sha

SPEC=ROOT/"benchmarks/holdout_plot.json"


def questions():
    spec=load(SPEC)
    return spec["queries"]+[[q,target] for q,(_,target) in zip(spec["english"],spec["queries"])]


def report(raw):
    spec=load(SPEC)
    rows=raw["ranking"]
    n=len(spec["queries"])
    if (raw["snapshot"]!=raw["after"] or raw["snapshot"]!=spec["digest"] or
            [[r["query"],r["expected"]] for r in rows]!=questions() or not all(r["hybrid"]["same"] for r in rows)):
        raise ValueError("Coverage or query drift")
    return {key:{m:study.metrics(part,m) for m in study.MODES}
            for key,part in (("zh",rows[:n]),("en",rows[n:]))}


def verify(folder):
    check_files(folder)
    meta=load(folder/"manifest.json")
    if meta["dirty"] or meta["drift"] or meta["requests"] or meta["spec"]!=sha(SPEC):
        raise ValueError("Unexpected inputs")
    summary=report(load(folder/"raw.json"))
    if summary!=load(folder/"summary.json"):
        raise ValueError("Invalid metrics")
    print(folder.name,summary)


def stage(root):
    spec=load(SPEC)
    dist=distribution("matplotlib")
    if dist.version!=spec["version"]:
        raise ValueError("Distribution mismatch")
    root.mkdir(parents=True)
    for p in dist.files:
        if p.parts[0]!="matplotlib" or p.suffix!=".py" or "tests" in p.parts or "__pycache__" in p.parts:
            continue
        dest=root.joinpath(*p.parts)
        if not dest.resolve().is_relative_to(root) or not p.locate().resolve().is_relative_to(dist.locate_file("matplotlib").resolve()):
            raise ValueError("Invalid path")
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open("xb") as out:
            out.write(p.locate().read_bytes())
    if study.inventory(root)!=spec["digest"] or len(list(root.rglob("*.py")))!=spec["files"]:
        raise ValueError("Input mismatch")


def run():
    if git("status","--porcelain"):
        raise ValueError("Clean checkout required")
    name=datetime.now(timezone.utc).strftime("plot-%Y%m%dT%H%M%SZ")
    print(name,flush=True)
    folder=ROOT/"benchmarks/runs"/name
    folder.mkdir(parents=True)
    storage=ROOT/".local"/name
    root=storage/"source"
    stage(root)
    meta=dict(format="plot/1",revision=git("rev-parse","HEAD"),dirty=False,inputs=study.base.inputs(),
              start=utc(),python=sys.version,spec=sha(SPEC))
    raw,summary={},{}
    with patch("atlas.providers.post",side_effect=RuntimeError("Offline")) as guard:
        try:
            with closing(Index(root,storage/"cache")) as idx:
                raw["snapshot"]=idx.refresh()["snapshot"]
                study.measure(idx,"plot",raw,questions())
                raw["after"]=study.inventory(root)
            summary=report(raw)
        finally:
            meta.update(end=utc(),requests=guard.call_count,drift=meta["inputs"]!=study.base.inputs()
                        or meta["revision"]!=git("rev-parse","HEAD"))
            save(folder/"manifest.json",meta)
            save(folder/"raw.json",raw)
            save(folder/"summary.json",summary)
            seal(folder)
    verify(folder)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    verify(args.verify) if args.verify else run()
