"""Replay the ticket binding and impact pilot or verify an archived run."""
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

from atlas.compatibility import assess
from atlas.impact import analyze
from atlas.index import Index
from .run import ROOT, git, save, timed, utc
from .verify import check_files, load, seal, sha

CASES = ROOT / "benchmarks/contract-cases.json"
TICKETS = ROOT / "examples/tickets"


def matrix(spec):
    for i, (a, b, order, line) in enumerate(spec["calls"]):
        for via in spec["nodes"]:
            if via not in (a, b):
                yield [f"{a}:{order}:{via}", i, via, {}]


def evaluate(spec, rows, impacts):
    failures = []
    if [r["name"] for r in rows] != [case[0] for case in spec["cases"]]:
        raise ValueError("Missing or unexpected binding trial")
    if [r["name"] for r in impacts] != [case["name"] for case in spec["impacts"]]:
        raise ValueError("Missing or unexpected impact trial")
    for row, (name, _, _, _, status, required) in zip(rows, spec["cases"]):
        r = row["result"]
        if r["status"] != status or not set(required) <= set(r["codes"]):
            failures.append(name)
    for row, case in zip(impacts, spec["impacts"]):
        r = row["result"]
        passed = set(case["codes"]) <= set(r["codes"])
        for side in ("upstream", "downstream"):
            wanted = {spec["nodes"][name] for name in case.get(side, [])}
            passed &= wanted <= {item["id"] for item in r[side]}
        if not passed:
            failures.append(case["name"])
    return dict(labeled_cases=len(rows), impact_cases=len(impacts), failures=failures)


def summarize(spec, data):
    rows = data["matrix"]
    for trial in rows + data["bindings"] + data["impacts"]:
        if (type(trial.get("ns")) is not int or trial["ns"] < 0 or
                trial["result"].get("snapshot") != spec["snapshot"]):
            raise ValueError("Missing or incompatible measurement")
    for key, expected in [("matrix", list(matrix(spec))), ("bindings", spec["cases"])]:
        if len(data[key]) != len(expected):
            raise ValueError("Incomplete records")
        for row, case in zip(data[key], expected):
            name, i, via, overrides = case[:4]
            src, dst, order, line = spec["calls"][i]
            result = row["result"]
            if (row["name"] != name or row["bindings"] != overrides or
                    [result[k] for k in ("source", "target", "via")] !=
                    [spec["nodes"][k] for k in (src, dst, via)] or
                    (result["order"], result["line"]) != (order, line) or
                    result["snapshot"] != spec["snapshot"]):
                raise ValueError("Mismatched evidence or call site")
    return dict(**evaluate(spec, data["bindings"], data["impacts"]), combinations=len(rows),
                statuses=dict(Counter(row["result"]["status"] for row in rows)),
                codes=dict(Counter(c for row in rows for c in row["result"]["codes"])))


def verify(path):
    check_files(path)
    meta = load(path / "manifest.json")
    spec = load(CASES)
    if (meta["schema"] != "contract-pilot/1" or meta["inputs"]["benchmarks/contract-cases.json"] != sha(CASES)
            or meta["before"] != spec["snapshot"] or meta["before"] != meta["after"]
            or meta["dirty"] or any(meta["exits"].values())):
        raise ValueError("Invalid version, inputs, tree, test or snapshot")
    summary = summarize(spec, load(path / "raw.json"))
    if summary != load(path / "summary.json"):
        raise ValueError("Mismatch when recomputing results")
    print(meta["revision"], summary)
    if summary["failures"]:
        raise ValueError("Failed checks recorded. Retain the archive.")


def run(out, browser=False):
    if git("status", "--porcelain"):
        raise ValueError("Use a clean checkout")
    spec = load(CASES)
    out.mkdir(exist_ok=False, parents=True)
    meta = dict(schema="contract-pilot/1", revision=git("rev-parse", "HEAD"), start_utc=utc(),
                os=platform.system(), release=platform.release(), arch=platform.machine(),
                python=sys.version, sqlite=sqlite3.sqlite_version, logical_cpu_count=os.cpu_count(),
                clock="perf_counter_ns", models=None, seed=None, exits={},
                inputs={file:sha(ROOT / file) for file in git("ls-files", "atlas", "benchmarks",
                        "examples/tickets", "tests").splitlines()})
    save(out / "manifest.json", meta)
    checks = {"tests": [sys.executable, "-m", "unittest", "discover", "-v"]}
    if browser:
        checks["browser"] = ["node", "tests/browser.cjs"]
        meta["node"] = subprocess.check_output(["node", "--version"], encoding="utf8").strip()
    for name, cmd in checks.items():
        proc = subprocess.run(cmd, cwd=ROOT, env=dict(os.environ, PYTHONUTF8="1", PYTHON=sys.executable),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (out / (name+".txt")).write_bytes(proc.stdout.replace(b"\r\n", b"\n"))
        meta["exits"][name] = proc.returncode
        save(out / "manifest.json", meta)
        proc.check_returncode()
    with tempfile.TemporaryDirectory() as tmp, closing(Index(TICKETS, tmp)) as index:
        meta["before"] = index.refresh()["snapshot"]
        if meta["before"] != spec["snapshot"]:
            raise ValueError("The example changed. Version the corpus before measuring.")

        def trial(case):
            name, i, via, overrides = case[:4]
            src, dst, order, _ = spec["calls"][i]
            source, target, middle = (spec["nodes"][k] for k in (src, dst, via))
            result, ns = timed(assess, index, spec["snapshot"], source, target, order, middle, overrides)
            return dict(name=name, bindings=overrides, result=result, ns=ns)

        data = dict(matrix=[trial(case) for case in matrix(spec)],
                    bindings=[trial(case) for case in spec["cases"]], impacts=[])
        save(out / "raw.json", data)
        for case in spec["impacts"]:
            result, ns = timed(analyze, index, spec["snapshot"], case.get("added", []),
                               case.get("removed", []), case.get("moves", {}))
            data["impacts"].append(dict(name=case["name"], ns=ns, result=result))
        meta["after"] = index.refresh()["snapshot"]
    save(out / "raw.json", data)
    save(out / "summary.json", summarize(spec, data))
    meta["dirty"] = bool(git("status", "--porcelain", "--untracked-files=no")
                         or git("rev-parse", "HEAD") != meta["revision"])
    meta["end_utc"] = utc()
    save(out / "manifest.json", meta)
    seal(out)
    verify(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--browser", action="store_true", help="include local Playwright smoke test")
    args = parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        folder = ROOT / "benchmarks/runs" / datetime.now(timezone.utc).strftime("contracts-%Y%m%dT%H%M%SZ")
        print(folder)
        run(folder, args.browser)
