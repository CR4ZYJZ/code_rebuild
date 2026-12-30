"""Persistent per-function sparse features and reverse lookup of unresolved references."""
import hashlib
import json
from pathlib import Path

from .search import GROUPS, tokens, concepts
from .snapshot import consistent


TABLES = """
CREATE TABLE IF NOT EXISTS units(
    id TEXT PRIMARY KEY, path TEXT, feature TEXT, title TEXT, line INTEGER, stamp TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS by_feature ON units(path,feature,id);
CREATE TABLE IF NOT EXISTS postings(term TEXT, node TEXT, PRIMARY KEY(term,node)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS postings_node ON postings(node);
CREATE TABLE IF NOT EXISTS refs(src TEXT, symbol TEXT, PRIMARY KEY(src,symbol)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_symbol ON refs(symbol);
CREATE INDEX IF NOT EXISTS defined ON nodes(symbol);
"""
VERSION = hashlib.sha256(Path(__file__).read_bytes()+Path(__file__).with_name("search.py").read_bytes()
                         +json.dumps(GROUPS).encode()).hexdigest()


def begin(db):
    db.execute("CREATE TEMP TABLE IF NOT EXISTS touched(id TEXT PRIMARY KEY)")
    db.execute("CREATE TEMP TABLE IF NOT EXISTS symbols(name TEXT PRIMARY KEY)")
    db.execute("DELETE FROM touched")
    db.execute("DELETE FROM symbols")
    prior = db.execute("SELECT value FROM metadata WHERE key='units'").fetchone()
    return not prior or prior[0]!=VERSION


def touch(db, path):
    for table,col in (("touched","id"),("symbols","symbol")):
        db.execute(f"INSERT OR IGNORE INTO {table} SELECT {col} FROM nodes WHERE path=?", (path,))


def relink(db, full):
    """Rebind modified callers and existing references to changed definitions."""
    if full:
        db.execute("DELETE FROM refs")
        db.execute("DELETE FROM edges")
        db.execute("INSERT OR IGNORE INTO touched SELECT id FROM nodes")
    db.execute("DELETE FROM refs WHERE src IN touched")
    pending = {r[0] for r in db.execute("SELECT id FROM touched")}
    if not full:
        pending.update(r[0] for r in db.execute("SELECT src FROM refs WHERE symbol IN symbols"))
        db.executemany("DELETE FROM edges WHERE src=?",((key,) for key in pending))
    resolved = {}
    for key in sorted(pending):
        row = db.execute("SELECT data FROM nodes WHERE id=?",(key,)).fetchone()
        if not row:
            continue
        for call in json.loads(row[0])["calls"]:
            symbol = call["symbol"]
            if not symbol:
                continue
            db.execute("INSERT OR IGNORE INTO refs VALUES(?,?)",(key,symbol))
            if symbol not in resolved:
                targets = db.execute("SELECT id FROM nodes WHERE symbol=? LIMIT 2",(symbol,)).fetchall()
                resolved[symbol] = targets[0][0] if len(targets)==1 else None
            if resolved[symbol]:
                db.execute("INSERT INTO edges VALUES(?,?,?)",(key,resolved[symbol],json.dumps(call)))
    return len(pending)


def feature(n, contract):
    if "." in n["qual"]:
        return n["qual"].rsplit(".",1)[0]
    writes = contract.get("writes") or []
    if len(writes)==1:
        return "写入 " + writes[0]
    name = n["name"].strip("_").split("_")
    if len(name)>1:
        return name[-1] if name[0] in ("get","set","read","write","save","load","check") else name[0]
    return "模块函数"


def upsert(db, node, contract, prior=None):
    key = node["id"]
    inputs = [node[k] for k in ("source","qual","doc","terms","line")]
    stamp = hashlib.sha256(json.dumps([inputs,contract],sort_keys=True).encode()).hexdigest()
    if stamp == prior:
        return False
    title = (contract.get("meaning") or node["doc"] or node["qual"]).split("\n")[0][:120]
    text = node["qual"]+" "+node["doc"]+" "+contract.get("meaning","")
    words = tokens(text)
    groups = concepts(text,words)
    codes, meanings = {}, {}
    for term,line in node["terms"].items():
        pieces = tokens(term)
        for word in pieces:
            codes.setdefault(word,line)
        for topic in concepts(term,pieces):
            meanings.setdefault(topic,line)
    data = [node["name"], node["qual"], sorted(tokens(node["name"])), sorted(words),
            sorted(groups), node["line"], codes, meanings]
    db.execute("INSERT OR REPLACE INTO units VALUES(?,?,?,?,?,?,?)",
               (key,node["path"],feature(node,contract),title,node["line"],stamp,json.dumps(data)))
    terms = {"w"+w for w in words|codes.keys()} | {"c"+str(i) for i in groups|meanings.keys()}
    terms.update("n"+node[k].lower() for k in ("name","qual"))
    db.execute("DELETE FROM postings WHERE node=?",(key,))
    db.executemany("INSERT INTO postings VALUES(?,?)",((term,key) for term in sorted(terms)))
    return True


def sync(db, full, linked):
    deleted = db.execute("DELETE FROM units WHERE id IN touched AND id NOT IN (SELECT id FROM nodes)").rowcount
    if deleted:
        db.execute("DELETE FROM postings WHERE node IN touched AND node NOT IN (SELECT id FROM units)")
    built = 0
    for raw,contract,old in db.execute("""
        SELECT n.data,c.data,u.stamp FROM touched t JOIN nodes n ON t.id=n.id
        JOIN registered r ON r.node=n.id JOIN contracts c ON r.serial=c.serial
        LEFT JOIN units u ON u.id=n.id ORDER BY n.id"""):
        built += upsert(db,json.loads(raw),json.loads(contract),None if full else old)
    if full:
        db.execute("INSERT OR REPLACE INTO metadata VALUES('units',?)",(VERSION,))
    total = db.execute("SELECT count(*) FROM units").fetchone()[0]
    return dict(built=built,reused=total-built,deleted=deleted,linked=linked)


@consistent
def browse(index, module="", feature="", offset=0, limit=40, query=""):
    if offset<0 or not 1<=limit<=100 or (feature and not module) or len(query)>120:
        raise ValueError
    filters = ["(instr(lower(id),lower(?)) OR instr(lower(title),lower(?)) OR instr(lower(feature),lower(?)))"]
    args = [query]*3
    if module:
        filters.append("path=?")
        args.append(module)
    if feature:
        filters.append("feature=?")
        args.append(feature)
    level = "function" if feature else "feature" if module else "module"
    where = " FROM units WHERE "+" AND ".join(filters)
    if feature:
        sql = "SELECT id,title,line"+where+" ORDER BY id"
    else:
        col = "feature" if module else "path"
        sql = f"SELECT {col} AS name,count(*) AS count"+where+f" GROUP BY {col} ORDER BY {col}"
    total = index.db.execute("SELECT count(*) FROM ("+sql+")",args).fetchone()[0]
    items = index.db.execute(sql+" LIMIT ? OFFSET ?",(*args,limit,offset))
    return dict(level=level, total=total, items=[dict(r) for r in items],snapshot=index.stats["snapshot"])
