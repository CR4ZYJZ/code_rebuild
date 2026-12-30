"""Ticket development set. Network is opt-in. Verification only reads saved results."""
import argparse
import os
import platform
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from atlas.contracts import TICKETS
from atlas.index import Index
from atlas.providers import DIM
from atlas.semantic import ask
from .run import git, save, timed, utc
from .verify import ROOT, check_files, load, seal, sha

CASES = ROOT / "benchmarks/flow_cases.json"
SAMPLE = ROOT / "examples/tickets"


def paths(steps):
    """Enumerate terminal paths only for the tiny acyclic ticket entry."""
    found = []

    def walk(i, prefix):
        if len(found) >= 100 or len(prefix) > 80:
            raise ValueError("Unexpected fixture size")
        row = steps[i]
        current = prefix + [row["line"]]
        if not row["next"]:
            found.append(current)
        for dest in row["next"]:
            if dest is None:
                found.append(current)
            elif not i < dest < len(steps):
                raise ValueError("Invalid successor")
            else:
                walk(dest, current)
    walk(0, [])
    return found


def report(spec, raw, online):
    phases = ["offline","assisted","replay"] if online else ["offline"]
    if list(raw) != phases:
        raise ValueError("Unexpected phases")
    result = {}
    for phase in phases:
        rows = raw[phase]
        if [r["query"] for r in rows] != [q[0] for q in spec["questions"]]:
            raise ValueError("Question mismatch")
        states = Counter()
        tokens = Counter()
        matched, cited, model_answers = 0, 0, 0
        same = []
        for i, row in enumerate(rows):
            data = row["result"]
            flow, answer = data["flow"], data["answer"]
            entry = data["hits"][0]["id"] if data["hits"] else None
            if entry != (flow["root"] if flow else None):
                raise ValueError("Inconsistent entry")
            matched += entry == spec["questions"][i][1]
            if answer and answer["source"] == "DeepSeek":
                model_answers += 1
                cited += len(answer["citations"])
            for m in data["models"]:
                states[m["stage"]+"/"+m["state"]] += 1
                if "total_tokens" in m.get("tokens",{}):
                    tokens[m["model"]] += m["tokens"]["total_tokens"]
                if phase != "assisted" and m["state"] == "live":
                    raise ValueError("Unexpected live use")
            if phase == "replay":
                live = raw["assisted"][i]["result"]
                same.append(all(data[k] == live[k] for k in ("answer","flow","hits")))
        flow = rows[0]["result"]["flow"]
        functions = flow["functions"] if flow else {}
        steps = functions.get(spec["entry"],{}).get("steps",[])
        guards = {str(s["line"]):s["text"] for s in steps if s["kind"]=="branch"}
        sites = {str(c["line"]):c["target"] for s in steps for c in s["calls"] if c["target"]}
        actual = paths(steps) if steps else []
        result[phase] = dict(questions=len(rows), top1=matched, model_answers=model_answers,
                             model_citations=cited, states=dict(states), total_tokens=dict(tokens),
                             elapsed_ns=[r["ns"] for r in rows], replay_equal=same,
                             primary=dict(paths=actual, paths_match=actual==spec["paths"],
                                          guards_match=guards==spec["guards"], calls_match=sites==spec["calls"],
                                          functions=len(functions), groups=len(flow["groups"]) if flow else 0,
                                          entities=len(flow["entities"]) if flow else 0))
    return result


def verify(path):
    check_files(path)
    meta = load(path/"manifest.json")
    if (meta["format"]!="flow/1" or meta["dirty"] or any(meta["exits"].values())
            or meta["inputs"]["benchmarks/flow_cases.json"]!=sha(CASES)
            or meta["snapshot"]!=TICKETS["snapshot"]):
        raise ValueError("Unexpected run")
    summary = report(load(CASES), load(path/"raw.json"), meta["online"])
    if summary != load(path/"summary.json"):
        raise ValueError("Summary mismatch")
    print("Verified",meta["revision"], {k:v["top1"] for k,v in summary.items()})


def run(path, online, browser):
    if git("status","--porcelain"):
        raise ValueError("Run from a clean checkout")
    path.mkdir(parents=True, exist_ok=False)
    spec = load(CASES)
    meta = dict(format="flow/1", revision=git("rev-parse","HEAD"), start=utc(), online=online,
                dimension=DIM, python=sys.version, os=platform.system(), sqlite=sqlite3.sqlite_version,
                clock="perf_counter_ns", exits={},
                inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","tests","examples","benchmarks").splitlines()})
    save(path/"manifest.json",meta)
    commands = {"tests":[sys.executable,"-m","unittest","discover","-v"]}
    if browser:
        commands["browser"]=["node","tests/browser.cjs"]
    env = dict(os.environ, PYTHONUTF8="1", PYTHON=sys.executable)
    for name in ("DASHSCOPE_API_KEY","DEEPSEEK_API_KEY"):
        env.pop(name,None)
    for name,cmd in commands.items():
        proc = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        (path/(name+".txt")).write_bytes(proc.stdout.replace(b"\r\n",b"\n"))
        meta["exits"][name] = proc.returncode
        save(path/"manifest.json",meta)
        proc.check_returncode()
    raw = {}
    with tempfile.TemporaryDirectory() as cache:
        for phase in (["offline","assisted","replay"] if online else ["offline"]):
            raw[phase] = []
            with closing(Index(SAMPLE,cache)) as index:
                meta["snapshot"] = index.refresh()["snapshot"]
                if meta["snapshot"] != TICKETS["snapshot"]:
                    raise ValueError("Unexpected ticket fixture")
                index.online = phase == "assisted"
                for query,_ in spec["questions"]:
                    data,ns = timed(ask,index,query)
                    raw[phase].append(dict(query=query,result=data,ns=ns))
                    save(path/"raw.json",raw)
    save(path/"summary.json",report(spec,raw,online))
    meta["end"] = utc()
    meta["dirty"] = bool(git("status","--porcelain","--untracked-files=no") or
                         meta["revision"]!=git("rev-parse","HEAD"))
    save(path/"manifest.json",meta)
    seal(path)
    verify(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    parser.add_argument("--online-tickets",action="store_true")
    parser.add_argument("--browser",action="store_true")
    args = parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        out = ROOT/"benchmarks/runs"/datetime.now(timezone.utc).strftime("flow-%Y%m%dT%H%M%SZ")
        print(out.name,flush=True)
        run(out,args.online_tickets,args.browser)
