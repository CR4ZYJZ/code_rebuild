"""Compare human-checkable control paths, two local caches and saved drawings."""
import argparse
from pathlib import Path
from atlas import branches,context,knowledge,sheets
from atlas.registry import fingerprint
from . import panorama_run as base,focus_run as prior
from .run import timed
from .verify import load

SCHEMA="branches/1"
EXPECTED={
    "tickets":([("raise",[8,16]),("return",[8,9,10,13,14,17]),("return",[8,9,12,13,14,17])],
               [[10,3],[12,8]]),
    "django":([("return",[79,80,85]),("raise",[79,80,81,83]),("return",[79,80,81,82,85]),
               ("return",[79,80,81,83,84,85])],[[85,94]]*6)
}


def valid(project,full,targeted):
    expected,chains=EXPECTED[project]
    if full["key"]!=targeted["key"] or full["target"] or not targeted["target"]:
        return False
    for result in (full,targeted):
        if result["bounded"] or len(set(p["id"] for p in result["paths"]))!=len(result["paths"]):
            return False
        for path in result["paths"]:
            steps=path["steps"]
            if branches._describe(steps,path["chain"],path["outcome"])!=path:
                return False
            if path["chain"]!=[s["calls"][0] for s in steps if s["label"]=="调用"]:
                return False
            parent=result["key"]
            for site in path["chain"]:
                if site["source"]!=parent:
                    return False
                parent=site["target"]
            if result["target"] and (parent!=result["target"] or path["outcome"]!="target"):
                return False
    endings=[(p["outcome"],[s["line"] for s in p["steps"]]) for p in full["paths"]]
    calls=[[e["line"] for e in p["chain"]] for p in targeted["paths"]]
    prefixes=[[s["line"] for s in p["steps"]] for p in targeted["paths"]]
    returns=([[8,9,10,3],[8,9,12,8]] if project=="tickets" else
             [lines+[89,90,91,92]+tail for status,lines in expected if status=="return"
              for tail in ([94],[93,94])])
    return sorted(endings)==sorted(expected) and sorted(calls)==chains and sorted(prefixes)==sorted(returns)


def study(index,project,item):
    q=load(prior.QUESTIONS)[project][0][0]
    item["answers"]=[]
    for _ in range(2):
        data,ns=timed(lambda:knowledge.search(index,q,selection="precise"))
        item["answers"].append(dict(query=q,ns=ns,cached=data["cached"],hits=fingerprint(data["hits"])))
    route=item["route"]
    key,dst,stamp=(route[k] for k in ("focus","target","stamp"))
    for name,to in (("entry",""),("targeted",dst),("repeat",dst)):
        item[name],item[name+"_ns"]=timed(branches.analyze,index,key,to,stamp)
    packed=context.pack(index,key,dst,budget=3000)
    item["context"]={k:packed[k] for k in ("used","alternatives","budget","partial_routes")}
    prior.study(index,project,item)
    keys=[n["id"] for n in item["focus"]["nodes"]]
    view=sheets.load(index,keys,stamp)
    drawing=dict(positions={k:[30+i*272,30+j*158] for i,col in enumerate(view["layout"]) for j,k in enumerate(col)},
                 groups=[dict(name="核验选区",keys=keys[:2])])
    saved=sheets.save(index,keys,stamp,0,drawing)
    conflict=False
    try:
        sheets.save(index,keys,stamp,0,drawing)
    except ValueError:
        conflict=True
    item["sheet"]=dict(saved=saved,conflict=conflict,drawing=drawing,reloaded=sheets.load(index,keys,stamp))


def assess(project,item):
    result=prior.assess(project,item)
    full,targeted,repeat=(item[k] for k in ("entry","targeted","repeat"))
    sites={base.witness(e) for e in item["path_sites"]}
    a,b=item["answers"]
    doc=item["context"]
    draft=item["sheet"]
    opened=draft["reloaded"]
    result["checks"].update(
        paths=valid(project,full,targeted) and full["key"]==item["route"]["focus"]
            and targeted["target"]==item["route"]["target"]
            and all(base.witness(e) in sites for p in targeted["paths"] for e in p["chain"]),
        branches=targeted["paths"]==repeat["paths"] and repeat["cache"]["built"]==0
            and repeat["cache"]["reused"]>0 and full["cache"]["built"]==1,
        cache=not a["cached"] and b["cached"] and a["hits"]==b["hits"]
            and a["query"]==b["query"]==item["queries"][0]["query"],
        prompt=doc["used"]<=doc["budget"] and doc["alternatives"]==[p["id"] for p in targeted["paths"][:4]]
            and doc["partial_routes"]==(len(targeted["paths"])>4),
        sheet=draft["conflict"] and not opened["stale"] and opened["revision"]==draft["saved"]["revision"]==1
            and draft["drawing"]==opened["drawing"]
            and set(draft["drawing"]["positions"])=={n["id"] for n in item["focus"]["nodes"]})
    result.update(endings=len(full["paths"]),routes=len(targeted["paths"]),reused=repeat["cache"]["reused"],
                  answer_ns=[a["ns"],b["ns"]],route_ns=[item["targeted_ns"],item["repeat_ns"]])
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    if args.verify:
        base.verify(args.verify,assess,SCHEMA)
    else:
        base.run(study,assess,SCHEMA)
