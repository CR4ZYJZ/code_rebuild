"""Append-only local contract history. A declaration cannot overwrite code evidence."""
import hashlib
import json
import re

from .contracts import apply_profile, TICKETS
from . import units

TABLES = """
CREATE TABLE IF NOT EXISTS contracts(
    serial INTEGER PRIMARY KEY, node TEXT, rev INTEGER, base TEXT, data TEXT, source TEXT,
    utc TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(node,rev));
CREATE TABLE IF NOT EXISTS registered(node TEXT PRIMARY KEY, serial INTEGER);
CREATE TABLE IF NOT EXISTS field_adapters(
    snapshot TEXT, kind TEXT, field TEXT, output TEXT, utc TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(snapshot,kind,field));
CREATE TABLE IF NOT EXISTS draft_versions(
    id INTEGER PRIMARY KEY, parent INTEGER, title TEXT, snapshot TEXT, epoch INTEGER,
    digest TEXT, state TEXT, utc TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def record(db, key, base, contract, source):
    last = db.execute("SELECT MAX(rev) FROM contracts WHERE node=?", (key,)).fetchone()[0] or 0
    cur = db.execute("INSERT INTO contracts(node,rev,base,data,source) VALUES(?,?,?,?,?)",
                     (key, last+1, base, json.dumps(contract), source))
    db.execute("INSERT OR REPLACE INTO registered VALUES(?,?)", (key, cur.lastrowid))
    return cur.lastrowid


def sync(db, snapshot, changed, previous=None):
    marker = fingerprint([snapshot, TICKETS])
    prev = db.execute("SELECT value FROM metadata WHERE key='registration'").fetchone()
    if changed or not prev or prev[0] != marker:
        db.execute("DELETE FROM registered WHERE node NOT IN (SELECT id FROM nodes)")
        if not prev or prev[0] != fingerprint([previous, TICKETS]):
            db.execute("INSERT OR IGNORE INTO touched SELECT id FROM nodes")
        rows = db.execute("""SELECT n.data,c.base FROM nodes n LEFT JOIN registered r ON n.id=r.node
                             LEFT JOIN contracts c ON c.serial=r.serial WHERE n.id IN touched ORDER BY n.id""")
        for raw, old in rows:
            n = apply_profile(json.loads(raw), snapshot)
            c = n["contract"]
            base = fingerprint([n["source"], c])
            if old != base:
                record(db, n["id"], base, c, c["profile"] or "python")
        db.execute("INSERT OR REPLACE INTO metadata VALUES('registration',?)", (marker,))
    return generation(db)


def generation(db):
    return db.execute("""SELECT (SELECT COALESCE(MAX(serial),0) FROM contracts)
                         + (SELECT count(*) FROM field_adapters)""").fetchone()[0]


def entries(index, query="", offset=0):
    if offset < 0:
        raise ValueError("Invalid offset")
    sql = """ FROM registered r JOIN contracts c ON r.serial=c.serial JOIN nodes n ON n.id=r.node
              WHERE instr(lower(r.node),lower(?)) OR instr(lower(json_extract(n.data,'$.doc')),lower(?))
              OR instr(lower(coalesce(json_extract(c.data,'$.meaning'),'')),lower(?))"""
    values = (query,query,query)
    total = index.db.execute("SELECT count(*)"+sql, values).fetchone()[0]
    rows = index.db.execute("SELECT r.node,c.rev,c.data,c.source"+sql+" ORDER BY r.node LIMIT 30 OFFSET ?",
                            (*values, offset))
    return dict(total=total, items=[dict(id=key, revision=rev, contract=json.loads(data), source=source)
                                   for key, rev, data, source in rows])


def revisions(index, key):
    rows = index.db.execute("SELECT rev,data,source,utc,base FROM contracts WHERE node=? ORDER BY rev DESC",
                            (key,))
    return [dict(revision=rev, contract=json.loads(data), source=source, utc=utc, base=base)
            for rev, data, source, utc, base in rows]


def declare(index, snapshot, key, revision, inputs, output="", meaning=""):
    from .snapshot import current
    with index.db:
        index.db.execute("BEGIN IMMEDIATE")
        current(index)
        return _declare(index,snapshot,key,revision,inputs,output,meaning)


def _declare(index, snapshot, key, revision, inputs, output, meaning):
    if (snapshot != index.stats["snapshot"] or not isinstance(inputs, dict)
            or len(meaning.strip()) > 240):
        raise ValueError("Invalid contract")
    row = index.db.execute("""SELECT c.base,c.rev,c.data FROM contracts c JOIN registered r
                              ON c.serial=r.serial WHERE r.node=?""", (key,)).fetchone()
    if not row or row[1] != revision:
        raise ValueError("Stale contract")
    c = json.loads(row[2])
    ports = {p["name"]: p for p in c["inputs"]}
    for name, kind in inputs.items():
        if name not in ports or ports[name]["type"] or not valid_type(kind):
            raise ValueError("Types may only fill missing declarations")
        ports[name]["type"] = kind
    if output:
        if c["output"] or not valid_type(output):
            raise ValueError("Invalid return type")
        c.update(output=output, output_basis="manual")
    if meaning.strip():
        c["meaning"] = meaning.strip()
    if c == json.loads(row[2]):
        raise ValueError("No new evidence")
    with index.db:
        record(index.db, key, row[0], c, "manual")
        units.upsert(index.db,index.node(key),c)
        serial = generation(index.db)
        from .exchange import invalidate
        invalidate(index,snapshot,serial)
    index.stats["epoch"] = serial
    index.catalog = None
    return dict(revision=revision+1, epoch=serial)


def valid_type(kind):
    return isinstance(kind, str) and bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,79}", kind))


def register_adapter(index, snapshot, epoch, kind, field, output):
    from .operations import templates
    if (epoch != index.stats["epoch"] or snapshot != index.stats["snapshot"]
            or not valid_type(kind) or not valid_type(output)
            or kind in {"int","bytes","float","str","bool","None","Any"}
            or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,63}",field)):
        raise ValueError("Expected a single field on a declared record type")
    found = index.db.execute("""SELECT 1 FROM registered r JOIN contracts c ON c.serial=r.serial,
                  json_each(c.data,'$.inputs') p WHERE json_extract(p.value,'$.type')=? LIMIT 1""",(kind,)).fetchone()
    key = kind+"."+field
    if not found or any(t["template"].casefold()==key.casefold() for t in templates(index)):
        raise ValueError("Unknown record type or duplicate field")
    with index.db:
        index.db.execute("INSERT INTO field_adapters(snapshot,kind,field,output) VALUES(?,?,?,?)",
                         (snapshot,kind,field,output))
        from .exchange import invalidate
        invalidate(index,snapshot,generation(index.db))
    index.stats["epoch"] = generation(index.db)
    return dict(template=key, epoch=index.stats["epoch"])
