# Code Atlas

[简体中文](README.md) · English quick start and interface overview. The full design and pilot notes are in Chinese.

## Open an unfamiliar Python project offline

Run `python -m atlas.desktop "/path/to/source"` with Python 3.10+ and open the printed loopback address. Omit the path to try the ticket sample. Follow calls, compare candidate functions and inspect the implementation and its conditions. Default mode keeps readable source and question history in a local cache. Add `--private` for a read-only, in-memory project session. [Windows x64 build](windows/README.md) includes `CodeAtlas.exe` and `CodeAtlas-Private.exe`.

The first graph needs no API key or pretrained model. Local analysis uses Python syntax, indexed call sites, a bilingual vocabulary and rule-based descriptions. Dynamic dispatch may be missing. Cloud consultation is optional, separately launched, and subject to per-project review and a request limit. [Privacy and runtime checks](docs/adr/0020-privacy.md) · [Unseen projects and repeatability](evidence/desktop.md)

![Ticket approval workflow with source citations](docs/images/desktop.png)

## Replay a real review without API keys

Run `python -m atlas` in the checkout. In **项目全景与知识库**, use **载入证据** to load the [ticket model packet](evidence/deep-20270102T013300Z/tickets.json). Open **分支对照** and use **对照运行轨迹** to compare the [three recorded cases](evidence/replay-20270102T013304Z/tickets-trace.json) with candidate paths. To regenerate that trace in a disposable copy, run `python -B -m benchmarks.capture_tickets`.

A saved diagram can now move approved functions between packages while retaining reviewed edits in a new isolated copy. [Guide](docs/adr/0018-evidence.md) · [Model ablation and four-project trials](evidence/replay.md)

## Find a workflow and review a package split

Search for “工单审核流程” in **项目全景与知识库**. The default hybrid search combines identifiers, local function descriptions and directed calls. Inspect a match at its source or load [recorded observations](evidence/hybrid-20270101T125646Z/raw.json) in **分支对照** to compare static paths with baseline runs.

Assign functions in a confirmed business group to packages in **编辑画布**. Save the draft, preview the diff and create an isolated copy. You can inspect edits in the copy and reconcile supported changes with its graph. The input tree stays read-only. **架构演化** compares indexed snapshots. [Workflow and limits](docs/adr/0017-hybrid.md) · [Results including the held-out Matplotlib trial](evidence/hybrid.md)

## Compare branches and edit an architecture draft

Look up “工单审核流程” in **项目全景与知识库**. Select **分支对照** to compare approval, rejection and permission failure. Click any step to inspect its source. Choose `set_status` as a destination in the focused graph to compare different call chains to the same function.

Open **编辑画布** to select, move, group and ungroup modules or functions. Save a local layout or send a function selection to **带入业务校正** for human review. Saving a draft leaves the source and approved boundaries unchanged. Paths are bounded static candidates. [Guide](docs/adr/0016-branches.md) · [Trials and held-out pandas results](evidence/branches.md)

![Selecting approval and rejection as one group](docs/images/architecture-draft.png)

## Focus on one workflow

In **项目全景与知识库**, search for “工单审核流程”, set the entry as the starting point (**设为起点**) and click **业务聚焦**. Select `set_status` to inspect one path. The graph lets you change direction and depth or return to the project map. Switch from **精选** to **全部匹配** to review the wider candidate set. The workbench stores local diagnostic decisions and flags changed evidence for review. [Guide](docs/adr/0015-focus.md) · [Paired trials](evidence/focus.md)

![Django pagination call neighborhood](docs/images/focus-django.png)

## Explore a whole project

Open **项目全景与知识库** and search for “工单审核流程”. Select **设为起点** on the review entry, then choose `set_status` from the members. Click a highlighted edge to inspect the call site. The local knowledge base groups evidence by responsibility or module. **架构检查** lists cycle, fan-out and duplication candidates for human review. Approved groups can be split into packages in an isolated copy. [Design and limits](docs/adr/0014-panorama.md) · [Ticket and Django runs, including the failed check](evidence/panorama.md)

![Django pagination on the project canvas](docs/images/panorama-django.png)

Open **架构探索** to browse modules, groups and functions. Ask “工单审核流程” and select **分析路径** to locate the ticket review entry. Use **展开多跳图** to trace branches back to source lines. Approved groups can guide local extraction and definition ordering in a new isolated copy. [Usage and scope](docs/adr/0013-explorer.md) · [Recorded trials](evidence/explorer.md)

Use **业务理解与校正** to compare entry candidates, inspect branches, select functions and review a named group. Confirmed names stay in project-local memory. Changes to indexed functions or call bindings suspend reuse until reviewed. Users can explicitly export a name template. The receiving project selects its own members and entry. [Review workflow](docs/adr/0012-architecture-learning.md) · [Measurements and holdout](evidence/learning.md)

