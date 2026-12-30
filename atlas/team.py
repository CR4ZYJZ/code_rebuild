"""Cooperating local roles. Only a trusted offline host supplies a test runner."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from . import architecture,boundary,cycle,sandbox,sync
from .registry import fingerprint
from .snapshot import consistent

FIELDS=("cases","baseline","candidate","suites","patch")


def handoff(chain,role,data):
    record=dict(parent=chain[-1]["digest"] if chain else "",role=role,data=deepcopy(data))
    chain.append(dict(record,digest=fingerprint(record)))


@consistent
def architect(index,view):
    if not view["key"] or boundary.discover(index,view["query"],view["limit"])!=view:
        raise ValueError("Stale boundary")
    graph=architecture.projection(index)
    keys=sorted(m["id"] for m in view["members"])
    groups={graph.nodes[k]["business"] for k in keys}
    external=sorted(m["id"] for m in view["members"] if m["external_callers"])
    return dict(snapshot=graph.snapshot,map=graph.stamp,boundary=view["stamp"],keys=keys,
                modules=len({graph.nodes[k]["module"] for k in keys}),groups=sorted(groups),
                shared=sorted(k for k in keys if graph.nodes[graph.nodes[k]["business"]]["basis"]=="shared"),
                external=external,truncated=view["truncated"])


def extraction(chain,view,plan):
    scope=chain[0]["data"]
    keys=set(plan["keys"])
    if (plan["key"]!=view["key"] or not keys<=set(scope["keys"])
            or cycle.connected(view,keys)!=keys or plan["snapshot"]!=scope["snapshot"]
            or plan["stamp"]!=fingerprint({k:v for k,v in plan.items() if k!="stamp"})):
        raise ValueError("Disconnected or changed plan")
    handoff(chain,"extraction",dict(keys=plan["keys"],module=plan["module"],stamp=plan["stamp"],
                                    blocked=plan["blocked"],patch=sha256(plan["diff"].encode()).hexdigest()))


def propose(index,view,session=None):
    chain=[]
    handoff(chain,"architecture",architect(index,view))
    proposal=cycle.propose(index,view,session)
    if proposal["plan"]:
        extraction(chain,view,proposal["plan"])
    proposal["team"]=chain
    return proposal


def inspect_copy(index,job):
    path=Path(job["directory"])
    current=sync.scan(index,job["job"])
    if current["blocked"] or current["dirty"] or not index.matches_disk():
        raise ValueError("Workspace changed")
    for side in ("baseline","candidate"):
        root=path/side
        files={p.relative_to(root).as_posix():sha256(p.read_bytes()).hexdigest()
               for p in root.rglob("*") if p.is_file()}
        if fingerprint(files)!=job["hashes"][side]:
            raise ValueError("Copy changed")
    return dict(graph=fingerprint(current["nodes"]),patch=sha256((path/"change.diff").read_bytes()).hexdigest(),
                stamp=job["stamp"],hashes=deepcopy(job["hashes"]),mapping=deepcopy(job["mapping"]))


def review(view,run,cases,expected,final=None):
    """Recompute verdicts independently from observations, including each replan."""
    chain=run["handoffs"]
    scope,plan=[r["data"] for r in chain[:2]]
    requested=sorted(m["id"] for m in view["members"])
    if (scope["snapshot"]!=view["snapshot"] or scope["boundary"]!=view["stamp"]
            or fingerprint({k:v for k,v in view.items() if k!="stamp"})!=view["stamp"]
            or requested!=scope["keys"] or requested!=run["requested"] or not run["attempts"]):
        raise ValueError("Review scope mismatch")
    keys=plan["keys"]
    attempts=run["attempts"]
    reviews=[]
    records=iter(chain[2:])
    for i,step in enumerate(attempts,1):
        if (step["number"]!=i or i>3 or step["keys"]!=keys or keys!=sorted(set(keys))
                or not set(keys)<=set(requested) or view["key"] not in keys
                or cycle.connected(view,set(keys))!=set(keys) or step["module"]!=plan["module"]
                or i==1 and (plan["stamp"]!=step["stamp"] or plan["blocked"]!=step["blocked"])):
            raise ValueError("Review plan mismatch")
        status="blocked"
        missed=[]
        if "comparison" in step:
            record=next(records,None)
            if not record or record["role"]!="verification" or step["blocked"]:
                raise ValueError("Missing verifier")
            check=record["data"]
            obs=final if final is not None and i==len(attempts) else step["observations"]
            report={k:obs[k] for k in FIELDS}
            compared=cycle.compare(report,keys)
            if (compared!=step["comparison"] or check["observations"]!=fingerprint(report)
                    or any(check[k]!=step[k] for k in ("mapping","stamp","graph","hashes"))
                    or sorted(step["mapping"])!=keys or step["hashes"]["baseline"]!=scope["snapshot"]
                    or step["hashes"]["candidate"]==scope["snapshot"] or report["patch"]!=check["patch"]
                    or (i==1 and check["patch"]!=plan["patch"])):
                raise ValueError("Mismatched observation or copy")
            status=compared["status"]
            for side in ("baseline","candidate"):
                observed={k for row in report[side].get("rows",[]) for k in row.get("trace",[])}
                missed.extend(sorted(set(keys)-observed))
            if (missed or report["cases"]!=cases or
                    not all(expected(report["suites"][s]["rows"]) for s in ("baseline","candidate"))):
                status="unverified"
        if i<len(attempts):
            if status not in ("different","blocked") or not step.get("retained"):
                raise ValueError("Unexpected retry")
            keys=sorted(set(keys)-set(step["retained"]))
        reviews.append(dict(number=i,status=status,missing=sorted(set(missed)),
                            attempt=fingerprint({k:v for k,v in step.items() if k!="observations"})))
    if next(records,None) is not None:
        raise ValueError("Unconsumed verification")
    if status=="matched" and (keys!=requested or view["truncated"]):
        status="partial"
    return dict(status=status,rounds=reviews,cases=fingerprint(cases))


def audit(view,run,cases,expected,final=None):
    chain=[]
    for r in run["handoffs"]:
        handoff(chain,r["role"],r["data"])
    if (chain!=run["handoffs"] or len(chain)<3 or chain[-1]["role"]!="review"
            or [r["role"] for r in chain[:2]]!=["architecture","extraction"]):
        raise ValueError("Invalid chain")
    verdict=review(view,dict(run,handoffs=chain[:-1]),cases,expected,final)
    if verdict!=chain[-1]["data"] or verdict["status"]!=run["status"]:
        raise ValueError("Verdict changed")
    return verdict["status"]


def run(index,view,proposal,inspect,*,cases,expected,journal=None):
    chain=[]
    handoff(chain,"architecture",architect(index,view))
    plan=proposal["plan"]
    extraction(chain,view,plan)
    if chain!=proposal["team"] or sandbox.preview(index,view["key"],plan["keys"],plan["module"])!=plan:
        raise ValueError("Changed handoff")
    policy=deepcopy(cases)
    result={} if journal is None else journal
    result["handoffs"]=chain

    def verify(job):
        record=inspect_copy(index,job)
        report=deepcopy(inspect(deepcopy(job)))
        report.setdefault("patch",record["patch"])
        if record!=inspect_copy(index,job) or report["patch"]!=record["patch"]:
            raise ValueError("Changed during inspection")
        handoff(chain,"verification",dict(record,observations=fingerprint({k:report[k] for k in FIELDS})))
        return report

    cycle.run(index,view,proposal,verify,journal=result)
    result["status"]="unverified"
    verdict=review(view,result,policy,expected)
    handoff(chain,"review",verdict)
    result["status"]=verdict["status"]
    audit(view,result,policy,expected)
    return result
