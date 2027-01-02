# 离线桌面与项目理解实测

本轮验证三个问题。陌生工程能否在没有模型的情况下第一次建图？自然语言问题能否找对入口？从图中提取的实现能否通过同一组行为观察？这三项各用自己的证据和分母。

## 陌生项目第一次打开能否离线建图

实测可以。使用 [d99b38a 普通及私密窗口构建记录](windows-d99b38a/result.json) 对应的 Windows 便携包内置 Python 3.13.17，直接调用同一份私密工作区后端。此前未参与调参的两个公开项目只取发行包中的 Python 文件，排除测试和示例目录。版本、文件数量与输入摘要在运行前写入 [293f9fd 的测量脚本](../benchmarks/cold_open.py)。

| 陌生项目 | 文件 | 函数 | 已绑定项目内调用点 | 未绑定调用点 | 首次打开时间，秒 | 图与局部结果 |
|---|---:|---:|---:|---:|---|---|
| FastAPI 0.162.5 | 52 | 418 | 447 | 1,546 | 3.41 / 3.92 / 3.25 | 3 次相同 |
| SciPy 1.15.3 | 546 | 7,957 | 8,469 | 37,736 | 62.65 / 73.17 / 70.09 | 3 次相同 |

每次启动单独的解释器进程，去掉密钥和项目搜索路径。钩子先用一次套接字创建确认阻断生效，然后禁止 Python 套接字操作、导入当前目标包、模型请求和子进程。工作区不读已有工程记录。六次都解析了对应的全部文件，告警 0，未触发外发，未命中模型归档，没有生成项目缓存。计时包含工作区打开和概览生成，不含新进程启动和可视化绘制。未清理操作系统的文件缓存。

对排序后的函数标识、签名、行区间和每条边的源、目标与调用点计算摘要。再从默认入口追踪并核对局部函数、行号和边。未绑定数量是函数体内提取的调用点总数减项目内绑定数，包含内置函数、依赖库、动态调用和解析器遗漏。这里没有全部真实绑定的人工标注，**无法从这组结果计算调用图准确率或召回率**。审计钩子仅覆盖测试进程，不能证明整个系统、浏览器或二进制扩展永不联网。

[六次逐次记录](cold-20270102T040814Z/raw.json) · [环境与来源](cold-20270102T040814Z/manifest.json) · [一致性汇总](cold-20270102T040814Z/summary.json) · [独立进程脚本](../benchmarks/cold_worker.py)

