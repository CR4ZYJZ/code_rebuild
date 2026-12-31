# 架构探索、问题定位和隔离重排实测

固定公开工单和 Django 5.2.9 各运行两轮，每轮先工单后 Django。试验档案均由本机真实运行生成。业务校正由脚本模拟。两轮主实验屏蔽模型发送入口，调用次数均为零。

| 阶段 | 测量版本 | 记录 |
| --- | --- | --- |
| 开发轮 | `eed4998` | [输入与环境](explorer-20261231T063942Z/manifest.json) · [原始记录](explorer-20261231T063942Z/raw.json) · [汇总](explorer-20261231T063942Z/summary.json) · [校验](explorer-20261231T063942Z/SHA256SUMS) |
| 复核后 | `f66ec54` | [输入与环境](explorer-20261231T064524Z/manifest.json) · [原始记录](explorer-20261231T064524Z/raw.json) · [汇总](explorer-20261231T064524Z/summary.json) · [校验](explorer-20261231T064524Z/SHA256SUMS) |

## 复核后结果

| 观测 | 工单 | Django |
| --- | ---: | ---: |
| Python 文件 / 函数 | 3 / 8 | 883 / 9,122 |
| 首次读取探索目录 | 1.87 ms | 2,242.52 ms |
| 已有目录上提交问题 | 3.62 ms | 327.41 ms |
| 读取入口邻域 | 0.50 ms | 1.21 ms |
| 局部图函数 / 调用点 | 8 / 8 | 4 / 4 |
| 条件、异常、返回、写入等语法证据 | 7 | 15 |
| 代码读回后再按图重排的定义 | 8 | 4 |
| 前后行为观测一致 | 33/33 | 88/88 |
| 原版与副本各自的测试结果 | 6 通过 | 61 通过，1 跳过 |

时间为单次后端调用，索引已建立，不含浏览器渲染。本轮与平台测试在同一主机上运行，未控制负载。调用最密集的 Django 样例节点 `django/utils/translation/__init__.py::gettext` 有 76 个直接上游函数。遍历 13 页后逐项核对调用方和调用点计数，无漏项或重复。两道业务题均已用于开发，入口分别为 `review_ticket` 和 `Paginator.get_page`。

实验重开项目，检查平台上下文与 Agent 选区。脚本给副本中一个返回表达式加等价括号，验证旧预览会被拒绝，确认读回后按业务入口和调用层级在新包中重排。核对签名、逐函数源码、语法树、调用摘要及项目快照。原项目与候选使用相同输入和限定测试集。两边都跳过 `test_func_accepts_kwargs_deferred_annotations`。未运行全部 Django 测试，结果仅覆盖所列场景。依赖变化实验仅改动额外复制的测试源树，之后恢复快照。

## 已知问题回归

原排序和新排序都在本轮对同一批已知问题运行。每题一个指定函数，未命中前五计零。两个项目都曾用于调试，结果不能外推到新项目。

| 项目 | 首位命中 | 前五命中 | MRR@5 |
| --- | ---: | ---: | ---: |
| Click 8.1.8 原跨语言检索 | 2/12 | 7/12 | 0.361 |
| Click 8.1.8 探索入口 | 7/12 | 11/12 | 0.729 |
| Rich 13.9.4 原跨语言检索 | 12/12 | 12/12 | 1.000 |
| Rich 13.9.4 探索入口 | 11/12 | 12/12 | 0.944 |

Click 的命令转发仍未命中前五。重载定义与实现同名时，唯一指定目标也可能偏离用户真正想找的实现。Rich 的“显示正在进行的状态提示”将 `Console.status` 从第一排到第三，首位是 `PromptBase.render_default`。逐题结果见 `rank` 和 `intent`。原始[首次 Click 留出记录](learning.md)保留不变。

## 复算与实际客户端

```sh
python -m benchmarks.explorer_run --verify evidence/explorer-20261231T064524Z
```

复算核对归档校验和、问题、调用位置与条件、行号范围、引用文本摘要、函数映射、页内计数、测试和排名。开发轮使用对应 `eed4998` 检出的程序和开发轮档案的绝对路径执行同一命令。开发轮没有新增的证据文本摘要，复核后收紧了校验。两个版本都已复算。重新测量请在干净检出中按[前一轮准备说明](learning.md)放置 Django、Click、Rich 固定包和测试依赖，再运行 `python -m benchmarks.explorer_run`。

[237 项单测](check-f66ec54/tests.txt) · [工作台](check-f66ec54/browser.txt) · [报价](check-f66ec54/studio.txt) · [递归调度](check-f66ec54/tree.txt) · [退出码与版本](check-f66ec54/manifest.json) · [校验](check-f66ec54/SHA256SUMS)

[客户端抽查](client-f66ec54/explorer-client.json)在两套真实工作台上提交问题、展开多跳图、核对源码并加载本轮原始观测。[公开工单模型引用](client-f66ec54/xp-model.json)另行检查。DeepSeek Flash、百炼 text-embedding-v4 的四阶段均复用本机缓存，返回 7 个引用并检查首个引用的行号跳转，不计作新模型实测。[抽查校验](client-f66ec54/SHA256SUMS) · [客户端操作说明](../docs/adr/0013-explorer.md)
