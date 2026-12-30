"""Explicit local sharing of fixed rule identifiers. No source or user-authored text."""
import json

from . import learning
from .registry import fingerprint
from .snapshot import consistent,current

RULES={"ports":"核对实参绑定与缺失必填参数","branches":"对照判断成立与不成立路径",
       "trace":"比对调用次数、异常与副作用","rollback":"拔除后复核基线指纹"}
TABLES="""
CREATE TABLE IF NOT EXISTS exchange.library(id INTEGER PRIMARY KEY,identity TEXT);
INSERT OR IGNORE INTO exchange.library VALUES(1,hex(randomblob(16)));
CREATE TABLE IF NOT EXISTS exchange.releases(
    id INTEGER PRIMARY KEY,owner TEXT,recipe INTEGER,snapshot TEXT,epoch INTEGER,rules TEXT,
    active INTEGER DEFAULT 1,created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE UNIQUE INDEX IF NOT EXISTS exchange.one_active ON releases(owner,recipe) WHERE active=1;
CREATE TABLE IF NOT EXISTS exchange.events(
    id INTEGER PRIMARY KEY,release INTEGER,actor TEXT,action TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS engineering.rule_bindings(
    id INTEGER PRIMARY KEY,release INTEGER,identity TEXT,node TEXT,snapshot TEXT,epoch INTEGER,active INTEGER,
    created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS engineering.by_binding ON rule_bindings(node,release,id);
"""


def audit(index,number,action):
    index.db.execute("INSERT INTO exchange.events(release,actor,action) VALUES(?,?,?)",
                     (number,index.project_token,action))


def invalidate(index,snapshot,epoch,recipe=None):
    query="owner=? AND active=1 AND "
    args=[index.project_token]
    if recipe is None:
        query+="(snapshot<>? OR epoch<>?)"
        args.extend([snapshot,epoch])
    else:
        query+="recipe=?"
        args.append(recipe)
    for number, in index.db.execute("SELECT id FROM exchange.releases WHERE "+query,args).fetchall():
        index.db.execute("UPDATE exchange.releases SET active=0 WHERE id=?",(number,))
        audit(index,number,"invalidate")


def publish(index,version,stamp):
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        item=next((r for r in learning.history(index) if r["id"]==version),None)
        if (not item or item["state"]!="enabled" or item["stale"] or not item["tested"]
                or item["scope"]!="read-only" or item["stamp"]!=stamp or not index.matches_disk()):
            raise ValueError("Requires live approval")
        if index.db.execute("SELECT 1 FROM exchange.releases WHERE owner=? AND recipe=? AND active=1",
                            (index.project_token,version)).fetchone():
            raise ValueError("Already shared")
        rules=["ports","trace","rollback"]
        if any(c["guarded"] for c in item["checks"]):
            rules.append("branches")
        row=index.db.execute("""INSERT INTO exchange.releases(owner,recipe,snapshot,epoch,rules)
            VALUES(?,?,?,?,?)""",(index.project_token,version,index.stats["snapshot"],
                                  index.stats["epoch"],json.dumps(rules)))
        number=row.lastrowid
        audit(index,number,"publish")
        return dict(id=number,rules=rules)


def steps(data):
    return [RULES[r] for r in json.loads(data)]


@consistent
def catalog(index,key):
    index.node(key)
    snap,epoch=index.stats["snapshot"],index.stats["epoch"]
    library=index.db.execute("SELECT identity FROM exchange.library WHERE id=1").fetchone()[0]
    rows=index.db.execute("""SELECT r.*,a.id AS last,a.active AS chosen,a.snapshot AS target,a.epoch AS rev,
        a.identity AS binding
        FROM exchange.releases r LEFT JOIN engineering.rule_bindings a ON a.id=(
        SELECT max(id) FROM engineering.rule_bindings WHERE node=? AND release=r.id)
        WHERE r.active=1 ORDER BY r.id DESC""",(key,))
    entries=[]
    for r in rows:
        instructions=steps(r["rules"])
        identity=fingerprint([library,r["id"],r["owner"],r["recipe"],r["snapshot"],r["epoch"],
                              r["rules"],instructions,r["created"]])
        mine=r["owner"]==index.project_token
        entries.append(dict(id=r["id"],mine=mine,steps=instructions,identity=identity,
            local=r["recipe"] if mine else None,
            adopted=bool(r["chosen"] and r["binding"]==identity and r["target"]==snap and r["rev"]==epoch),
            stamp=fingerprint([identity,index.project_token,key,snap,epoch,list(r)])))
    return entries


def decide(index,key,version,stamp,action):
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        record=next((r for r in catalog(index,key) if r["id"]==version),None)
        if not record or record["stamp"]!=stamp:
            raise ValueError("Stale release")
        expected="revoke" if record["mine"] else "drop" if record["adopted"] else "adopt"
        if action!=expected or not index.matches_disk():
            raise ValueError("Invalid action")
        if action=="revoke":
            index.db.execute("UPDATE exchange.releases SET active=0 WHERE id=?",(version,))
        else:
            index.db.execute("""INSERT INTO engineering.rule_bindings(release,identity,node,snapshot,epoch,active)
                VALUES(?,?,?,?,?,?)""",(version,record["identity"],key,index.stats["snapshot"],
                                       index.stats["epoch"],action=="adopt"))
        audit(index,version,action)
        return dict(id=version,action=action)


def recalled(index,key):
    return [(r["id"],r["steps"]) for r in catalog(index,key) if r["adopted"] and not r["mine"]]
