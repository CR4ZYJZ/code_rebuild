# 模型检索、继承副本与执行覆盖

[工作台操作](../docs/adr/0018-evidence.md) · [产品定位与研究假设](../docs/research-direction.md)

点项目名下载模型记录，点轨迹下载对应基线。两种文件分别用于知识库的 **载入证据** 和 **分支对照** 中的 **对照运行轨迹**。实验按照表格顺序运行。环境为 Windows、CPython 3.10.4。

| 可导入的记录 | 分析范围 | 用于验证重构的入口 |
| --- | --- | --- |
| [工单](deep-20270102T013300Z/tickets.json) · [轨迹](replay-20270102T013304Z/tickets-trace.json) | 8 个函数 | `review_ticket` |
| [Django 5.2.9](deep-20270102T013300Z/django.json) · [轨迹](replay-20270102T013304Z/django-trace.json) | 9,122 个函数 | `Paginator.get_page` |
| [pandas 2.3.3](deep-20270102T013300Z/pandas.json) · [轨迹](replay-20270102T013304Z/pandas-trace.json) | 7,097 个函数 | `stringify_path` |
| [Matplotlib 3.10.9](deep-20270102T013300Z/plot.json) · [轨迹](replay-20270102T013304Z/plot-trace.json) | 5,652 个函数 | `is_color_like` |

## 已知题上的检索

四组均见过预期结果。复用[工单与 Django](../benchmarks/focus_questions.json)、[pandas](../benchmarks/blind_pandas.json)、[Matplotlib](../benchmarks/holdout_plot.json) 中文问题。每题用路径及限定名严格判定代表函数。每格是首位命中数 / 前五命中数，每组另有一道无关问题，四种方法均返回空结果。

| 项目 | 正题数 | 本地混合 | 仅改写后查描述 | 合并两路，移除向量分 | 最终融合 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 工单 | 5 | 5 / 5 | 3 / 3 | 5 / 5 | 5 / 5 |
| Django | 5 | 5 / 5 | 3 / 5 | 4 / 5 | 5 / 5 |
| pandas | 12 | 9 / 10 | 10 / 11 | 10 / 11 | 10 / 11 |
| Matplotlib | 10 | 1 / 1 | 8 / 8 | 8 / 8 | 8 / 8 |
| 合计 | 32 | 20 / 21 | 24 / 27 | 27 / 29 | 28 / 29 |

- Matplotlib 的收益主要来自问题改写。最终十道正题只有一道首位结果在向量候选集中。保存图像、读取图片仍未命中指定入口。合并原词与改写后，向量分在 Django 分页题把首位从错误候选恢复为 `Paginator.get_page`。其余项目的首位命中数未因向量变化。不能据此断言向量在新项目上普遍有效。
- pandas 仍会混淆 `Index` 与 `DataFrame` 的去重和填充方法。工单的 `workflow_approve` 把“审核流程”缩小成批准动作，补测首位只有 4/5。随后加入原始问题与源码文档首行完全相同时的优先规则，离线重排恢复 5/5。这是开发集调参。
- 每个项目仅用限定名、文档首行和静态计数准备候选描述。捕获的分数仅用于本地可召回的函数。原词与改写各取前 15 张卡，再按同卡代表函数去重。未运行全库向量化，未向提供方提交完整源码、预期答案或轨迹。
- 初轮 DeepSeek 的 8 次请求均返回 HTTP 402。退回本地问题和静态资料，北京百炼完成 10 次向量请求。初轮的改写列实际使用原词和描述检索。补测沿用同一集合，按首轮各题候选轮流取名次，分别锁定 5、10、10、10 个函数。DeepSeek 的 `deepseek-flash` 完成 4 次问题改写与 4 次函数归纳，北京百炼 `text-embedding-v4` 完成 4 次描述向量更新，问题向量复用本地缓存。
- 累计 30 次请求，含 8 次失败。分项目计 7、7、8、8 次。公开记录保留输入指纹、耗时、用量、改写、短摘要、相似度和逐题排序。离线重排的 `records` 和 `states` 描述被复用的原记录，本次新请求见 `manifest.requests`，为空。未公开原始向量、密钥、完整响应或缓存。

## 图码往返和真实执行

| 项目 | 选中函数数 | 基线与候选观测一致 | 唯一命中的入口候选路径 / 枚举数 | 可能受影响的其他调用者 |
| --- | ---: | ---: | ---: | ---: |
| 工单 | 8 | 3/3 | 3/3 | 0 |
| Django | 4 | 8/8 | 3/4 | 2 |
| pandas | 2 | 6/6 | 2/3 | 39 |
| Matplotlib | 2 | 6/6 | 3/4 | 84 |

