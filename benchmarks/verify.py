"""Recompute pilot summaries without loading the indexed projects or the application."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
from math import ceil

from .measure import score

ROOT = Path(__file__).resolve().parents[1]
MODES = ("keyword", "hybrid", "graph")
REPEATS = 5
K = 5


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def listing(path):
    return "".join(f"{sha(file)}  {file.name}\n" for file in sorted(path.iterdir())
                   if file.name != "SHA256SUMS" and file.is_file())


def seal(path):
    (path / "SHA256SUMS").write_bytes(listing(path).encode())


def check_files(path):
    if not listing(path) or (path / "SHA256SUMS").read_bytes() != listing(path).encode():
        raise ValueError("File list or SHA-256 mismatch")


def summarize(rows, sites, cases):
    expected = {(project, query, mode, r): (target, more)
                for project, labels in cases.items() for query, target, more in labels
                for mode in MODES for r in range(REPEATS)}
    for row in rows:
        key = tuple(row[k] for k in ("project", "query", "mode", "repeat"))
        if expected.pop(key, None) != (row["expected"], row["related"]):
            raise ValueError("Unexpected query, duplicate or label mismatch")
        if len(row["ids"]) > K or [hit["id"] for hit in row["candidates"]] != row["ids"]:
            raise ValueError("Candidate mismatch")
    if expected:
        raise ValueError("Incomplete measurements")
    result = {}
    for scope in [*cases, "stdlib", "all"]:
        def include(project):
            return (scope == "all" or scope == project or
                    scope == "stdlib" and project != "tickets")
        report = {}
        for mode in MODES:
            subset = [row for row in rows if include(row["project"]) and row["mode"] == mode]
            times = sorted(r["ns"] for r in subset)
            first = [r for r in subset if r["repeat"] == 0]
            ranks = {(r["project"], r["query"]): r["ids"] for r in first}
            report[mode] = dict(**score(first), median_ns=median(times),
                                p95_ns=times[ceil(.95 * len(times))-1],
                                rank_changes=sum(r["ids"] != ranks[r["project"], r["query"]] for r in subset))
        subset = [s for s in sites if include(s["project"])]
        report["sites"] = dict(checked=len(subset), matched=sum(s["expected"] in s["found"] for s in subset),
                               extra_targets=sum(len(set(s["found"]) - {s["expected"]}) for s in subset))
        result[scope] = report
    return result


def verify(path):
    check_files(path)
    manifest = load(path / "manifest.json")
    if manifest["schema"] != 1 or manifest["k"] != K or manifest["repeats"] != REPEATS:
        raise ValueError("Unsupported benchmark schema or settings")
    for name in ("cases.json", "sites.json"):
        if sha(ROOT / "benchmarks" / name) != manifest["inputs"]["benchmarks/"+name]:
            raise ValueError("Check out the recorded benchmark revision before rescoring")
    if manifest["test_exit"] or manifest["dirty"]:
        raise ValueError("Failed tests or dirty checkout")
    expected = load(ROOT / "benchmarks/sites.json")
    sites = load(path / "sites.json")
    labels = [(project, *row) for project, group in expected.items() for row in group]
    if labels != [(s["project"], s["source"], s["line"], s["expected"]) for s in sites]:
        raise ValueError("Site labels differ")
    rows = [json.loads(line) for line in (path / "queries.jsonl").read_text(encoding="utf8").splitlines()]
    summary = summarize(rows, sites, load(ROOT / "benchmarks/cases.json"))
    if summary != load(path / "summary.json"):
        raise ValueError("Summary mismatch")
    projects = load(path / "index.json")
    for name in expected:
        info = projects[name]
        snapshot = hashlib.sha256(json.dumps(info["hashes"], sort_keys=True).encode()).hexdigest()
        if not snapshot == info["cold"]["snapshot"] == info["warm"]["snapshot"]:
            raise ValueError("Invalid source manifest")
    print(f"Verified {len(rows)} searches and {len(sites)} site checks for {manifest['revision']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    verify(parser.parse_args().run)
