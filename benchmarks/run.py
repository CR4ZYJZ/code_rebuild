"""Run from a clean checkout. Output is local and never overwritten or published here."""
import argparse
import json
import os
import platform
import sqlite3
import subprocess
import sys
import sysconfig
import tempfile
import tracemalloc
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter_ns

from atlas.index import Index
from atlas.search import Catalog, search
from .verify import K, MODES, REPEATS, ROOT, load, seal, sha, summarize, verify


def utc():
    return datetime.now(timezone.utc).isoformat()


def git(*args):
    return subprocess.check_output(["git", "-c", "safe.directory="+ROOT.as_posix(), *args],
                                   cwd=ROOT, encoding="utf8").strip()


def save(path, obj):
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2)+"\n").encode())


def timed(fn, *args):
    start = perf_counter_ns()
    value = fn(*args)
    return value, perf_counter_ns() - start


def refresh(index):
    stats, ns = timed(index.refresh)
    return dict(**stats, ns=ns)


def build(index):
    cold, warm = refresh(index), refresh(index)
    index.catalog, catalog_ns = timed(Catalog, index)
    return dict(cold=cold, warm=warm, catalog_ns=catalog_ns,
                hashes=dict(index.db.execute("SELECT path,hash FROM files ORDER BY path")))


def queries(index, project, labels):
    for repeat in range(REPEATS):
        for i, (query, target, others) in enumerate(labels):
            offset = (i + repeat) % len(MODES)
            for mode in MODES[offset:] + MODES[:offset]:
                hits, ns = timed(search, index, query, mode, K)
                ids = [h["id"] for h in hits]
                status = ("false_answer" if ids else "abstain") if target is None else (
                    "hit" if target in ids else "miss")
                yield dict(project=project, query=query, mode=mode, repeat=repeat, ns=ns,
                           expected=target, related=others, status=status, ids=ids, candidates=hits)


def comparable(project, hashes):
    expected = load(ROOT / "benchmarks/site-inputs.json")[project]
    return all(hashes.get(name) == value for name, value in expected.items())


def check_sites(index, project, sites, hashes):
    compatible = comparable(project, hashes)
    for key, line, target in sites:
        if not compatible:
            yield dict(project=project, source=key, line=line, expected=target, found=[], status="source_mismatch")
            continue
        try:
            graph = index.graph(key, "out", depth=1, limit=100)
            found = [e["target"] for e in graph["edges"] if e["line"] == line]
            status = "truncated" if graph["truncated"] else "matched" if target in found else "miss"
        except KeyError:
            found, status = [], "missing_symbol"
        yield dict(project=project, source=key, line=line, expected=target, found=found, status=status)


def synthetic(tmp):
    root = tmp / "synthetic"
    root.mkdir()
    for i in range(500):
        lines = [f"from part{(i+1)%500} import f0 as following"]
        lines.extend(f"def f{j}(): return f{j+1}()" for j in range(9))
        lines.append("def f9(): return following()")
        (root / f"part{i}.py").write_bytes(("\n".join(lines)+"\n").encode())
    with closing(Index(root, tmp / "cache")) as index:
        cold, warm = refresh(index), refresh(index)
        with (root / "part0.py").open("ab") as file:
            file.write(b"\ndef added(): pass\n")
        changed = refresh(index)
        graph, ns = timed(index.graph, "part0.py::f0", "both", 8, 12)
        return dict(cold=cold, warm=warm, changed=changed, bounded_ns=ns,
                    returned=len(graph["nodes"]), truncated=graph["truncated"],
                    limits=graph["limits"])


def run(out):
    revision = git("rev-parse", "HEAD")
    if git("status", "--porcelain"):
        raise ValueError("Commit changes before measuring. Use a clean checkout.")
    out.mkdir(parents=True, exist_ok=False)
    manifest = dict(schema=2, revision=revision, dirty=False, start_utc=utc(),
                    python=sys.version, sqlite=sqlite3.sqlite_version,
                    os=platform.system(), release=platform.release(), arch=platform.machine(),
                    logical_cpu_count=os.cpu_count(), clock="perf_counter_ns",
                    k=K, repeats=REPEATS, models=None, prompts=None, seed=None,
                    graph_budget=dict(seeds=3, depth=2, directions=["in","out"], nodes_per_direction=24),
                    inputs={name:sha(ROOT / name) for name in git("ls-files", "atlas", "benchmarks",
                            "examples", "tests").splitlines() if not name.startswith("benchmarks/runs/")})
    save(out / "manifest.json", manifest)
    test = subprocess.run([sys.executable, "-m", "unittest", "discover", "-v"], cwd=ROOT,
                          env=dict(os.environ, PYTHONUTF8="1"), stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT)
    (out / "tests.txt").write_bytes(test.stdout.replace(b"\r\n", b"\n"))
    manifest["test_exit"] = test.returncode
    save(out / "manifest.json", manifest)
    test.check_returncode()
    cases = load(ROOT / "benchmarks/cases.json")
    labels = load(ROOT / "benchmarks/sites.json")
    projects, sites, rows = {}, [], []
    with tempfile.TemporaryDirectory() as folder, (out / "queries.jsonl").open("xb") as raw:
        tmp = Path(folder)
        for name, group in cases.items():
            root = ROOT / "examples/tickets" if name == "tickets" else Path(sysconfig.get_path("stdlib")) / name
            with closing(Index(root, tmp / "cache")) as index:
                projects[name] = build(index)
                save(out / "index.json", projects)
                for row in queries(index, name, group):
                    raw.write((json.dumps(row, ensure_ascii=False)+"\n").encode())
                    rows.append(row)
                sites.extend(check_sites(index, name, labels[name], projects[name]["hashes"]))
                save(out / "sites.json", sites)
        save(out / "synthetic.json", synthetic(tmp))
        # Separate instrumented run so tracing overhead does not distort the timed runs.
        peaks = {}
        for name in [*cases, "synthetic"]:
            root = tmp / name if name == "synthetic" else (
                ROOT / "examples/tickets" if name == "tickets" else Path(sysconfig.get_path("stdlib")) / name)
            with closing(Index(root, tmp / "instrumented")) as index:
                tracemalloc.start()
                stats = index.refresh()
                peaks[name] = dict(peak_bytes=tracemalloc.get_traced_memory()[1], snapshot=stats["snapshot"])
                tracemalloc.stop()
        save(out / "python_allocations.json", peaks)
    manifest["end_utc"] = utc()
    manifest["dirty"] = bool(git("status", "--porcelain", "--untracked-files=no") or
                             revision != git("rev-parse", "HEAD"))
    save(out / "manifest.json", manifest)
    save(out / "summary.json", summarize(rows, sites, cases))
    seal(out)
    verify(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    default = ROOT / "benchmarks/runs" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    parser.add_argument("--output", type=Path, default=default)
    args = parser.parse_args()
    print(args.output)
    try:
        run(args.output)
    except Exception:
        print("Incomplete run. Keep partial output local for diagnosis.", file=sys.stderr)
        raise
