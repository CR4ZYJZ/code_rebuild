"""Content-addressed parse cache and durable, local call graph."""
from contextlib import contextmanager
import hashlib
import io
import json
import os
import sqlite3
import stat
import sys
import tokenize
from collections import deque
from pathlib import Path

from .parser import extract
from . import registry, units, memory, learning, exchange, curation
from .contracts import TICKETS
from .snapshot import consistent


SKIP = {"venv", "__pycache__", "build", "dist", "node_modules", "site-packages",
        "vendor", "graphify-out", "__pypackages__"}
SCHEMA = "1"
PARSER_FINGERPRINT = hashlib.sha256(
    Path(__file__).with_name("parser.py").read_bytes() +
    Path(__file__).with_name("control.py").read_bytes() +
    Path(__file__).with_name("contracts.py").read_bytes() + sys.version.encode()
).hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def is_link(path):
    attrs = getattr(path.lstat(), "st_file_attributes", 0)
    return path.is_symlink() or bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def files(root, errors):
    def warn(exc):
        errors.append(dict(path=os.path.relpath(exc.filename, root), message=type(exc).__name__))

    for parent, folders, names in os.walk(root, onerror=warn):
        selected = []
        for name in sorted(folders):
            try:
                if name not in SKIP and not name.startswith(".") and not is_link(Path(parent, name)):
                    selected.append(name)
            except OSError as exc:
                warn(exc)
        folders[:] = selected
        for name in sorted(names):
            if name.startswith(".") or not name.endswith(".py"):
                continue
            path = Path(parent, name)
            try:
                if path.is_file() and not is_link(path) and path.resolve().is_relative_to(root):
                    yield path
            except OSError as exc:
                warn(exc)


