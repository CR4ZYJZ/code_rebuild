# Code Atlas

[简体中文](README.md) · P1 · English quick start and interface overview. The full design and pilot notes are in Chinese.

<a id="quickstart"></a>
## Quick start

Run from a trusted checkout with Python 3.10+ and SQLite support. The application uses the standard library and local assets.

```sh
git clone https://github.com/CR4ZYJZ/code_rebuild.git
cd code_rebuild
python -m atlas
```

Open the printed loopback URL. The bundled example searches for 工单审核流程 (ticket review). Click edge 2 to inspect the approval call. Use a node as a new entry, switch to callers, or open 重构草案 to propose module moves and call changes. Select an edge and a third visible function, then click 在此插入 and 预览草案 to inspect the two proposed links. Verify argument bindings, conditions and side effects manually. Export the draft before leaving the view. Ctrl+C stops the server.

From the checkout, `python -m atlas "/path/to/source" --port 0` opens a different source tree. Only analyze authorized local projects. The user interface is currently in Chinese. This single-user tool keeps plaintext source excerpts and manual reviews in `~/.cache/code_rebuild`. Use `--cache` for another private directory outside the source tree. Do not expose the server through a proxy.

## Contract checks

Expand 节点契约 for static parameter and return evidence. In a draft, choose the approval edge at line 10 and select `notify`. Mapping its result to the downstream ticket blocks insertion because `None` cannot provide a `Ticket`. Keep the original argument to review the duplicate notification risk. Expand 影响分析 after editing for bounded upstream and downstream paths, affected modules, writes and possible cycles.

The sample declarations apply to one exact source snapshot. Other projects use Python annotations and static evidence. Known conflicts block draft insertion. Uncertain mappings retain warnings. See the [ticket pilot](evidence/contracts.md).

<a id="concepts"></a>
## Core concepts

The code knowledge graph is a static approximation. A function has a relative path and a qualified name. Call evidence records a line, syntax order and some guards. Dynamic dispatch, aliases and framework wiring can yield missing or incorrect edges. Inspect the source before relying on an inference. Hybrid search combines lexical matching with a small bilingual concept dictionary.

Analysis does not import, run or rewrite the selected project. Existing agents keep their original behavior. The proposal is an in-memory draft. Behavior-preserving refactoring and runtime checkpoints remain future work.

<a id="extensions"></a>
## Extension points

`atlas.parser.extract` produces function records. `atlas.index.Index` stores symbols and edges in SQLite. `atlas.search.search` returns ranked results with reasons. `atlas.workbench` serves the local application. Keep benchmark labels separate from retrieval. See the [contributing guide](CONTRIBUTING.md).

```sh
python -m unittest discover -v
python -m benchmarks.verify evidence/20261229T140912Z
python -m benchmarks.contract_run --verify evidence/contracts-20261229T172725Z
```

[Archived measurements](evidence/README.md) are development pilots, including misses. No code or dataset license has been selected.
