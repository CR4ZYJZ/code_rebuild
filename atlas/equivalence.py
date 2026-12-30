"""Compare JSON observations only. No target imports or execution."""
import json


def identity(value):
    return json.dumps(value,sort_keys=True,allow_nan=False,separators=(",",":"))


def evaluate(cases,baseline,candidate):
    total = len(cases)
    result = dict(status="unverified",matched=0,total=total,differences=[],api_changed=False,issues=[])
    if any(not isinstance(row,list) or len(row)<2 for row in cases):
        raise ValueError("Expected case ID and expected result")
    names = [row[0] for row in cases]
    if not names or len(names)!=len(set(names)) or not all(isinstance(key,str) and key for key in names):
        raise ValueError("Expected distinct named cases")
    for side,report in (("baseline",baseline),("candidate",candidate)):
        if (type(report.get("exit"))!=int or report["exit"] or report.get("unchanged") is not True
                or not isinstance(report.get("api"),dict) or not report["api"]
                or not all(isinstance(v,dict) and isinstance(v.get("signature"),str)
                           and v["signature"].strip() for v in report["api"].values())):
            result["issues"].append(side+":probe")
            continue
        rows = report.get("rows",[])
        if not isinstance(rows,list) or not all(isinstance(r,dict) for r in rows):
            raise ValueError("Expected observation rows")
        if [r.get("case") for r in rows]!=names:
            result["issues"].append(side+":cases")
        for row in rows:
            if (not {"result","state","exception","trace","branches"}<=row.keys() or
                    any(not isinstance(row[k],list) or not row[k] or
                        not all(isinstance(s,str) and s.strip() for s in row[k]) for k in ("trace","branches"))
                    or not set(row["trace"])<=report["api"].keys()):
                result["issues"].append(side+":observations")
                break
    if result["issues"]:
        return result
    result["api_changed"] = identity(baseline["api"])!=identity(candidate["api"])
    for case,a,b in zip(cases,baseline["rows"],candidate["rows"]):
        fields = [k for k in sorted(a.keys()|b.keys()) if k not in a or k not in b or identity(a[k])!=identity(b[k])]
        if identity(a["result"])!=identity(case[-1]):
            fields.append("expectation")
        if fields:
            result["differences"].append(dict(case=case[0],fields=fields))
        else:
            result["matched"]+=1
    result["status"] = "different" if result["api_changed"] or result["differences"] else "matched"
    return result
