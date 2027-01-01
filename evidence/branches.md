# 分支对照、架构草稿与 pandas 留出试验

## 工单与 Django 5.2.9

三轮都在 Windows、CPython 3.10.4 上先测工单，再测 Django。两个已知开发样例的 17 项检查均通过。每轮包括静态路径、精选检索、画布草稿、架构反馈、隔离提取与同步、调用覆盖和行为对照。主实验禁用模型请求。固定样例优势不能外推到陌生项目。

| 最终轮 | 工单审核 | Django 分页 |
| --- | ---: | ---: |
| 已索引函数 / 已解析有效调用 | 8 / 8 | 9,122 / 6,067 |
| 入口候选 / 到目标的候选 | 3 / 2 | 4 / 6 |
| Agent 收录 / 字符数，预算 3,000 | 2 / 1,538 | 4 / 2,821 |
| 目标推理首次 / 重复，毫秒 | 5.92 / 1.08 | 11.91 / 1.82 |
| 重复推理复用的函数段 / 新建 | 3 / 0 | 2 / 0 |
| 首次精选 / 重复精选，毫秒 | 6.15 / 0.42 | 1,504.61 / 0.73 |
| 草稿成员 / 旧版保存被拒绝 | 8 / 是 | 4 / 是 |
| 跨包直接调用对覆盖 | 5/5 | 2/2 |
| 基线与候选逐例观测一致 | 33/33 | 88/88 |
| 两侧各自通过 / 跳过 | 6 / 0 | 61 / 1 |

- 工单 L8 权限判断失败时，L16 抛出异常。通过和驳回在 L9 分开，经 L10 → L3 或 L12 → L8 调用 `set_status`。目标模式只跟踪到相应调用点。
- Django L79 开始，正常、非整数回退、空页回退三条返回路径与一条其他异常退出。在 `page` 中 L92 的末页处理又产生二选一，经 L85 → L94 到 `_get_page` 共有六种组合。Agent 上下文只收入前四条并标记截断。这些是静态条件组合，尚未逐条用运行轨迹验证。
- 核对入口和前缀的行号序列、实际调用、指纹与重复结果。检索首次计时前已建图、生成知识卡并执行过普通检索。首次追踪目标前已经解析入口。重复调用使用同一索引。单次计时排除浏览器绘制，期间有并行测试，不能据此承诺性能。单测另验证重开缓存、单段变化重算、词表版本更新、内联条件、超过 16 个调用和过长后缀。
- 在隔离副本将工单拆成三个包，Django 只提取分页器四个方法到两个包。对照输出、异常、状态和调用观测。Django 上游套件限分页与工具模块，两侧都因解释器版本跳过 `test_func_accepts_kwargs_deferred_annotations`。原项目快照保持一致。有限用例不能证明全工程等价。
- 浏览器在临时工程测试画布保存、重开、拆分、撤销和人工校正预选。常驻客户端只测试选区与撤销，未保存或批准校正。常驻工单客户端有既往 8 条模型证据，演示未发起模型请求。

[最终轮原始数据](branches-20270101T020848Z/raw.json) · [汇总](branches-20270101T020848Z/summary.json) · [输入清单](branches-20270101T020848Z/manifest.json) · [校验](branches-20270101T020848Z/SHA256SUMS) · [首轮原始数据](branches-20270101T015645Z/raw.json) · [首轮汇总](branches-20270101T015645Z/summary.json) · [首轮校验](branches-20270101T015645Z/SHA256SUMS)

[中间轮原始数据](branches-20270101T020254Z/raw.json) · [中间轮汇总](branches-20270101T020254Z/summary.json) · [中间轮校验](branches-20270101T020254Z/SHA256SUMS)。调整重载解析后，工单与 Django 入口及终点候选的逐条记录保持相同。

## 陌生项目 pandas 2.3.3

[预登记](../benchmarks/blind_pandas.json)随 `5c1819f` 固定了本机发行包 299 个非测试 Python 文件的联合摘要、12 个中文问题及限定函数、1 个负例、2 个提取目标和 6 类输入。题目由开发方根据公开接口指定，没有独立标注员。命中标准是精选卡的代表函数路径完全相同。分母包含所有正例，包括未索引或未返回的目标。只反映此版本和这些查询。

首轮 `9fe1f79` 成功索引，首次记录排名时因将列表初始化为字典触发 `AttributeError`。没有落盘的排名，未进入重构。[失败记录](pandas-20270101T015929Z/raw.json) · [清单](pandas-20270101T015929Z/manifest.json) · [校验](pandas-20270101T015929Z/SHA256SUMS)。随后增加模拟实验的回归测试，修复容器类型。未按 pandas 排名调整题目、匹配规则或词表。完整轮开始时使用新目录，先封存排名，再尝试提取。

### 首次完整检索，8a9d470

7,181 个函数节点，7,302 个已解析调用。12 个目标标识均存在。首位 **3/12**，前五 **5/12**，无关查询正确空返回 **1/1**。以下排名直接取自[逐题首轮记录](pandas-20270101T020525Z/ranking.json)。横线表示未进前五。