Open **项目业务架构图** for module dependencies, cross-file business groups and candidate entries. Follow a function to its source or inspect **归属依据** for paths from distinct entries. The map retains cycles, unresolved calls and unconnected functions. Export a filtered page as Mermaid or the entire indexed graph as JSON.

![Ticket review graph](docs/images/map.png)

Four local roles coordinate scoped extraction on isolated copies. The browser previews plans and displays recorded probes. See the [measurements](evidence/system.md) for the limits of static coverage, behavioral checks and the first Chinese retrieval trial on Rich. Only the [standalone demo](examples/dispatch_demo/README.md) supports editing quote workflows through a restricted Python representation.

<a id="quickstart"></a>
## Quick start

Run from a trusted checkout with Python 3.10+ and SQLite support. The application uses the standard library and local assets.

```sh
git clone https://github.com/CR4ZYJZ/code_rebuild.git
cd code_rebuild
python -m atlas
```

Open the printed loopback URL. The bundled example searches for 工单审核流程 (ticket review). In the business flow, press ＋ to drill into a function or a line number to inspect its source. The breadcrumb returns to the parent. Switch to 调用图 and click edge 2 to inspect the approval call. Use a node as a new entry, switch to callers, or open 重构草案 to propose module moves and call changes. Select an edge and a third visible function, then click 在此插入 and 预览草案 to inspect the two proposed links. Verify argument bindings, conditions and side effects manually. Export the draft before leaving the view. Ctrl+C stops the server.

Networking is off by default. For the exact bundled ticket snapshot only, set the process environment variables `DEEPSEEK_API_KEY` and `DASHSCOPE_API_KEY` (Beijing), then run `python -m atlas --online-tickets`. Uncached questions and sample material go to DeepSeek and DashScope, including an automatic example query at startup. Charges may apply. Keep private data out of questions. SQLite retains model results across restarts. [Pilot results](evidence/flows.md) cover the small example only.

From the checkout, `python -m atlas "/path/to/source" --port 0` opens a different source tree. Only analyze authorized local projects. The user interface is currently in Chinese. This single-user tool keeps plaintext source excerpts and manual reviews in `~/.cache/code_rebuild`. Use `--cache` for another private directory outside the source tree. Do not expose the server through a proxy.

## Explore paths and resume work

Open 项目结构 to browse modules, functional groups and functions. Expand 路径推理 to filter branch outcomes. 任务上下文 shows a bounded evidence bundle, a static call chain and local handoff notes. Save a checkpoint to resume after reopening the same project and cache. Changed evidence requires a fresh review. [Django pilot results](evidence/scale.md) include offline rechecks, limited model calls and known misses.

## Review an isolated refactoring

Select `review_ticket`. Use 控制流细图 to inspect three bounded paths, jump to source or export a Mermaid graph. 工程记忆 stores decisions, constraints, lessons, risks and migration freezes locally. Confirm a proposal to include it in task context. A source snapshot change requires fresh review after reindexing. Active freezes keep blocking extraction until archived or superseded. Set `--memory-root` to keep records outside the rebuildable cache.

Open 跨模块与沙箱, select a group by shared writes or vocabulary, or select all eight functions. Enter `ticket_review`, review the diff and choose 生成隔离副本. Each run under the private cache's `sandboxes/` includes `baseline/`, `candidate/`, `manifest.json` and `change.diff`. Only indexed Python files are copied. Keep copies private. Drafts can supply moves to a single feature. Edge changes stay in the review view.

Original entry points delegate to extracted implementations. Additional frames and imports can affect reflection, tracebacks and loading behavior. [Differential tests](evidence/nodes.md) run only against copies of two pinned public fixtures, separately from the workbench. They cover specific inputs and observed effects.

## Synchronize a feature and inspect a report

Each isolated feature package includes an implementation in `handler.py` and a contract snapshot in `node.json`. Edit a function body, open 副本同步, click 重新读取副本 and inspect the changes. Confirm to record a new candidate graph revision. Rename a feature and preview a child copy with the accepted edits. The workbench keeps the parent and original intact. Use 行为核验 to compare observations in a [ticket report](evidence/nodes-tickets-20261230T074342Z/raw.json) or [Django report](evidence/nodes-django-20261230T074343Z/raw.json).

Run `python -m examples.dispatch_demo demo.sqlite` from the checkout to see an independent serial workflow insert temporary steps, wait for review and resume after injected failures. It uses its own integer example. The target project never loads this scheduler.

## Insert a forwarding node and check the result

