"""Separate consent-gated public retrieval experiment, reproducible from saved score packets."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch
from atlas import deep,knowledge
from atlas.index import Index
from . import hybrid_run as old,plot_run
from .replay_run import PROJECTS,stage
from .run import git,save,utc
from .verify import ROOT,check_files,load,seal,sha

SPEC=["97525a9214b99031c9b20549360327599b1cdb6835bf30828ef3cb15161d5182",
      "ba09dd01b879e3951d3abb5bf109a7233ed7cfd62e999697dfd1cfa11300e477",
      "85f8e3c920f60af3ff47b9c5c8b60b6c781d1c788b22ca44654cd4dc95c06c09"]
MODES=("local","rewrite","without_vectors","fusion")
INITIAL="deep-20270102T012814Z"
SEAL="705bc526cd0167da8e8b0ac2e4f01027d01cdbe5418ef0a46eac46204e8864c7"


class Budget:
    """Single public cohort. An interrupted reservation is never refunded."""
    def __init__(self,project,recover=False):
        self.limit=3 if recover else 5
        self.db=ROOT/".local/deep-public.sqlite"
        self.project=project
        with closing(sqlite3.connect(self.db)) as db,db:
            db.execute("CREATE TABLE IF NOT EXISTS requests(project TEXT PRIMARY KEY,used INTEGER)")
            if recover:
                db.execute("CREATE TABLE IF NOT EXISTS resumed(project TEXT PRIMARY KEY)")
                db.execute("INSERT INTO resumed VALUES(?)",(project,))
                prior=load(ROOT/"benchmarks/runs"/INITIAL/"manifest.json")["requests"][project]
                if db.execute("SELECT used FROM requests WHERE project=?",(project,)).fetchone()!=(prior,):
                    raise ValueError("Unexpected initial reservations")
            else:
                db.execute("INSERT INTO requests VALUES(?,0)",(project,))
        self.used=0

    def reserve(self):
        if self.used>=self.limit:
            return False
        with closing(sqlite3.connect(self.db)) as db,db:
            if db.execute("""UPDATE requests SET used=used+1 WHERE project=? AND used<8
                            AND (SELECT sum(used) FROM requests)<32""",(self.project,)).rowcount:
                self.used+=1
                return True
        return False


def questions(project):
    if [sha(p) for p in (old.QUESTIONS,old.pd.SPEC,plot_run.SPEC)]!=SPEC:
        raise ValueError("Changed public questions")
    return load(plot_run.SPEC)["queries"] if project=="plot" else old.questions(project)


def evaluate(idx,packet):
    rows=[]
    reduced=dict(packet,questions=[dict(r,scores={}) for r in packet["questions"]])
    for query in packet["questions"]:
        q=query["query"]
        row={"query":q}
        def hits(text,selection,record=None):
            data=knowledge.search(idx,text,selection=selection,packet=record)
            return [h["match"] for h in data["hits"][:5]]
        row["local"]=hits(q,"hybrid")
        row["rewrite"]=hits(query["rewrite"],"summary")
        row["without_vectors"]=hits(q,"deep",reduced)
        row["fusion"]=hits(q,"deep",packet)
        rows.append(row)
    return rows


def assess(project,packet,rows):
    qs=questions(project)
    keys=packet["selected"]
    if (len(set(keys))!=len(keys) or len(keys)>10 or packet["snapshot"]!=PROJECTS[project]
            or [q for q,_ in qs]!=[r["query"] for r in rows]
            or [r["query"] for r in rows]!=[r["query"] for r in packet["questions"]]
            or not set(packet["summaries"]).issubset(keys)
            or any(r["scores"] and set(r["scores"])!=set(keys) for r in packet["questions"])):
        raise ValueError("Invalid coverage")
    metrics={m:old.pd.score([dict(expected=expected,hits=r[m]) for (_,expected),r in zip(qs,rows)]) for m in MODES}
    return dict(scores=metrics,candidates=len(keys),summarized=len(packet["summaries"]),
                similarities=sum(len(r["scores"]) for r in packet["questions"]),
                states=dict(Counter(r["state"] for r in packet["records"])),
                tokens=sum(r.get("tokens",{}).get("total_tokens",0) for r in packet["records"]))


def verify(folder):
    check_files(folder)
    meta=load(folder/"manifest.json")
    raw=load(folder/"raw.json")
    scores={p:assess(p,load(folder/(p+".json")),raw[p]) for p in PROJECTS}
    if (meta["dirty"] or meta["drift"] or sum(meta["requests"].values())>32
            or scores!=load(folder/"summary.json") or list(raw)!=list(PROJECTS)):
        raise ValueError("Invalid run")
    for p,n in meta["requests"].items():
        if n!=sum(value for k,value in scores[p]["states"].items() if k not in ("cache","budget","offline")):
            raise ValueError("Request count")
    print("Verified",folder.name)


def execute(online=False,replay=None,recover=False,rescore=False):
    if rescore and (not replay or recover or online):
        raise ValueError("Only saved evidence can be rescored")
    if recover:
        online=True
        first=ROOT/"benchmarks/runs"/INITIAL
        if sha(first/"SHA256SUMS")!=SEAL:
            raise ValueError("Unexpected starting packet")
        verify(first)
    if git("status","--porcelain"):
        raise ValueError("Clean checkout required")
    if replay:
        verify(replay)
    elif not online:
        raise ValueError("Pass --replay DIR to run locally")
    name=datetime.now(timezone.utc).strftime(("deep-" if online else "offline-")+"%Y%m%dT%H%M%SZ")
    folder=ROOT/"benchmarks/runs"/name
    folder.mkdir(parents=True)
    print(name,flush=True)
    meta=dict(start=utc(),revision=git("rev-parse","HEAD"),python=sys.version,inputs=old.base.inputs(),
              dirty=False,requests={},online=online,initial=INITIAL if recover else None,
              packets=sha(replay/"SHA256SUMS") if replay else None,rescore=rescore)
    raw,scores={},{}
    try:
        for project in PROJECTS:
            storage=ROOT/".local"/(INITIAL if recover else name)/project
            storage.mkdir(parents=True,exist_ok=recover)
            source=storage/"source"
            qs=questions(project)
            pinned=None
            if recover:
                packet=load(first/(project+".json"))
                pinned=packet["selected"]
                if old.inventory(source)!=PROJECTS[project] or not (storage/"cache").is_dir():
                    raise ValueError("Expected unchanged local copy and vector cache")
            else:
                stage(project,source)
            with closing(Index(source,storage/"cache")) as idx:
                if idx.refresh()["snapshot"]!=PROJECTS[project]:
                    raise ValueError("Unexpected source")
                if online:
                    quota=Budget(project,recover)
                    idx.online=True
                    try:
                        packet=deep.prepare(idx,[q for q,_ in qs],quota,pinned=pinned)
                    finally:
                        idx.online=False
                        meta["requests"][project]=quota.used
                else:
                    packet=load(replay/(project+".json"))
                save(folder/(project+".json"),packet)
                with patch("atlas.providers.post",side_effect=RuntimeError("Offline replay")):
                    raw[project]=evaluate(idx,packet)
                if replay and not rescore and raw[project]!=load(replay/"raw.json")[project]:
                    raise ValueError("Replay mismatch")
                if old.inventory(source)!=PROJECTS[project]:
                    raise ValueError("Source drift")
                scores[project]=assess(project,packet,raw[project])
                print(project,scores[project],flush=True)
    finally:
        meta.update(end=utc(),drift=meta["inputs"]!=old.base.inputs() or meta["revision"]!=git("rev-parse","HEAD"))
        for k,v in (("manifest",meta),("raw",raw),("summary",scores)):
            save(folder/(k+".json"),v)
        seal(folder)
    verify(folder)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--verify",type=Path)
    group.add_argument("--replay",type=Path)
    group.add_argument("--online-public",action="store_true")
    group.add_argument("--recover-public",action="store_true")
    group.add_argument("--rescore",type=Path)
    args=parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        execute(args.online_public,args.replay or args.rescore,args.recover_public,bool(args.rescore))
