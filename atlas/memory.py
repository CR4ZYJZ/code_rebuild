"""Project-owned engineering records. Only confirmed live entries enter local context."""
from .snapshot import current, consistent

KINDS = ("decision","constraint","lesson","risk","freeze")
TABLES = """
CREATE TABLE IF NOT EXISTS engineering.entries(
    id INTEGER PRIMARY KEY, parent INTEGER, replaces INTEGER, node TEXT, kind TEXT, body TEXT,
    state TEXT, source TEXT, stamp TEXT, snapshot TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS engineering.memory_by_node ON entries(node,state);
CREATE INDEX IF NOT EXISTS engineering.memory_parent ON entries(parent);
CREATE INDEX IF NOT EXISTS engineering.memory_replaced ON entries(replaces);
"""
ACTIVE = """NOT EXISTS (SELECT 1 FROM engineering.entries e
    WHERE e.parent=m.id OR (e.replaces=m.id AND e.state='confirmed'))"""


def _write(index,key,kind,text,state,stamp,source,parent=None,replaces=None):
    row = index.db.execute("""INSERT INTO engineering.entries
        (node,kind,body,state,stamp,source,snapshot,parent,replaces) VALUES(?,?,?,?,?,?,?,?,?)""",
        (key,kind,text,state,stamp,source,index.stats["snapshot"],parent,replaces))
    return dict(index.db.execute("SELECT * FROM engineering.entries WHERE id=?",(row.lastrowid,)).fetchone())


def _head(index,version):
    row = index.db.execute(f"SELECT * FROM engineering.entries m WHERE id=? AND {ACTIVE}",(version,)).fetchone()
    if not row or row["state"]=="archived":
        raise ValueError("Record changed")
    return row


def propose(index,key,text,kind="decision",parent=0):
    if kind not in KINDS or not 1<=len(text.strip())<=1200:
        raise ValueError("Invalid memory")
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        if parent:
            prev = _head(index,parent)
            if prev["node"]!=key or prev["state"]!="confirmed":
                raise ValueError
        return _write(index,key,kind,text.strip(),"pending",index.detail(key)["stamp"],"manual",
                      replaces=parent or None)


def decide(index,version,action):
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        item = _head(index,version)
        if action=="confirm":
            if item["state"]!="pending" or not index.matches_disk() or stale(index,item):
                raise ValueError("Review current evidence")
            if item["replaces"]:
                _head(index,item["replaces"])
            state = "confirmed"
        elif action=="archive":
            state = "archived"
        else:
            raise ValueError
        return _write(index,item["node"],item["kind"],item["body"],state,item["stamp"],item["source"],
                      version,item["replaces"])


def stale(index,item):
    if item["snapshot"]!=index.stats["snapshot"]:
        return True
    try:
        return index.detail(item["node"])["stamp"]!=item["stamp"]
    except KeyError:
        return True


@consistent
def find(index,key="",query="",offset=0):
    if len(query)>120 or offset<0:
        raise ValueError
    rows = index.db.execute(f"""SELECT * FROM engineering.entries m WHERE {ACTIVE}
         AND (?='' OR node=?) AND (instr(lower(body),lower(?)) OR instr(lower(node),lower(?)))
         ORDER BY id DESC LIMIT 50 OFFSET ?""",(key,key,query,query,offset))
    return [dict(row,stale=stale(index,row)) for row in rows]


@consistent
def timeline(index,version):
    row = index.db.execute("SELECT node FROM engineering.entries WHERE id=?",(version,)).fetchone()
    if not row:
        raise KeyError(version)
    return [dict(v) for v in index.db.execute(
        "SELECT * FROM engineering.entries WHERE node=? ORDER BY id DESC LIMIT 100",(row[0],))]


def relevant(index,keys,protect=False):
    import json
    rows = index.db.execute(f"""SELECT * FROM engineering.entries m WHERE state='confirmed' AND {ACTIVE}
        AND node IN (SELECT value FROM json_each(?))
        ORDER BY CASE kind WHEN 'freeze' THEN 0 WHEN 'constraint' THEN 1 ELSE 2 END,id DESC""",
        (json.dumps(list(keys)),))
    if protect:
        return [r["node"] for r in rows if r["kind"]=="freeze"]
    return [r for r in rows if not stale(index,r)]


def frozen(index,keys):
    return set(relevant(index,keys,True))
