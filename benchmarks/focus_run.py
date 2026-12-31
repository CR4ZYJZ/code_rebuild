"""Reproducible local query pairs, call neighborhoods, feedback and migration coverage."""
import argparse
from pathlib import Path

from atlas import focus, knowledge, migration, panorama
from . import panorama_run as base
from .run import timed
from .verify import ROOT,load

QUESTIONS=ROOT/"benchmarks/focus_questions.json"
SCHEMA="focus/1"


def compare_queries(index,project):
    rows=[]
    for query,expected in load(QUESTIONS)[project]:
        row=dict(query=query,expected=expected)
        for mode in ("all","precise"):
            data,ns=timed(lambda:knowledge.search(index,query,selection=mode))
            row[mode]=dict(total=data["total"],candidates=data["candidates"],ns=ns,
                hits=[{k:v for k,v in hit.items() if k in ("match","score","terms","support","why")}
                      for hit in data["hits"][:5]])
        rows.append(row)
    return rows


def metrics(rows,mode):
    result=dict(first=0,top5=0,positive=0,empty_correct=0,negative=0,cards=0)
    for row in rows:
        expected=row["expected"]
        hits=[r["match"] for r in row[mode]["hits"]]
        result["cards"]+=row[mode]["total"]
        if expected is None:
            result["negative"]+=1
            result["empty_correct"]+=row[mode]["total"]==0
        else:
            result["positive"]+=1
            result["first"]+=hits[:1]==[expected]
            result["top5"]+=expected in hits[:5]
    return result


def study(index,project,item):
    item["queries"]=compare_queries(index,project)
    path=item["route"]
    args=(index,path["focus"],path["stamp"],path["target"])
    item["focus"],item["focus_ns"]=timed(focus.around,*args)
    item["only"]=focus.around(*args,only=True)
    row=item["report"]["items"][0]
    item["feedback"]=panorama.decide(index,path["stamp"],row["id"],0,"priority","固定脚本标记优先核查")
    item["coverage_queries"]=[]
    graph=base.architecture.projection(index)
    witnesses={base.witness(e) for e in graph.calls if (e["source"],e["order"]) not in graph.inactive}
    for q in item["queries"]:
        for h in q["precise"]["hits"]:
            for e in h["support"]:
                if base.witness(e) not in witnesses:
                    raise ValueError("Unobserved static call")
                item["coverage_queries"].append(list(base.witness(e)))


def valid_focus(view):
    ids=[n["id"] for n in view["nodes"]]
    flat=[k for col in view["layout"] for k in col]
    if len(ids)!=len(set(ids)) or sorted(ids)!=sorted(flat) or not 1<=len(ids)<=24:
        return False
    columns={k:i for i,col in enumerate(view["layout"]) for k in col}
    pairs={(e["source"],e["target"]) for e in view["edges"]}
    if len(pairs)!=len(view["edges"]) or any(a not in columns or b not in columns for a,b in pairs):
        return False
    layout,cycles=focus.layers(ids,pairs)
    if view["layout"]!=layout or view["cycles"]!=cycles:
        return False
    path={(e["source"],e["target"]):e for e in view["path"]}
    for e in view["edges"]:
        pair=e["source"],e["target"]
        if (e["count"]<1 or base.witness(e["sample"])[:2]!=pair or e["highlight"]!=(pair in path)
                or (pair in path and e["sample"]!=path[pair])):
            return False
    return set(path)<=pairs


def assess(project,item):
    result=base.assess(project,item)
    rows=item["queries"]
    selected=item["focus"]
    only=item["only"]
    path=item["route"]["path"]
    feedback=item["reopened"]
    coverage=migration.coverage(item["crossings"],item["baseline"]["rows"],item["candidate"]["rows"])
    supports=[]
    for q in rows:
        for h in q["precise"]["hits"]:
            key=h["match"]
            for e in h["support"]:
                if key!=e["source"]:
                    raise ValueError("Broken evidence chain")
                key=e["target"]
                supports.append(list(base.witness(e)))
    result["checks"].update(
        queries=[[r["query"],r["expected"]] for r in rows]==load(QUESTIONS)[project] and
            all(r["all"]["total"]==r["precise"]["candidates"]>=r["precise"]["total"] and
                all(len(r[m]["hits"])==min(5,r[m]["total"]) for m in ("all","precise")) for r in rows)
            and supports==item["coverage_queries"],
        focus=all(valid_focus(v) and v["path"]==path and v["found"] for v in (selected,only))
            and len(only["nodes"])==3 and len(only["edges"])==2,
        feedback=feedback["id"]==item["feedback"]["id"]==item["report"]["items"][0]["id"]
            and feedback["revision"]==1 and feedback["state"]=="priority",
        batches=item["migration"]==migration.schedule(item["packages"],item["crossings"]),
        observed=coverage["status"]=="covered")
    result.update(retrieval={m:metrics(rows,m) for m in ("all","precise")},coverage=coverage,
                  focused=len(selected["nodes"]),boundary=selected["boundary"])
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    if args.verify:
        base.verify(args.verify,assess,SCHEMA)
    else:
        base.run(study,assess,SCHEMA)