发布前又用修复后的 Windows 包重复了两轮。每个项目累计 9 次打开，除了时间，记录的图和追踪指标全部一致。[发布前复核](#发布前复核)保留了一次异常计时和后续独立重跑的结果。

## 在没有见过的项目里找业务入口

[清单](../benchmarks/unfamiliar.json) 在提交 `010c1b5` 固定，SHA-256 为 `3f362c38ed4b21671564f98d38dd1b0a97789ea1f726096d448181ba927be081`。每个项目 10 个业务意图，每条有中英两个说法和一个目标函数，每种语言另有两道无关问题。只在四项目首次验证完成后对这套清单做第一次评测。实验顺序和上一批次的摘要写在[实验清单](holdout-20270102T032021Z/manifest.json)。这是开发团队内部事前封存，尚未进行第三方盲标。

| 留出项目 | 文件 / 函数 / 调用点 | 中文首位 / 前五 | 英文首位 / 前五 | 负例正确留空 |
|---|---:|---:|---:|---:|
| scikit-learn 1.7.2 | 322 / 3,961 / 4,588 | 1 / 3 | 9 / 9 | 3/4 |
| SQLAlchemy 2.0.58 | 218 / 8,953 / 3,913 | 3 / 4 | 6 / 8 | 4/4 |
| 合计 | 20 个意图 | 4/20 · 7/20 | 15/20 · 17/20 | 7/8 |

每题最多取 5 个不同候选，按相对文件路径和限定名精确匹配。目标缺失也计入分母。本次所有标注符号均存在。两种语言共享目标，不能把 40 个问题当作互相独立的 40 个意图。无关问题 `fresco restoration in caves` 误命中 `sklearn/utils/estimator_checks.py::check_n_features_in`。中文跨语言检索仍是短板。留出集已公开，下一轮只能作为回归样本。

[原始问题、结果、耗时与行号](holdout-20270102T032021Z/raw.json) · [分语言分方法得分](holdout-20270102T032021Z/summary.json)

### 模型能从现有候选中找回多少入口

按文件路径和限定名把同一意图的两次本地提问配对。在前五个候选里，5 个目标两种问法都出现，2 个只在中文出现，12 个只在英文出现，还有 1 个两边都缺失。举例来说，中文“生成混淆矩阵”没有返回候选，预写的英文问题把 `confusion_matrix` 排在第一。

[桌面咨询入口](../atlas/web/settings.js)只提供本次本地结果的前五个候选，[服务端](../atlas/advice.py)只接受候选序号或留空。保持这批中文问题和候选不变，即使模型每次都选对，首位命中最多也只有 **7/20**，其中 3 道题根本没有候选可供咨询。这里计算的是这一组候选的上限，没有实际调用模型。前置的问题改写、扩大召回范围或更好的本地跨语言检索才可能改变这个上限。

事后取两种问法各自的前五并集，最多十个候选，可覆盖 19/20 个目标。英文题是在评测前人工提供的，合并后也没有重排到前五。这项分析不能当成机器翻译或大模型的实测命中率。下面的代码可在仓库根目录复核分布，元组依次代表中文、英文是否命中。

```python
from collections import Counter
import json
from pathlib import Path
data=json.loads(Path("evidence/holdout-20270102T032021Z/raw.json").read_bytes())
totals=Counter()
for project,trial in data.items():
    rows=[r for r in trial["rows"] if r["expected"]]
    pairs={lang:{r["expected"]:r["agent"]["hits"] for r in rows if r["language"]==lang} for lang in ("zh","en")}
    zh,en=pairs["zh"],pairs["en"]
    assert zh.keys()==en.keys() and len(zh)*2==len(rows)
    assert all(len(page)<=5 for page in [*zh.values(),*en.values()])
    result=Counter((k in zh[k],k in en[k]) for k in zh)
    totals.update(result)
    print(project,result,"empty zh",sum(not page for page in zh.values()))
print(totals)
```

## 四个已知工程对照

开发集有 32 个中文正例和 4 个无关问题。按工单、Django、pandas、Matplotlib 的顺序运行。`names` 是标识符基线，`hybrid` 合并词表、描述和调用邻域，`agent` 加入分层证据、方向和调用点核对，`replay` 再复用[已保存的公开问题改写、摘要和相似度](replay.md)。未向任何供应商发新请求。历史证据只覆盖每个工程的少量函数，不能当作全项目深度向量索引。

| 工程 | 正例 | 名称首位 / 前五 | 本地混合 | 本地 Agent | 加入历史证据 |
|---|---:|---:|---:|---:|---:|
| 工单 | 5 | 0 / 0 | 5 / 5 | 5 / 5 | 5 / 5 |
| Django 5.2.9 | 5 | 1 / 1 | 5 / 5 | 5 / 5 | 4 / 5 |
| pandas 2.3.3 | 12 | 3 / 5 | 9 / 10 | 9 / 10 | 10 / 11 |
| Matplotlib 3.10.9 | 10 | 0 / 0 | 1 / 1 | 1 / 1 | 5 / 8 |
| 合计 | 32 | 4 / 6 | 20 / 21 | 20 / 21 | 24 / 29 |

四种方法均正确拒绝这 4 个负例。本地 Agent 在这些问题上未提高首位命中数。它提供逐条调用位置、分支条件、候选依据和边界提示，需要额外计算。回放与本地 Agent 相比，5 题的首位从错变对，1 题从对变错。Django 分页问题的本地结果是 `Paginator.get_page`，回放却把 `get_elided_page_range` 放在首位。Matplotlib “绘制折线图”回放首选 `draw`。回放仍未在前五找到 pandas “填充缺失值”、Matplotlib “保存图像文件”和“读取图片”的指定目标。

**模型泛化与稳定性仍未知。** 对同一批冻结的模型响应重复排序，只能验证回放程序。没有新项目多次独立模型采样，不能把 24/32 当作大模型解析陌生代码的正确率。后续需为新仓库分别盲标业务入口、调用边和条件，冻结模型、提示词、预算及候选范围，分别报告纯本地、仅向量、仅生成模型和融合结果。每道题用互相独立的多次调用统计首位一致率、跨次命中变化、拒答和费用。调用边另行计算准确率与召回率。执行轨迹只为实际经过的路径提供正向证据。

### 函数名正确，源码位置也可能错误

首次 Windows 回归，“读取 CSV 文件”命中了 `pandas/io/parsers/readers.py::read_csv`，界面显示第 631 行的重载声明，局部图只有一个节点。修复后进入第 880 行的带装饰器实现，保留第 631、690、750、810 行的声明。图中 7 个函数、10 处调用，含第 1026 行的 `_read`。带装饰器的函数仍禁止自动迁移。pandas 识别的函数数从 7,097 变为 7,078，调用点从 7,766 变为 7,791。修复未改问题和目标键。保留[修复前界面记录](windows-7c4e3e5/ui.json)和[修复后界面记录](windows-1af8cdd/ui.json)。

## 分层索引和增量复用

下表取提交 `b2436a8` 在 Windows CPython 3.10.4 的[逐项记录](desktop-20270102T041453Z/raw.json)和[机器汇总](desktop-20270102T041453Z/summary.json)。时间是单次观测，后台也有其他测试，不做跨项目性能外推。冷启动计解析和建层。再次打开计重读、比对和复用。增量测试在分析副本首个函数前插一行空行，核对行号漂移后还原。只重新解析一个文件，仍需要重算项目投影和部分指纹。

| 项目 | 文件 / 函数 / 调用点 | 冷启动 / 再次打开 / 单文件变更，秒 | 更新 / 复用卡片 | 本地提问首次 / 重复中位数，毫秒 |
|---|---:|---:|---:|---:|
| 工单 | 3 / 8 / 8 | 0.054 / 0.010 / 0.041 | 16 / 0 | 5.71 / 4.76 |
| Django | 883 / 9,122 / 6,067 | 81.15 / 4.23 / 10.71 | 26 / 14,184 | 61.83 / 17.12 |
| pandas | 299 / 7,078 / 7,791 | 75.28 / 3.85 / 8.50 | 5 / 10,587 | 121.21 / 14.69 |
| Matplotlib | 154 / 5,652 / 4,718 | 41.88 / 2.34 / 6.49 | 201 / 8,324 | 45.57 / 9.57 |

每次关库重开，未改动时均重新解析 0 个文件、重建 0 张卡片，能复用第一题的本机答复。卡片计数包括项目、模块、文件、职责和函数。工单样例绑定人工契约快照，文件一旦有变动，全组回退并重新生成。Matplotlib 中多个定义位于同一文件，行号变化也会使相关调用者的卡片失效。

## 隔离迁移与行为观察

| 项目入口 | 提取实现 / 其中跨目录 | 包数 / 依赖读取参数 | 实现实际执行 | 行为观察一致 |
|---|---:|---:|---:|---:|
| 工单 `review_ticket` | 8 / 0 | 3 / 9 | 8 | 3/3 |
| Django `Paginator.get_page` | 4 / 4 | 2 / 10 | 4 | 8/8 |
| pandas `stringify_path` | 2 / 2 | 2 / 9 | 2 | 6/6 |
| Matplotlib `is_color_like` | 2 / 0 | 2 / 7 | 2 | 6/6 |

脚本按固定清单模拟确认职责组，从图生成两个独立的 Python 文件副本。入口和原签名保留，Django 实现由 `django/core` 移至 `django` 下的子包，pandas 由 `pandas/io` 移至 `pandas` 下的子包。另有[两目录夹具](../tests/test_relocate.py)在修改模块常量后观察到返回值由 11 变为 26，两份副本相同。工单和 Matplotlib 在同一目录内分包。

[测量程序](../benchmarks/desktop_run.py)及[行为探针](../benchmarks/replay_probe.py)记录调用帧、观察结果、异常、签名、文件摘要和差异摘要。验证了输入目录和分析副本已恢复，副本图回读无漂移，候选确实经过了提取后的实现。pandas 和 Matplotlib 的运行复用本机已安装的原生依赖。脚本针对指定的可信公开输入执行，未运行上游项目完整测试套件。以上 23 组观察不属于新加的 Docker 运行入口。后者仅在[内部夹具](../tests/test_rehearsal.py)检查了测试工作进程、临时依赖、错误路径和确认边界，本机容器引擎没有运行。

## 发布前复核

提交 `dbf28e3` 修复了五个实际问题。折叠一条短分支后，仍可通过长分支看到同一函数。业务邻域中的调用示例和外部调用方列表排除了已判定不可执行的调用。上次工程的索引损坏时，桌面保留原文件并回到工单。私密窗口的目录提示与内存模式一致。隔离测试的摘要纳入了 `unittest.TestCase.subTest` 标识和重复次数，因此同一父测试下少执行一次相同参数的子测试，也会返回 `unverified`。

- [369 项 Python 测试](check-dbf28e3/tests.txt)和[五组界面测试](check-dbf28e3/manifest.json)通过。[桌面图谱](check-dbf28e3/desktop.txt)覆盖上游、下游和双向的不等长汇合与环。[咨询测试](check-dbf28e3/consultation.txt)仅使用本地预设响应。实际 [Windows 普通和私密窗口](windows-dbf28e3/result.json)分别通过 13 项和 8 项检查。
- 在[首次界面复测](windows-dbf28e3/ui-timeout.json)中，工单完成后，Django 等待后端启动超时，记录只含工单。[单独建缓存重跑](windows-dbf28e3/ui.json)按原顺序完成了四个项目。在等待期间本机时钟发生了长时间跳变。[四项目回归](desktop-20270102T043449Z/raw.json)中的 Django 冷启动、[一次断网复测](cold-20270102T043522Z/raw.json)中的 SciPy 首次测量以及整套 Python 测试的时间都跨过了异常间隔。这些数值按原样保留，不用于速度比较。
- [四项目汇总](desktop-20270102T043449Z/summary.json)中，32 个正例和 4 个负例的本地及回放前五、节点、引用位置与 `b2436a8` 一致，23 组迁移行为观察均一致。[单独重测的六次首次打开](cold-20270102T060305Z/raw.json)与前两轮逐项目比较，函数及调用图摘要、局部追踪结果均一致。18 次测量覆盖两个公开代码快照，测量次数不能当成独立项目数。所有复测只使用已封存数据和本机代码，没有重新调用模型。
- 最后一轮使用 `dbf28e3` 便携版，三次打开 FastAPI 用时 2.85、2.87、3.09 秒，SciPy 用时 49.63、57.06、48.12 秒。时间仅计后端分析与概览生成，完整测量范围见[首轮说明](#陌生项目第一次打开能否离线建图)。

## 原始数据与重算

- [首次已知项目](desktop-20270102T031132Z/manifest.json) · [原始输出](desktop-20270102T031132Z/raw.json) · [留出集](holdout-20270102T032021Z/manifest.json) 共享提交 `8b63555`。先完成四项目，再打开两个留出项目。未重写尝试。
- [重载修复后](desktop-20270102T033831Z/manifest.json) · [原始输出](desktop-20270102T033831Z/raw.json) · [当时的测试记录](check-1af8cdd/manifest.json) 对应提交 `1af8cdd`。
- [四项目发布前复测](desktop-20270102T041453Z/manifest.json) · [原始输出](desktop-20270102T041453Z/raw.json) · [Windows 构建与窗口验收](windows-b2436a8/result.json) · [便携版四项目界面](windows-b2436a8/ui.json) 对应提交 `b2436a8`。两次修复后回归与首次的总体入口命中数相同。
- 此次 [Python 测试](check-b2436a8/tests.txt) 366 项通过。[五组界面测试](check-b2436a8/manifest.json)包括[桌面图谱](check-b2436a8/desktop.txt)和[模拟咨询](check-b2436a8/consultation.txt)。后者用固定返回值且阻断外部连接，不代表线上模型可用性。Windows 包实际窗口通过 12 项普通检查和 7 项私密检查。另用内置 Python 启动同一桌面的回环入口，核验四个项目的首题、函数选择、源码行和图。浏览器界面可操作与首选函数正确分别计量。
- 每个目录的 `SHA256SUMS` 便于对照当前文件，未进行第三方签名。时间和运行环境见各自清单。第三方库源码、浏览器状态、缓存、可执行文件和凭据不随报告上传。

```sh
python -m benchmarks.desktop_run --verify evidence/desktop-20270102T031132Z
python -m benchmarks.desktop_run --verify evidence/holdout-20270102T032021Z
python -m benchmarks.desktop_run --verify evidence/desktop-20270102T033831Z
python -m benchmarks.desktop_run --verify evidence/desktop-20270102T041453Z
python -m benchmarks.desktop_run --verify evidence/desktop-20270102T043449Z
python -m benchmarks.cold_open --verify evidence/cold-20270102T040814Z
python -m benchmarks.cold_open --verify evidence/cold-20270102T043522Z
python -m benchmarks.cold_open --verify evidence/cold-20270102T060305Z
python -m unittest discover -v
```

重算已有数据不需要模型密钥。重新采集需在干净检出中准备[固定输入](../benchmarks/replay_run.py)、Python 版本和本机依赖。运行 `python -m benchmarks.desktop_run`，验证成功后可用 `--holdout benchmarks/runs/本次目录` 做已公开清单的回归。运行 `python -m benchmarks.cold_open --bundle 解压后的CodeAtlas目录` 需要本机有对应版本的 FastAPI 和 SciPy 发行包。各命令会拒绝不符的输入摘要。结果保存在 `benchmarks/runs`，临时源码和缓存位于 `.local`。客户端验证可在设置 Playwright 和浏览器后运行 `node tests/desktop.cjs` 与 `node tests/consult.cjs`。
