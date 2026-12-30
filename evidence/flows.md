# 工单业务问答与控制流实测

本次使用仓库自有的 [Python 工单样例](../examples/tickets)，3 个文件、8 个函数、8 处已链接调用。测量记录来自真实 API、解析器和浏览器运行，未接触生产工单。问题、目标与预期控制流见[固定用例](../benchmarks/flow_cases.json)。首题在开发中已经用于连通性和界面调试。开发集由同一项目维护者设计，仅用于验证功能和发现问题。

| 轮次 | 源码版本 | 证据 | 测试 |
| --- | --- | --- | --- |
| 初测 | [ef44484](https://github.com/CR4ZYJZ/code_rebuild/commit/ef44484ea37d6ee2aa2a8a9a90ea76b483d42189) | [清单](flow-20261230T012919Z/manifest.json) · [原始响应与图](flow-20261230T012919Z/raw.json) · [汇总](flow-20261230T012919Z/summary.json) | [63 个单测](flow-20261230T012919Z/tests.txt) · [浏览器](flow-20261230T012919Z/browser.txt) |
| 复测 | [1d12141](https://github.com/CR4ZYJZ/code_rebuild/commit/1d12141b61b8f31ad5153b0d3f95373a83a8532a) | [清单](flow-20261230T013333Z/manifest.json) · [原始响应与图](flow-20261230T013333Z/raw.json) · [汇总](flow-20261230T013333Z/summary.json) | [67 个单测](flow-20261230T013333Z/tests.txt) · [浏览器](flow-20261230T013333Z/browser.txt) |

复测改进了共享索引的快照检查、未提交问题的保护、复合条件与写入展示、草案切换及用量缺失处理。两轮题目相同，不得合并为八个样本。正式测量前的浏览器调试曾遇到旧的源码标记、切换候选时读取已清空的图、迟到详情覆盖草案选择等问题，回归用例已加入测试。

## 结果与误差

两次测量的首选入口结果一致。按单一预设函数是否排在第一位计分。联网模式包括模型选择入口，无法据此单独判断向量模型贡献。

| 问题 | 预设入口 | 空缓存离线 | 联网及回放 |
| --- | --- | --- | --- |
| 工单审核流程 | review_ticket | review_ticket | review_ticket |
| 谁有资格审批这张票据？ | check_permission | approve_ticket | check_permission |
| 如果审核未通过，工单会怎样？ | reject_ticket | approve_ticket | review_ticket |
| 审核结果存到了哪个发件箱？ | notify | review_ticket | notify |

离线命中 1/4，联网命中 3/4。第三题模型选择包含后续记录、通知、返回值的编排函数，回答中确实引用了 `reject_ticket` 与 `set_status`。保留预设单入口计分，按未命中记录。未来可预先标注可接受入口集合，并另评路径、答案和证据覆盖。离线模式不能可靠处理否定词。

首题两轮联网都得到 4 个功能组、9 个不同实体。两项条件、5 处入口调用和三条终止路径与预设一致。通过路径依次是第 8、9、10、13、14、17 行，驳回将第 10 行换成第 12 行，无权限只经过第 8、16 行。该结果仅反映解析器投影，未执行目标代码。

复测收集到 4 条模型回答、18 处源码行引用，均通过函数和行号存在性检查。未做独立人工双标或语义正确性评分。两轮分别启动空缓存离线、允许联网、关闭联网重新打开同一缓存三个阶段。每轮回放 4/4 的候选、回答和图与该轮联网结果完全相同。两轮的自然语言与引用选择有差异，不能要求新请求逐字一致。

复测首题联网耗时 2798 ms，含首次职责建图和文档向量生成。其余题为 1043、1155、1055 ms。首题回放 16 ms。每轮 1 次职责请求、1 批函数向量、4 次查询向量与 4 次回答请求。复测 DeepSeek 报告 5076 tokens，百炼报告 340 tokens。计时为本机 `perf_counter_ns` 下的单次应用调用，不包含浏览器渲染。结果不能外推到大工程或作为生产性能承诺。

## 复核与重跑

`raw.json` 保存问题、候选与分数、证据行、控制流、功能组、结构化模型结果、调用状态、输入摘要、返回模型标识、用量与耗时。省略密钥、鉴权头、供应商请求标识、完整浮点向量及推理过程。下面命令离线校验文件清单并复算已保存的结果，不能重现远端模型内部计算或从浮点向量独立重算排名。

```sh
python -m benchmarks.flow_run --verify evidence/flow-20261230T012919Z
python -m benchmarks.flow_run --verify evidence/flow-20261230T013333Z
```

在干净提交上运行 `python -m benchmarks.flow_run` 做纯离线测量。设置进程环境变量后可用 `python -m benchmarks.flow_run --online-tickets --browser` 发起新一轮收费请求，浏览器需要 [Node 和 Playwright](../CONTRIBUTING.md)。新结果保存在忽略的 `benchmarks/runs`，发布前须单独检查。工作台不读取预设标签或试验档案。详见[数据边界](../docs/adr/0004-semantic-flows.md)。