| 查询 | 目标 | 排名 |
| --- | --- | ---: |
| 读取 CSV 文件 | `read_csv` | 3 |
| 读取 Excel 工作表 | `read_excel` | 1 |
| 读取 JSON 数据 | `read_json` | 1 |
| 读取 Parquet 文件 | `read_parquet` | 2 |
| 解析 HTML 表格 | `read_html` | — |
| 合并两个数据表 | `merge` | — |
| 拼接多个数据表 | `concat` | — |
| 转换日期时间 | `to_datetime` | — |
| 数据透视表 | `pivot_table` | — |
| 生成日期范围 | `date_range` | 1 |
| 删除重复行 | `DataFrame.drop_duplicates` | — |
| 填充缺失值 | `NDFrame.fillna` | — |

CSV 和 Parquet 都把 `TextFileReader.read` 排在首位。查询“合并两个数据表”首先返回 `DataFrame.combine`，“填充缺失值”没有候选。这组失误提示后续需要区分通用动作、文件格式、方法归属和领域术语。答对单个负例不足以估计误报率。

排名已落盘后，提取预览抛出 `ValueError`。相同的源码快照下，`stringify_path` 和 `_expand_user` 的无后缀标识分别落在第一条类型声明上，两个函数间没有可用调用边，关联范围检查拒绝了选区。此轮没有生成候选，更没有行为通过结论。[原始失败记录](pandas-20270101T020525Z/raw.json) · [先行保存的排名摘要与输入](pandas-20270101T020525Z/manifest.json) · [校验](pandas-20270101T020525Z/SHA256SUMS)

### 看过失败后的复测，a9ad66c

将通过严格检查的顶层 `typing.overload` 声明保留在实际实现的契约中。限定模块内显式导入、未重绑定、至少两个连续省略号声明及紧接的单个无装饰器实现。提取时保留声明和入口，只移动实现体。允许形参上的直接无参 `__fspath__()` 协议调用，仍拒绝其他私有名称等不支持的结构。未修改 pandas 源码、题目、候选目标或词表。此轮是针对失败原因的回归验证，不能再次作为盲测。

复测索引为 7,097 个函数节点和 7,766 处已解析调用。少计入 84 个声明，调用解析数增加 464。13 题的前五列表逐项与原记录一致。首位 3/12，前五 5/12，负例 1/1。重载修复没有改善这些问题的排名。

在基线和候选两个独立进程中，从各自目录加载 `pandas.io.common`，其余运行依赖使用本机同版本发行包。`stringify_path` 和 `_expand_user` 分别测试文本、Path、字节、内存流、整数和 None。逐例记录签名摘要、类型、值或异常类型、返回对象是否为输入本身、流状态以及本地调用轨迹。两侧均正常退出，候选 12/12 进入新实现，**12/12 观测一致**，同步扫描无待接受的改动或阻断。原始源码、基线和候选各自在测试前后的摘要一致。未运行 pandas 全套测试，未覆盖真实文件系统、远程路径或其他输入组合。

[复测逐题排名](pandas-20270101T021110Z/ranking.json) · [行为、轨迹和目录摘要](pandas-20270101T021110Z/raw.json) · [汇总](pandas-20270101T021110Z/summary.json) · [清单](pandas-20270101T021110Z/manifest.json) · [校验](pandas-20270101T021110Z/SHA256SUMS)

截图及路径记录中的分页器片段来自 Django 5.2.9，附[原发行包的许可证](Django-5.2.9-LICENSE.txt)。公开归档不含工程副本、数据库、凭据和本机目录。

## 复算

```sh
python -m benchmarks.branches_run --verify evidence/branches-20270101T020848Z
python -m benchmarks.pandas_run --verify evidence/pandas-20270101T020525Z --ranking-only
python -m benchmarks.pandas_run --verify evidence/pandas-20270101T021110Z
```

离线复算核对归档校验和并从原始数据重算。首轮缺少排名，只有错误及输入档案。要在干净检出复测，使用 [Django 实验环境](engineering.md)，在同一解释器安装对应的 pandas 2.3.3 发行包与依赖。本次 NumPy 2.2.6。先运行 `python -m benchmarks.branches_run`，再运行 `python -m benchmarks.pandas_run`。实验会检查固定输入摘要，在 `.local` 放置私有副本并将公开候选记录写入 `benchmarks/runs`。仅在信任相关发行包时执行。禁用模型和隔离目录不能替代操作系统安全沙箱。

实际客户端用 [Playwright 脚本](../tests/branch_clients.cjs)检查。分别在 8765、8766 打开工单和 Django 5.2.9 演示，使用没有相同选区已保存组合的测试工程。准备 Playwright 及可选的 `BROWSER_PATH` 后，执行 `node tests/branch_clients.cjs evidence/branches-20270101T020848Z/raw.json`。检查仅访问两个回环地址。

[最终单测](check-a9ad66c/tests.txt) · [客户端](check-a9ad66c/browser.txt) · [独立示范](check-a9ad66c/studio.txt) · [递归调度](check-a9ad66c/tree.txt) · [清单](check-a9ad66c/manifest.json) · [校验](check-a9ad66c/SHA256SUMS) · [前两轮单测](check-9fe1f79/tests.txt) / [复测](check-8a9d470/tests.txt) · [真实客户端交互结果](client-a9ad66c/branches-client.json) · [交互校验](client-a9ad66c/SHA256SUMS) · [操作说明](../docs/adr/0016-branches.md)
