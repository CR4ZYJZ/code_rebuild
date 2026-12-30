"""Bounded extraction controller. No executors or user-supplied commands in HTTP routes."""
from . import agent,boundary,sandbox,sync
from .contracts import TICKETS
from .equivalence import evaluate
from .providers import Session
from .registry import fingerprint


def prepare(index,query,stamp,provider="local",limit=12):
    view=boundary.discover(index,query,limit)
    if not view["key"] or stamp!=view["stamp"]:
        raise ValueError("Review the current boundary")
    if provider not in ("local","tickets"):
        raise ValueError
    if provider=="tickets" and (not getattr(index,"online",False) or index.stats["snapshot"]!=TICKETS["snapshot"]):
        raise ValueError("Only the public ticket sample is enabled")
    from . import team
    return team.propose(index,view,Session(index) if provider=="tickets" else None)


def propose(index,view,session=None):
    ids=[m["id"] for m in view["members"]]
    goal=view["query"]+"。请一起提取所列实现，保留所有原入口、接口、控制流和副作用。"
    proposal=agent.plan(index,view["key"],goal,session,ids)
    if session is None:
        proposal["reason"]="本地按业务问题发现边界，保留全部入口与外部依赖。"
    proposal["boundary"]=view["stamp"]
    return proposal


def compare(report,keys=()):
    result=evaluate(report["cases"],report["baseline"],report["candidate"])
    for side in ("baseline","candidate"):
        if not set(keys)<=set(report[side].get("api") or {}):
            result["status"]="unverified"
            result["issues"].append(side+":missing-api")
    first,second=(report["suites"][side] for side in ("baseline","candidate"))
    def healthy(suite):
        rows=suite["rows"]
        return (suite["ok"] is True and suite["unchanged"] is True and suite["exit"]==0
                and suite["ran"]==len(rows) and len(set(k for k,_ in rows))==len(rows)
                and any(v=="ok" for _,v in rows) and all(v in ("ok","skipped") for _,v in rows))
    if not healthy(first) or second["unchanged"] is not True:
        result["status"]="unverified"
        result["issues"].append("suite:baseline-or-drift")
    elif not healthy(second) or first["rows"]!=second["rows"]:
        result["issues"].append("suite:candidate")
        if result["status"]=="matched":
            result["status"]="different"
    return result


def connected(view,allowed):
    keep={view["key"]}&allowed
    while True:
        previous=len(keep)
        keep.update(e["target"] for e in view["edges"] if e["source"] in keep and e["target"] in allowed)
        if len(keep)==previous:
            return keep


def run(index,view,proposal,inspect,limit=3,*,journal=None):
    """inspect is a trusted host callback. This function is never routed through the workbench."""
    plan=proposal["plan"]
    if (not 1<=limit<=3 or not plan or view!=boundary.discover(index,view["query"],view["limit"])
            or proposal["boundary"]!=view["stamp"] or view["key"]!=plan["key"]):
        raise ValueError("Stale or missing proposal")
    key=view["key"]
    full={m["id"] for m in view["members"]}
    if key not in plan["keys"] or not set(plan["keys"])<=full:
        raise ValueError("Outside boundary")
    result={} if journal is None else journal
    result.update(status="blocked",attempts=[],requested=sorted(full))
    for n in range(1,limit+1):
        keys=set(plan["keys"])
        step=dict(number=n,keys=sorted(keys),module=plan["module"],stamp=plan["stamp"],
                  blocked=plan["blocked"],status="blocked")
        result["attempts"].append(step)
        if plan["blocked"]:
            bad={b["id"] for b in plan["blocked"]}
            step["reason"]="保留静态检查阻止迁移的函数"
        else:
            job=sandbox.create(index,key,plan["keys"],plan["module"],plan["stamp"])
            graph=sync.scan(index,job["job"])
            step.update(hashes=job["hashes"],mapping=job["mapping"],graph=fingerprint(graph["nodes"]))
            if graph["dirty"] or graph["blocked"]:
                step["reason"]="副本结构偏离，终止核验"
                break
            result["status"]=step["status"]="unverified"
            step["reason"]="未获得完整的核验结果"
            report=inspect(job)
            step["observations"]=report
            after=sync.scan(index,job["job"])
            if not index.matches_disk() or after["dirty"] or after["blocked"] or graph["stamp"]!=after["stamp"]:
                raise ValueError("Changed during verification")
            comparison=compare(report,keys)
            step.update(observations=report,comparison=comparison,status=comparison["status"])
            if step["status"]=="matched":
                result["status"]="matched" if keys==full and not view["truncated"] else "partial"
                step["reason"]="当前范围观测一致"
                break
            if step["status"]=="unverified":
                step["reason"]="证据不足，停止自动调整"
                result["status"]="unverified"
                break
            result["status"]="different"
            failures={d["case"] for d in comparison["differences"]}
            implicated={k for row in report["baseline"]["rows"] if row["case"] in failures for k in row["trace"]}
            candidates=(implicated & keys)-{key}
            if not candidates:
                candidates=keys-{key}
            distance={m["id"]:m["depth"] for m in view["members"]}
            bad={max(candidates,key=lambda k:(distance[k],k))} if candidates else set()
            step["reason"]="核对差异路径，尝试将最深层依赖留在原位"
        reduced=connected(view,keys-bad)
        if not reduced or reduced==keys or n>=limit:
            break
        step["retained"]=sorted(keys-reduced)
        plan=sandbox.preview(index,key,sorted(reduced),plan["module"])
    return result