In 副本同步 select a call within the synchronized package. Choose 插入 to preview a forwarding function and its argument bindings. Generate a new copy, then use 拔除 to reverse the transformation. Only generated forwarders can be removed. Editing arbitrary business logic through graph edges remains a proposal. 工程 Skill shows project-local review checklists derived from these operations. Only manually approved versions enter task context.

Use 行为核验 with the [ticket](evidence/engineering-tickets-20261230T102923Z/raw.json) or [Django](evidence/engineering-django-20261230T102926Z/raw.json) report to compare the original with either generated version. [Project tests and limitations](evidence/engineering.md) cover specific Django test modules, observed paths and the original source hashes.

Run `python -m examples.dispatch_demo.fanout fanout.sqlite` to try nested fan-out, deterministic joins and recovery of a failed branch. This separate prototype only uses registered integer handlers.

## Contract checks

Expand 节点契约 for static parameter and return evidence. In a draft, choose the approval edge at line 10 and select `notify`. Mapping its result to the downstream ticket blocks insertion because `None` cannot provide a `Ticket`. Keep the original argument to review the duplicate notification risk. Expand 影响分析 after editing for bounded upstream and downstream paths, affected modules, writes and possible cycles.

The sample declarations apply to one exact source snapshot. Other projects use Python annotations and static evidence. Known conflicts block draft insertion. Uncertain mappings retain warnings. See the [ticket pilot](evidence/contracts.md).

## Registry, operations and versions

Open 契约中心 to inspect contract revisions or declare missing field types. Select a call in 重构草案 to replace its target or check removal and reconnection. The default scope is one call site. Selecting all indexed callers checks each site, including those outside the view. Known conflicts block the entire operation. Field adapters describe mappings for review and do not run. Save a named draft in 草案版本, compare revisions or restore and branch from one. Changes to the source snapshot or registry invalidate replay.

Search also indexes code identifiers and short literals. Graph mode follows callers and callees up to two hops from each of three seeds and shows static call paths. See [pilot data](evidence/registry.md) for scope and limitations.

<a id="concepts"></a>
## Discover a feature from a question

Open **从问题发现业务边界** and enter 工单审核流程. The local ranker combines Chinese phrases, English identifiers, documentation and call evidence. Review the candidate entry, private dependencies, shared callers and unresolved calls. Preview the extraction before confirming an isolated copy.

Open [the recorded run](evidence/cycle-20261230T145857Z/raw.json) in **行为核验** to compare the ticket and Django results. The freeze rehearsal retains one dependency in place and reports a partial extraction even when all tested observations agree. Only the pinned benchmark runner executes tests. See [evaluation and caveats](evidence/cycle.md).

The [recursive tree editor](http://127.0.0.1:8767/tree) runs alongside the standalone quoting example. Drag nested branches, replay events, retry failures or copy an instance to a draft.

## Extraction proposals and local rule sharing

Select a function and open **重构 Agent**. Local mode extracts the selected entry. With `--online-tickets` and explicit DeepSeek selection, the public ticket example can send a short request and bounded call evidence for a structured proposal. Read the proposed scope, dependency edges and local diff before creating an isolated copy. Use **行为核验** to open the [paired observations](evidence/lab-20261230T131751Z/raw.json) and switch between tickets and Django. The Django workbench stays offline.

**共享核验** publishes a fixed set of review rules from an enabled skill. Another project using the same local engineering directory can adopt these rules for a selected function. Approval, publication and adoption are separate. Source code and free-form notes stay in their original project.

Run `python -m examples.dispatch_demo.studio` and open the [standalone quote demo](http://127.0.0.1:8767/). Try inserting a discount, switching delivery methods, resuming a failed item and reviewing the total. The role selector simulates local users. The demo does not modify target projects. See [measurements and limitations](evidence/lab.md).

## Core concepts

The code knowledge graph is a static approximation. A function has a relative path and a qualified name. Call evidence records a line, syntax order and some guards. Dynamic dispatch, aliases and framework wiring can yield missing or incorrect edges. Inspect the source before relying on an inference. Hybrid search combines lexical matching with a small bilingual concept dictionary.

The workbench keeps the selected project read-only, leaves its agents alone and never executes the generated copies. Platform engineering records and drafts stay local. Runtime checkpoints are confined to the standalone demos.

<a id="extensions"></a>
## Extension points

`atlas.parser.extract` produces function records. `atlas.index.Index` stores symbols and edges in SQLite. `atlas.search.search` returns ranked results with reasons. `atlas.workbench` serves the local application. Keep benchmark labels separate from retrieval. See the [contributing guide](CONTRIBUTING.md).

```sh
python -m unittest discover -v
python -m benchmarks.verify evidence/20261229T140912Z
python -m benchmarks.contract_run --verify evidence/contracts-20261229T172725Z
```

[Archived measurements](evidence/README.md) are development pilots, including misses. No code or dataset license has been selected.
