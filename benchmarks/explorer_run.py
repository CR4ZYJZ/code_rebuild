"""Read-only architecture trials followed by checked extraction in disposable copies."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import platform
import shutil
import sys
from unittest.mock import patch

from atlas import agent, architecture, context, explorer, reasoning, cycle
from atlas.index import Index
from . import learning_run as prior
from .lab_run import scores, PROJECTS, SIDES
from .node_run import specification
from .run import git, save, timed, utc
from .verify import ROOT, load, sha, seal, check_files


def score_pair(study, rank, spec):
    base = prior.score_rank(study, spec)
    names = set(study["ids"])
    if any(not set(row["ids"]) <= names for row in rank):
        raise ValueError("Unknown candidate")
    return dict(prior=base["retrieval"],current=scores(spec["questions"],rank))


def check_paths(answer, spans, calls, proof=None):
    if proof is not None and proof != prior.fingerprint([answer["facts"],answer["hints"]]):
        return False
    def identity(e):
        return tuple(e.get(k) for k in ("source","target","line","order","condition","uncertain"))

    def includes(key, line):
        return key in spans and spans[key][0] <= line <= spans[key][1]

    known = {identity(e) for e in calls}
    drawn = {identity(e) for e in answer["edges"]}
    reached = {answer["key"]}
    if not drawn <= known or answer["key"] not in spans:
        return False
    for e in answer["edges"]:
        if not includes(e["source"],e["line"]) or e["target"] not in spans:
            return False
    for p in answer["paths"]:
        pos = answer["key"]
        for e in p["sites"]:
            if identity(e) not in drawn or e["source"] != pos:
                return False
            pos = e["target"]
        if pos != p["target"] or pos in reached:
            return False
        reached.add(pos)
    return (reached == set(spans) and all(includes(e["id"],e["line"])
            for e in answer["facts"] + answer["hints"]))


def trial(project, storage, item):
    source = ROOT/"examples/tickets"
    if project == "django":
        source = storage/"django"
        prior.unpack(ROOT/".local/django-5.2.9-py3-none-any.whl", source)
        prior.upstream(storage/"tests")
    root = storage/("study-"+project)
    cache = storage/"cache"
    shutil.copytree(source, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    question = load(prior.QUESTIONS)[project]
    with closing(Index(root, cache)) as idx:
        snapshot = idx.refresh()["snapshot"]
        if snapshot != PROJECTS[project]:
            raise ValueError("Project drift")
        page, cold = timed(explorer.explore, idx)
        answer, ns = timed(reasoning.explain, idx, question)
        item.update(snapshot=snapshot, stats=page["stats"], cold_ns=cold, question=question,
                    answer=answer, query_ns=ns)
        key = answer["key"]
        selected, elapsed = timed(explorer.explore, idx, key, page["stamp"])
        graph = architecture.projection(idx)
        ids = [key] + [p["target"] for p in answer["paths"]]
        checked = []
        for k in ids:
            control = idx.node(k)["control"]
            guards = context.guards(control)
            for edge in graph.sites[k]:
                if edge["source"]==k and edge["target"] in ids:
                    guarded = context.guarded(edge, guards, control)
                    if guarded:
                        checked.append(guarded)
        evidence = []
        for field in ("facts","hints"):
            rows = []
            for row in answer[field]:
                n = idx.node(row["id"])
                actual = n["source"].split("\n")[row["line"]-n["start"]].strip()[:200]
                rows.append(dict(row,text=actual))
            evidence.append(rows)
        item.update(focus_ns=elapsed, trail=[c["id"] for c in selected["trail"]],
                    spans={k:[idx.node(k)["start"],idx.node(k)["end"]] for k in ids},
                    calls=checked, proof=prior.fingerprint(evidence))
        # Traverse every page of the highest-degree function, including neighbours outside its file.
        hub = max(graph.adj, key=lambda k: graph.nodes[k]["incoming"]+graph.nodes[k]["outgoing"])
        rows = []
        sites = [e for e in graph.sites[hub] if (e["source"],e["order"]) not in graph.inactive]
        total = max(len({e[end] for e in sites if e[end]!=hub}) for end in ("source","target"))
        for offset in range(0, total, 6):
            result, ns = timed(explorer.explore, idx, hub, page["stamp"], offset)
            rows.append(dict(ns=ns, offset=offset, **{side:[[v["node"]["id"],v["count"]]
                for v in result[side]["items"]] for side in ("incoming","outgoing")}))
        item.update(hub=hub, pages=rows, sites=sites)
        prior.review_group(idx,project,item)
    with closing(Index(root,cache)) as idx:
        idx.refresh()
        spec = specification(project)
        item["memory"] = context.pack(idx,spec["key"])["reviews"]
        proposal = agent.suggest(idx,spec["key"],"沿用已确认业务组","reviewed")
        item["agent"] = dict(keys=proposal["plan"]["keys"],blocked=proposal["plan"]["blocked"])
        prior.paired(idx,project,storage,item,layout="flow")
        item["after"] = idx.refresh()["snapshot"]
        prior.drift(idx,project,item)
    item["source_after"] = prior.source_hash(source)


def project_result(project, item):
    spec = specification(project)
    key, ids = spec["key"], sorted(spec["keys"])
    expected = PROJECTS[project]
    comparison = cycle.compare(item,ids)
    answer = item["answer"]
    edit, order = item["edit"], item["order"]
    pages = item["pages"]
    hub = item["hub"]
    valid = all(r["offset"] == i*6 and r["ns"] >= 0 for i,r in enumerate(pages))
    for side, end in (("incoming","source"),("outgoing","target")):
        counts = {}
        for e in item["sites"]:
            if e[end]!=hub:
                counts[e[end]] = counts.get(e[end],0)+1
        seen = [pair for r in pages for pair in r[side]]
        valid &= (bool(pages) and len(seen)==len(counts) and dict(seen)==counts
                  and all(len(r[side])<=6 for r in pages))
    def unchanged(k):
        return all(order["before"][k][field]==order["after"][k][field]
                   for field in ("source","body","signature","calls"))
    physical = sorted(ids, key=lambda k: order["after"][k]["line"])
    drift = item["drift"]
    target = "access.py::read_roles" if project == "tickets" else "django/core/paginator.py::Paginator._get_page"
    suite_hash = ("5feabd510dcd746f6440bbc8c74518f0a1dafc7e277db1c58dd8512bd57f12ff"
                  if project=="django" else sha(ROOT/"benchmarks/suite_probe.py"))
    checks = dict(
        source=item["after"]==item["snapshot"]==item["source_after"]==item["restored"]==
               item["hashes"]["baseline"]==expected and item["hashes"]["candidate"]!=expected,
        query=item["question"]==load(prior.QUESTIONS)[project] and answer["key"]==key
              and sorted(item["spans"])==ids and item["trail"][-1]==key and len(item["trail"])==3,
        citations=check_paths(answer,item["spans"],item["calls"],item["proof"])
                  and bool(answer["facts"]) and len(answer["edges"])==len(item["calls"]), pagination=valid,
        recall=item["memory"]==[1] and item["agent"]==dict(keys=ids,blocked=[])
               and drift["target"]==target and target in drift["changes"] and drift["snapshot"]!=expected
               and not drift["active"] and not drift["aliases"],
        sync=edit["revision"]==2 and edit["conflict"] and edit["changes"]==[dict(key=edit["target"],fields=["source"])]
             and order["arrangement"]==physical and physical[0]==key and all(map(unchanged,ids))
             and sorted(item["mapping"])==item["selected"]==ids,
        behavior=item["suite_hash"]==suite_hash and comparison["status"]=="matched" and item["cases"]==spec["cases"] and all(
            prior.expected_suite(project,item["suites"][s]["rows"]) for s in SIDES))
    return dict(checks=checks, functions=item["stats"]["functions"], paths=len(answer["paths"]),
                calls=len(answer["edges"]),facts=len(answer["facts"]), hints=len(answer["hints"]),
                pages=len(pages), matched=comparison["matched"],
                moved=sum(order["before"][k]["line"]!=order["after"][k]["line"] for k in ids),
                suite=prior.suite_result(item["suites"]["baseline"]["rows"]))


def summarize(raw):
    projects = {k:project_result(k,raw[k]) for k in PROJECTS}
    known = {k:score_pair(raw[k],raw[k]["intent"],load(path))
             for k,path in (("click",prior.CLICK),("rich",prior.BLIND))}
    passed = not raw["requests"] and all(all(p["checks"].values()) for p in projects.values())
    return dict(status="matched" if passed else "failed",projects=projects,regression=known)


def verify(folder):
    check_files(folder)
    meta = load(folder/"manifest.json")
    if (meta["format"]!="explorer/1" or meta["dirty"] or meta["wheel"]!=prior.WHEEL_HASH
            or meta["sdist"]!=prior.SOURCE or meta["deps"]!=prior.DEPS
            or any(sha(p)!=h or meta["inputs"][p.relative_to(ROOT).as_posix()]!=h
                   for p,h in prior.INPUTS.items())):
        raise ValueError("Inputs changed")
    result = summarize(load(folder/"raw.json"))
    if result != load(folder/"summary.json") or result["status"]!="matched":
        raise ValueError("Inconsistent archive")
    print(folder.name,result,flush=True)


def run():
    if git("status","--porcelain") or any(sha(p)!=h for p,h in prior.INPUTS.items()):
        raise ValueError("Use a clean checkout and the pinned study inputs")
    name = datetime.now(timezone.utc).strftime("explorer-%Y%m%dT%H%M%SZ")
    out, storage = ROOT/"benchmarks/runs"/name, ROOT/".local"/name
    out.mkdir(parents=True)
    storage.mkdir(parents=True)
    print(name,flush=True)
    meta = dict(format="explorer/1", revision=git("rev-parse","HEAD"), start=utc(),
                platform=platform.system(), python=sys.version, wheel=prior.WHEEL_HASH,
                sdist=prior.SOURCE, deps=prior.DEPS,
                inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","examples","tests","benchmarks").splitlines()})
    raw, summary = {}, dict(status="failed")
    with patch("atlas.providers.post", side_effect=RuntimeError("Offline trials")) as guard:
        try:
            for project in ("tickets","django"):
                raw[project] = {}
                trial(project,storage,raw[project])
                report = project_result(project,raw[project])
                print(project,report,flush=True)
                if not all(report["checks"].values()):
                    raise ValueError("Review project trial")
            for name,path in (("click",prior.CLICK),("rich",prior.BLIND)):
                spec = load(path)
                item = raw[name] = dict(intent=[])
                prior.evaluation(name,spec,storage,item)
                with closing(Index(storage/("unseen-"+name),storage/"cache")) as idx:
                    idx.refresh()
                    for q,_ in spec["questions"]:
                        view, ns = timed(reasoning.explain,idx,q)
                        item["intent"].append(dict(query=q,ids=[h["id"] for h in view["candidates"]],ns=ns))
            raw["requests"] = guard.call_count
            summary = summarize(raw)
        finally:
            raw["requests"] = guard.call_count
            save(out/"raw.json",raw)
            save(out/"summary.json",summary)
            meta.update(end=utc(), dirty=bool(git("status","--porcelain","--untracked-files=no")
                                           or git("rev-parse","HEAD")!=meta["revision"]))
            save(out/"manifest.json",meta)
            seal(out)
    verify(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    args = parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        run()
