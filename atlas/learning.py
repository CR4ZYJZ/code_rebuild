"""Project-local read-only playbooks derived from recorded graph operations."""
import json

from .compatibility import check_arguments
from .registry import fingerprint
from .snapshot import consistent, current

TABLES = """
CREATE TABLE IF NOT EXISTS engineering.recipes(
    id INTEGER PRIMARY KEY, node TEXT, revision INTEGER, snapshot TEXT, epoch INTEGER,
    body TEXT, status TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(node,revision));
CREATE TABLE IF NOT EXISTS engineering.recipe_history(
    id INTEGER PRIMARY KEY, recipe INTEGER, action TEXT, actor TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS engineering.by_recipe_state ON recipes(status,node);
"""


def check(index,edge):
    args=(index,index.stats["snapshot"],edge["source"],edge["target"],edge["order"],"",None)
    site=dict(edge,line=None)
    valid=check_arguments(*args,site)
    invalid=check_arguments(*args,dict(site,arguments=[]))
    return dict(accepted=valid["status"]!="blocked",missing="missing" in invalid["codes"],
                ports=[r["port"] for r in valid["bindings"] if r["selected"]])


def capture(index,job,edge):
    key=edge["source"]
    snap,epoch=index.stats["snapshot"],index.stats["epoch"]
    revision=index.db.execute("SELECT coalesce(max(revision),0)+1 FROM engineering.recipes WHERE node=?",
                              (key,)).fetchone()[0]
    prev=index.db.execute("""SELECT body FROM engineering.recipes
        WHERE node=? AND snapshot=? AND epoch=? AND status='enabled'""",(key,snap,epoch)).fetchone()
    checks=json.loads(prev[0])["checks"] if prev else []
    checks=[c for c in checks if c["order"]!=edge["order"]][-7:]
    checks.append(dict(order=edge["order"],job=job,target=edge["target"],guarded=bool(edge["condition"]),
                       **check(index,edge)))
    steps=["核对调用点及前后依赖"]
    if any(c["guarded"] for c in checks):
        steps.append("保留判断位置，分别验证成立与不成立路径")
    ports=sorted({port for c in checks for port in c["ports"]})
    if ports:
        steps.append("逐项核对绑定 "+", ".join(ports)[:180]+"，测试必填参数缺失")
    steps.append("比较原入口调用次数、异常与副作用，拔除后核对指纹")
    body=dict(format="playbook/1",checks=checks,steps=steps,scope="read-only",
              tested=all(c["accepted"] and c["missing"] for c in checks))
    row=index.db.execute("""INSERT INTO engineering.recipes(node,revision,snapshot,epoch,body,status)
        VALUES(?,?,?,?,?,'pending')""",(key,revision,snap,epoch,json.dumps(body)))
    _audit(index,row.lastrowid,"proposed","platform")


def _audit(index,version,action,actor="local-reviewer"):
    if action in ("superseded","withdraw"):
        from .exchange import invalidate
        invalidate(index,None,None,version)
    index.db.execute("INSERT INTO engineering.recipe_history(recipe,action,actor) VALUES(?,?,?)",
                     (version,action,actor))


def _view(index,row):
    stale=row["snapshot"]!=index.stats["snapshot"] or row["epoch"]!=index.stats["epoch"]
    seq=index.db.execute("""SELECT max(h.id) FROM engineering.recipe_history h
        JOIN engineering.recipes r ON r.id=h.recipe WHERE r.node=?""",(row["node"],)).fetchone()[0]
    publication=index.db.execute("""SELECT identity,
        (SELECT max(id) FROM exchange.releases WHERE owner=? AND recipe=?)
        FROM exchange.library WHERE id=1""",(index.project_token,row["id"])).fetchone()
    return dict(json.loads(row["body"]),id=row["id"],node=row["node"],revision=row["revision"],
                state=row["status"],stale=stale,stamp=fingerprint([list(row),seq,list(publication)]))


@consistent
def history(index):
    return [_view(index,r) for r in index.db.execute(
        """SELECT * FROM engineering.recipes WHERE status='enabled' OR
           id IN (SELECT id FROM engineering.recipes ORDER BY id DESC LIMIT 100) ORDER BY id DESC""")]


def decide(index,version,stamp,action):
    from .sync import scan
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        row=index.db.execute("SELECT * FROM engineering.recipes WHERE id=?",(version,)).fetchone()
        if not row:
            raise KeyError(version)
        item=_view(index,row)
        transitions={"enable":"pending","restore":"retired","withdraw":"enabled","reject":"pending"}
        if item["stamp"]!=stamp or transitions.get(action)!=item["state"]:
            raise ValueError("Stale action")
        if action in ("enable","restore"):
            if item["stale"] or not item["tested"] or item["scope"]!="read-only":
                raise ValueError("Review required")
            for sample in item["checks"]:
                graph=scan(index,sample["job"])
                edges=[e for e in graph["links"] if (e["source"],e["target"],e["order"])==
                       (item["node"],sample["target"],sample["order"])]
                if graph["blocked"] or graph["dirty"] or len(edges)!=1:
                    raise ValueError("Missing evidence")
                if any(sample[k]!=v for k,v in check(index,edges[0]).items()):
                    raise ValueError("Check drift")
            for prior, in index.db.execute(
                    "SELECT id FROM engineering.recipes WHERE node=? AND status='enabled'",(item["node"],)).fetchall():
                index.db.execute("UPDATE engineering.recipes SET status='retired' WHERE id=?",(prior,))
                _audit(index,prior,"superseded")
            status="enabled"
        else:
            status="retired" if action=="withdraw" else "rejected"
        index.db.execute("UPDATE engineering.recipes SET status=? WHERE id=?",(status,version))
        _audit(index,version,action)
        return dict(id=version,state=status)


def active(index,keys):
    return [(i,key,json.loads(body)["steps"]) for i,key,body in index.db.execute(
        """SELECT id,node,body FROM engineering.recipes WHERE status='enabled'
           AND snapshot=? AND epoch=? AND node IN (SELECT value FROM json_each(?)) ORDER BY id DESC""",
        (index.stats["snapshot"],index.stats["epoch"],json.dumps(list(keys))))]