先用脚本确认业务组并从画布生成父副本，在副本故意修改返回逻辑并验证阻断。逐项目恢复逻辑，添加审核注释，回读接受为第二版。把入口移到 `gateway` 职责包，保存草稿并生成子副本。四次故意修改均被阻断，四次注释均被保留。校验父副本未被覆盖、原始输入未被修改，运行中观察到了各项目全部被选中的新实现。

- 只执行固定样例。工单覆盖通过、驳回和权限不足，包含状态、审核记录与通知。Django 检验正常页、越界和无效页码，pandas 涉及字符串、路径、字节和空值，Matplotlib 涉及颜色周期、颜色名和无效值。探针对比入口签名、返回值表示或异常类型。行为对照并非完整项目测试，也未比较所有副作用。
- 基线使用独立进程自动记录 23 例。每例都唯一对应到已枚举的入口路径，合计 11/14 条路径被命中。未命中的路径仍可能可达。候选另用函数帧验证新实现被调用。工单、Django、pandas、Matplotlib 的检索首题不一定与重构入口相同。
- 架构演化在专门的分析副本中比较提取前后，沿本版和前一版分别回查三跳。受影响数字为静态待核对名单，不代表已有故障。复制后的包装器、局部导入和重名函数标识变化都会影响计数。另有别名重绑定的独立回归测试。
- 试跑时 Django 缺少 `asgiref`，已按既有验证流程加载哈希固定的依赖。浏览器试跑发现隐藏文件输入被错误计入筛选栏宽度，新增父子副本也改变了版本数量。修复后再运行。首次与复核后正式实验均归档，试跑未完成的部分未计入汇总。

## 可追溯记录

| 阶段 | 代码提交 | 档案 |
| --- | --- | --- |
| 模型首次运行 | fc81566 | [输入](deep-20270102T012814Z/manifest.json) · [逐项数据](deep-20270102T012814Z/raw.json) · [汇总](deep-20270102T012814Z/summary.json) · [校验](deep-20270102T012814Z/SHA256SUMS) |
| 首次再分包 | fc81566 | [输入](replay-20270102T012833Z/manifest.json) · [逐项数据](replay-20270102T012833Z/raw.json) · [汇总](replay-20270102T012833Z/summary.json) · [校验](replay-20270102T012833Z/SHA256SUMS) |
| 模型补测 | a4372c8 | [输入](deep-20270102T013300Z/manifest.json) · [逐项数据](deep-20270102T013300Z/raw.json) · [汇总](deep-20270102T013300Z/summary.json) · [校验](deep-20270102T013300Z/SHA256SUMS) |
| 审查修复后再分包 | a4372c8 | [输入](replay-20270102T013304Z/manifest.json) · [逐项数据](replay-20270102T013304Z/raw.json) · [汇总](replay-20270102T013304Z/summary.json) · [校验](replay-20270102T013304Z/SHA256SUMS) |
| 最终离线重排 | 9768d0b | [输入](offline-20270102T013721Z/manifest.json) · [逐项数据](offline-20270102T013721Z/raw.json) · [汇总](offline-20270102T013721Z/summary.json) · [校验](offline-20270102T013721Z/SHA256SUMS) |

[审查后 304 项与浏览器日志](check-a4372c8/) · [最终 305 项及三组浏览器回归](check-9768d0b/) · [四项目客户端实测](client-9768d0b/replay-client.json)

## 如何复核

以下命令仅复算记录、检查文件摘要和基本一致性。独立复现仍需重新执行相应程序。

```sh
python -m benchmarks.deep_run --verify evidence/deep-20270102T012814Z
python -m benchmarks.deep_run --verify evidence/deep-20270102T013300Z
python -m benchmarks.deep_run --verify evidence/offline-20270102T013721Z
python -m benchmarks.replay_run --verify evidence/replay-20270102T012833Z
python -m benchmarks.replay_run --verify evidence/replay-20270102T013304Z
```

在干净检出中按[前一轮环境](hybrid.md)准备 Django 发行包、[已固定探针依赖](../benchmarks/refactor_run.py)和相同版本的已安装 pandas、NumPy、Matplotlib。以下实验不调用模型。仅在信任固定发行包的环境执行重构探针，目录与子进程隔离不能替代操作系统安全沙箱。

```sh
python -m benchmarks.deep_run --replay evidence/offline-20270102T013721Z
python -m benchmarks.replay_run
python -B -m benchmarks.capture_tickets
```

要对历史模型记录运行新排序，可把 `--replay` 改为 `--rescore`。离线复现使用保存的分数，不重新生成向量。要还原早期排序请检出表中对应实现并在外部提供档案。四个工作台分别使用上述快照、端口 8765、8766、8768 和 8769，准备好 Playwright 后可运行以下 UI 核验。

```sh
node tests/replay_clients.cjs evidence/deep-20270102T013300Z evidence/replay-20270102T013304Z
```