class Index:
    def __init__(self, root, cache, memory_root=None, *, private=False):
        self.private = private
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("Expected a Python source directory")
        token = digest(str(self.root).encode())[:24]
        self.project_token = token
        if private:
            self.cache=None
            self.db=sqlite3.connect(":memory:")
            records=None
        else:
            cache = Path(cache).resolve()
            if cache.is_relative_to(self.root):
                raise ValueError("Cache must be outside the source directory")
            cache.mkdir(exist_ok=True, parents=True)
            self.cache = cache
            records = (Path(memory_root) if memory_root else cache/"engineering").resolve()
            if records.is_relative_to(self.root):
                raise ValueError("Memory must be outside the source directory")
            records.mkdir(exist_ok=True,parents=True)
            self.db = sqlite3.connect(cache / f"{token}-{SCHEMA}.sqlite")
        try:
            self._configure(records)
        except BaseException:
            # A damaged cache can fail during ATTACH. Release all file handles
            # before a different workspace is opened, even on Windows.
            self.db.close()
            raise

    def _configure(self, records):
        if self.private:
            self.db.execute("PRAGMA temp_store=MEMORY")
            self.db.execute("ATTACH DATABASE ':memory:' AS engineering")
            self.db.execute("ATTACH DATABASE ':memory:' AS exchange")
        else:
            self.db.execute("ATTACH DATABASE ? AS engineering",(str(records/f"{self.project_token}.sqlite"),))
            self.db.execute("ATTACH DATABASE ? AS exchange",(str(records/"exchange.sqlite"),))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(exchange.TABLES)
        self.db.executescript(memory.TABLES)
        self.db.executescript(curation.TABLES)
        self.db.executescript(learning.TABLES)
        self.db.executescript(registry.TABLES)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS checkpoints(
                id INTEGER PRIMARY KEY, root TEXT, pin TEXT, budget INTEGER, title TEXT, note TEXT,
                stamp TEXT, snapshot TEXT, epoch INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, hash TEXT, error TEXT);
            CREATE TABLE IF NOT EXISTS module_values(path TEXT, symbol TEXT, stamp TEXT, PRIMARY KEY(path,symbol));
            CREATE TABLE IF NOT EXISTS sandbox_graphs(
                job TEXT, revision INTEGER, record TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(job,revision));
            CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY, path TEXT, symbol TEXT, data TEXT);
            CREATE INDEX IF NOT EXISTS file_nodes ON nodes(path);
            CREATE TABLE IF NOT EXISTS edges(src TEXT,dst TEXT,site TEXT);
            CREATE INDEX IF NOT EXISTS forward ON edges(src);
            CREATE INDEX IF NOT EXISTS reverse ON edges(dst);
            CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY, stamp TEXT, state TEXT, note TEXT);
            CREATE TABLE IF NOT EXISTS history(id TEXT, stamp TEXT, state TEXT, note TEXT,
                                                snapshot TEXT, utc TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
        self.db.executescript(units.TABLES)
        from . import knowledge,panorama,branches,sheets,observations,strata
        from . import investigation, advice
        self.db.executescript(advice.TABLES)
        self.db.executescript(investigation.TABLES)
        self.db.executescript(strata.TABLES)
        self.db.executescript(observations.TABLES)
        self.db.executescript(sheets.TABLES)
        self.db.executescript(branches.TABLES)
        self.db.executescript(knowledge.TABLES)
        self.db.executescript(panorama.TABLES)
        self.stats = {}
        self.progress = lambda phase,count: None

    def close(self):
        self.db.close()

    def matches_disk(self):
        hashes, errors = {}, []
        try:
            for file in files(self.root,errors):
                hashes[file.relative_to(self.root).as_posix()] = digest(file.read_bytes())
        except OSError:
            return False
        return not errors and digest(json.dumps(hashes,sort_keys=True).encode())==self.stats["snapshot"]

    def refresh(self):
        with self.updating() as stats:
            return stats

    @contextmanager
    def updating(self):
        """Commit related projections together with the parse or roll them all back."""
        before=self.stats
        try:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                yield self._refresh()
        except BaseException:
            self.stats=before
            self._architecture=None
            self.catalog=None
            raise

    def _refresh(self):
        self.progress("scan",0)
        full = units.begin(self.db)
        prev = dict(self.db.execute("SELECT path,hash FROM files"))
        fingerprint = self.db.execute("SELECT value FROM metadata WHERE key='parser'").fetchone()
        reusable = fingerprint and fingerprint[0] == PARSER_FINGERPRINT
        hashes, warnings = {}, []
        parsed = 0
        for file in files(self.root, warnings):
            path = file.relative_to(self.root).as_posix()
            try:
                raw = file.read_bytes()
                hashes[path] = digest(raw)
            except OSError as exc:
                warnings.append(dict(path=path, message=type(exc).__name__))
                continue
            if len(hashes)==1 or len(hashes)%40==0:
                self.progress("parse",len(hashes))
            if reusable and hashes[path] == prev.get(path):
                continue
            parsed += 1
            error = ""
            try:
                encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
                definitions = {}
                nodes = extract(path, raw.decode(encoding), definitions)
            except (SyntaxError, ValueError, UnicodeError, LookupError, RecursionError) as exc:
                nodes = []
                error = f"{type(exc).__name__}, line {getattr(exc, 'lineno', '?')}"
            units.touch(self.db,path)
            self.db.execute("DELETE FROM nodes WHERE path=?", (path,))
            self.db.execute("DELETE FROM module_values WHERE path=?", (path,))
            if not error:
                self.db.executemany("INSERT INTO module_values VALUES(?,?,?)",
                    ((path, name, registry.fingerprint(values)) for name,values in definitions.items()))
            self.db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?)", (path, hashes[path], error))
            self.db.executemany("INSERT INTO nodes VALUES(?,?,?,?)",
                                [(n["id"], path, n["symbol"], json.dumps(n)) for n in nodes])
            units.touch(self.db,path)
        removed = prev.keys() - hashes.keys()
        for key in removed:
            units.touch(self.db,key)
            self.db.execute("DELETE FROM module_values WHERE path=?", (key,))
            self.db.execute("DELETE FROM files WHERE path=?", (key,))
            self.db.execute("DELETE FROM nodes WHERE path=?", (key,))
        self.progress("link",len(hashes))
        linked = 0
        if parsed or removed or full:
            linked = units.relink(self.db,full)
            self.db.execute("DELETE FROM reviews WHERE id NOT IN (SELECT id FROM nodes)")
        if not reusable:
            self.db.execute("INSERT OR REPLACE INTO metadata VALUES('parser',?)", (PARSER_FINGERPRINT,))
            self.catalog = None
        snapshot = digest(json.dumps(hashes, sort_keys=True).encode())
        previous = digest(json.dumps(prev, sort_keys=True).encode())
        if (previous == TICKETS["snapshot"]) != (snapshot == TICKETS["snapshot"]):
            self.db.execute("INSERT OR IGNORE INTO touched SELECT id FROM nodes")
        self.progress("contracts",len(hashes))
        epoch = registry.sync(self.db, snapshot, parsed or removed, previous)
        exchange.invalidate(self,snapshot,epoch)
        semantic = units.sync(self.db,full,linked)
        self.progress("units",semantic["built"])
        warnings.extend(dict(path=r[0], message=r[1]) for r in
                        self.db.execute("SELECT path,error FROM files WHERE error<>'' ORDER BY path"))
        self.stats = dict(project=self.root.name, files=len(hashes), parsed=parsed,
                          reused=len(hashes) - parsed, removed=len(removed), warnings=warnings,
                          nodes=self.db.execute("SELECT count(*) FROM nodes").fetchone()[0],
                          edges=self.db.execute("SELECT count(*) FROM edges").fetchone()[0],
                          snapshot=snapshot, epoch=epoch, semantic=semantic)
        return self.stats



    def node(self, key):
        row = self.db.execute("""SELECT n.data,c.data,c.rev FROM nodes n JOIN registered r ON n.id=r.node
                                 JOIN contracts c ON c.serial=r.serial WHERE n.id=?""", (key,)).fetchone()
        if not row:
            raise KeyError(key)
        return dict(json.loads(row[0]), contract=json.loads(row[1]), revision=row[2])

    @consistent
    def graph(self, key, direction="out", depth=2, limit=45):
        if direction not in ("out", "in", "both") or not 0 <= depth <= 8 or not 1 <= limit <= 100:
            raise ValueError("Invalid graph bounds")
        queue = deque([key])
        levels, edges = {key: 0}, {}
        limits = set()
        while queue:
            current = queue.popleft()
            if levels[current] >= depth:
                continue
            for column in {"out": ("src",), "in": ("dst",), "both": ("src", "dst")}[direction]:
                # Limit the fan-out of individual adjacency lists as well as the returned graph.
                rows = self.db.execute(f"""SELECT rowid,* FROM edges WHERE {column}=?
                                        ORDER BY src,json_extract(site,'$.order'),dst LIMIT 301""",
                                       (current,))
                for i, (rowid, src, dst, site) in enumerate(rows):
                    if i >= 300 or len(edges) >= 300:
                        limits.add("edges")
                        break
                    other = dst if column == "src" else src
                    if other not in levels:
                        if len(levels) >= limit:
                            limits.add("nodes")
                            continue
                        levels[other] = levels[current] + 1
                        queue.append(other)
                    edges[rowid] = dict(source=src, target=dst, **json.loads(site))
        nodes = []
        for item, level in levels.items():
            n = self.node(item)
            nodes.append(dict(id=item, level=level, **{k: n[k] for k in ("qual", "path", "line", "doc")}))
        return dict(nodes=nodes, edges=list(edges.values()), truncated=bool(limits), limits=sorted(limits),
                    snapshot=self.stats["snapshot"])

    def unresolved(self, n):
        sites = self.db.execute("SELECT site FROM edges WHERE src=?", (n["id"],))
        linked = {json.loads(r[0])["order"] for r in sites}
        return [c for c in n["calls"] if c["order"] not in linked]

    def detail(self, key):
        n = self.node(key)
        n["unresolved"] = self.unresolved(n)
        related = [tuple(row) for row in self.db.execute("""
            SELECT src,dst,site,n.data,r.serial FROM edges e JOIN nodes n
            ON n.id=CASE WHEN e.src=? THEN e.dst ELSE e.src END
            JOIN registered r ON n.id=r.node
            WHERE src=? OR dst=? ORDER BY src,dst,site""", (key, key, key))]
        n["stamp"] = digest(json.dumps([n, related], sort_keys=True).encode())
        prev = self.db.execute("SELECT * FROM reviews WHERE id=?", (key,)).fetchone()
        n["review"] = {"state": "pending", "note": ""}
        if prev:
            state = prev["state"] if prev["stamp"] == n["stamp"] else "stale"
            n["review"] = {"state": state, "note": prev["note"]}
        return n

    def review(self, key, state, note, stamp):
        if stamp != self.detail(key)["stamp"]:
            raise ValueError("源码证据已变化，请刷新后重新核验")
        if state not in ("verified", "question", "pending") or len(note) > 2000:
            raise ValueError("核验状态或备注长度不正确")
        with self.db:
            self.db.execute("INSERT INTO history(id,stamp,state,note,snapshot) VALUES(?,?,?,?,?)",
                            (key, stamp, state, note, self.stats["snapshot"]))
            self.db.execute("INSERT OR REPLACE INTO reviews VALUES(?,?,?,?)", (key, stamp, state, note))
            if note.strip() and state in ("verified","question"):
                memory._write(self,key,"lesson" if state=="verified" else "risk",note.strip(),
                              "pending",stamp,"review")
        return self.detail(key)["review"]

    def history(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM history ORDER BY rowid DESC LIMIT 100")]
