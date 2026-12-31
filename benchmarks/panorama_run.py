"""Measure graph coverage, knowledge reuse and physical splits on pinned local sources."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import platform
import shutil
import sys
from unittest.mock import patch

from atlas import architecture, cycle, knowledge, panorama
from atlas.index import Index
from . import learning_run as prior
from .lab_run import PROJECTS,SIDES
from .node_run import specification
from .run import git,save,timed,utc
from .verify import ROOT,load,sha,seal,check_files


def valid_graph(data,functions,calls):
    if data["functions"]!=functions or data["calls"]!=calls:
        return False
    leaves=data["leaves"]
    if (sum(r["size"] for r in leaves.values())!=functions or
            sum(r["internal"] for r in leaves.values())!=data["internal"] or
            data["internal"]+sum(r["count"] for r in data["edges"])!=calls):
        return False
    edges={(e["source"],e["target"]):e for e in data["edges"]}
    if len(edges)!=len(data["edges"]) or any(a not in leaves or b not in leaves or a==b for a,b in edges):
        return False
    key=data["focus"]
    for e in data["path"]:
        pair=(key,e["target"])
        if e["source"]!=key or pair not in edges or not edges[pair]["highlight"] or edges[pair]["sample"]!=e:
            return False
        key=e["target"]
    return (not data["target"] or (data["found"] and key==data["target"])) and (
        sum(e["highlight"] for e in data["edges"])==len(data["path"]))


def valid_parts(item,keys,module):
    parts=item["parts"]
    if set(parts)!=set(keys) or len(set(parts.values()))<2 or set(item["mapping"])!=set(keys):
        return False
    for key,part in parts.items():
        path=item["mapping"][key].split("::")[0]
        if Path(path).parts[-2:]!=("_atlas_"+module+"__"+part,"handler.py"):
            return False
    return bool(item["crossings"]) and all(
        parts[e["source"]]==e["before"] and parts[e["target"]]==e["after"] and e["before"]!=e["after"]
        for e in item["crossings"])


def assignments(project):
    spec=specification(project)
    if project=="tickets":
        return {k:{"review":"workflow","access":"permissions","actions":"decisions"}[k.split(".")[0]]
                for k in spec["keys"]}
    return {k:("validation" if k.endswith(".validate_number") else "pagination") for k in spec["keys"]}


def trial(project,storage,item):
    source=ROOT/"examples/tickets"
    if project=="django":
        source=storage/"django"
        prior.unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",source)
        prior.upstream(storage/"tests")
    root=storage/("sample-"+project)
    shutil.copytree(source,root,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    cache=storage/"cache"
    spec=specification(project)
    with closing(Index(root,cache)) as idx:
        item["snapshot"]=idx.refresh()["snapshot"]
        if item["snapshot"]!=PROJECTS[project]:
            raise ValueError("Source drift")
        overview,item["overview_ns"]=timed(panorama.view,idx)
        item["overview"]=overview
        graph=architecture.projection(idx)
        item.update(functions=len(graph.adj),calls=len(graph.calls)-len(graph.inactive))
        q=load(prior.QUESTIONS)[project]
        library,item["knowledge_ns"]=timed(knowledge.search,idx,q)
        item["knowledge"]=library
        key=library["hits"][0]["match"]
        target=next(k for k in spec["keys"] if k.endswith("::set_status" if project=="tickets" else "._get_page"))
        expanded={m["id"]:0 for m in overview["modules"][:2]}
        item["route"],item["route_ns"]=timed(panorama.view,idx,expanded,key,target,overview["stamp"])
        item["path_sites"]=[e for e in graph.calls if e["source"] in spec["keys"] and e["target"] in spec["keys"]]
        item["report"],item["review_ns"]=timed(panorama.health,idx)
        prior.review_group(idx,project,item)
        item["updated"]=knowledge.search(idx,prior.ALIASES[project])
    with closing(Index(root,cache)) as idx:
        idx.refresh()
        item["warm"],item["warm_ns"]=timed(knowledge.search,idx,prior.ALIASES[project])
        parts=assignments(project)
        prior.paired(idx,project,storage,item,layout="flow",parts=parts)
        item["after"]=idx.refresh()["snapshot"]
        prior.drift(idx,project,item)
    item["source_after"]=prior.source_hash(source)


def assess(project,item):
    spec=specification(project)
    keys=spec["keys"]
    key=spec["key"]
    report=item["report"]
    route=item["route"]
    edit=item["edit"]
    order=item["order"]
    coverage=all(valid_graph(item[k],item["functions"],item["calls"]) for k in ("overview","route"))
    def edge(e):
        return e["source"],e["target"],e["line"],e["order"]
    sites={edge(e) for e in item["path_sites"]}
    changed=item["drift"]
    library=item["knowledge"]
    done=cycle.compare(item,keys)
    suite_hash=("5feabd510dcd746f6440bbc8c74518f0a1dafc7e277db1c58dd8512bd57f12ff"
                if project=="django" else sha(ROOT/"benchmarks/suite_probe.py"))
    crossing={(e["source"],e["target"],e["order"]) for e in item["crossings"]}
    parts=assignments(project)
    expected={(e["source"],e["target"],e["order"]) for e in item["path_sites"]
              if parts[e["source"]]!=parts[e["target"]]}
    checks=dict(source=item["snapshot"]==PROJECTS[project]==item["after"]==item["hashes"]["baseline"]==
                      item["source_after"]==item["restored"]!=item["hashes"]["candidate"],
        graph=coverage and route["focus"]==key and len(route["path"])==2 and
              all(edge(e) in sites for e in route["path"]),
        knowledge=library["hits"][0]["match"]==key and library["count"]==library["built"] and
                  item["updated"]["hits"]==item["warm"]["hits"] and item["warm"]["built"]==0 and
                  item["warm"]["hits"][0]["kind"]=="manual" and item["warm"]["hits"][0]["match"]==key and
                  changed["target"] in changed["changes"] and not changed["active"] and not changed["aliases"],
        diagnostics=sum(report["counts"].values())==report["total"] and
                    all(row["evidence"] and row["action"] for row in report["items"]),
        parts=valid_parts(item,keys,spec["module"]+"_next") and item["parts"]==parts and
              crossing==expected and len(crossing)==len(item["crossings"]),
        sync=edit["revision"]==2 and edit["conflict"] and
             edit["changes"]==[dict(key=edit["target"],fields=["source"])] and
             all(order["before"][k][f]==order["after"][k][f] for k in keys
                 for f in ("source","body","calls","signature")),
        behavior=done["status"]=="matched" and item["cases"]==spec["cases"] and item["suite_hash"]==suite_hash
                 and all(prior.expected_suite(project,item["suites"][s]["rows"]) for s in SIDES))
    return dict(checks=checks,functions=item["functions"],calls=item["calls"],cards=library["count"],
                updated=item["updated"]["built"],issues=report["counts"],matched=done["matched"],
                parts=len(set(parts.values())),crossings=len(crossing),
                suite=prior.suite_result(item["suites"]["baseline"]["rows"]))


def verify(folder):
    check_files(folder)
    raw=load(folder/"raw.json")
    meta=load(folder/"manifest.json")
    if (meta["format"]!="panorama/1" or meta["drift"] or raw["requests"] or
            meta["wheel"]!=prior.WHEEL_HASH or meta["sdist"]!=prior.SOURCE or meta["deps"]!=prior.DEPS):
        raise ValueError("Wrong inputs")
    result={p:assess(p,raw[p]) for p in PROJECTS}
    if result!=load(folder/"summary.json") or not all(all(v["checks"].values()) for v in result.values()):
        raise ValueError("Verification failed")
    print(folder.name,result,flush=True)


def inputs():
    tracked=git("ls-files","--cached","--others","--exclude-standard","atlas","tests","examples","benchmarks")
    return {p:sha(ROOT/p) for p in tracked.splitlines()}


def run():
    name=datetime.now(timezone.utc).strftime("panorama-%Y%m%dT%H%M%SZ")
    folder,storage=ROOT/"benchmarks/runs"/name,ROOT/".local"/name
    folder.mkdir(parents=True)
    storage.mkdir(parents=True)
    print(name,flush=True)
    meta=dict(format="panorama/1",start=utc(),revision=git("rev-parse","HEAD"),
              dirty=bool(git("status","--porcelain")),inputs=inputs(),python=sys.version,
              platform=platform.system(),wheel=prior.WHEEL_HASH,sdist=prior.SOURCE,deps=prior.DEPS)
    raw,summary={},{}
    with patch("atlas.providers.post",side_effect=RuntimeError("Offline")) as guard:
        try:
            for project in ("tickets","django"):
                raw[project]={}
                trial(project,storage,raw[project])
                summary[project]=assess(project,raw[project])
                print(project,summary[project],flush=True)
                if not all(summary[project]["checks"].values()):
                    raise ValueError("Review trial before continuing")
        finally:
            raw["requests"]=guard.call_count
            meta.update(end=utc(),drift=meta["inputs"]!=inputs() or meta["revision"]!=git("rev-parse","HEAD"))
            save(folder/"manifest.json",meta)
            save(folder/"raw.json",raw)
            save(folder/"summary.json",summary)
            seal(folder)
    verify(folder)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        run()
