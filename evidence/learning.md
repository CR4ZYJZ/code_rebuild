# 业务理解、人工校正与图码往返

本轮在 Windows 上先运行工单，再运行 Django 5.2.9，最后进行陌生项目检索。开发轮与冻结轮的原始观测、压缩分组表和校验文件分别保存。校正动作由脚本模拟，不代表真实用户的满意度或专家标注。

| 轮次 | 版本 | 公开记录 |
| --- | --- | --- |
| 开发轮 | `4d59722` | [配置](learning-20261231T015259Z/manifest.json) · [原始观测](learning-20261231T015259Z/raw.json) · [分组](learning-20261231T015259Z/structure.json.gz) · [汇总](learning-20261231T015259Z/summary.json) · [校验](learning-20261231T015259Z/SHA256SUMS) |
| 冻结轮 | `8dc3c32` | [配置](learning-20261231T020037Z/manifest.json) · [原始观测](learning-20261231T020037Z/raw.json) · [分组](learning-20261231T020037Z/structure.json.gz) · [汇总](learning-20261231T020037Z/summary.json) · [校验](learning-20261231T020037Z/SHA256SUMS) |
| 公开工单单次模型请求 | `8dc3c32` | [调用记录与引用](advice-20261231T015924Z/raw.json) · [核对结果](advice-20261231T015924Z/summary.json) · [校验](advice-20261231T015924Z/SHA256SUMS) |

## 有哪些函数，如何分组

冻结轮从问题自动定位入口，再核对事先固定的目标范围。输入“工单审核流程”，得到 8 个函数，覆盖 3 个文件。输入“分页获取指定页面，页码超出范围时怎么办”，得到 Django 的 4 个方法。两个问题均已用于开发。候选职责可以重叠，归属视角的组则彼此互斥。

| 指标 | 工单 | Django |
| --- | ---: | ---: |
| 项目索引函数数 | 8 | 9,122 |
| 自动分组数 | 1 | 4,186 |
| 装饰器入口线索 | 0 | 59 |
| 所问流程的候选职责组合 | 10 | 2 |
| 首次构建业务目录，已有索引 | 1.97 毫秒 | 1.70 秒 |
| 选区确认后的总分组 | 1 | 4,185 |
| 其中人工确认组 | 1 | 1 |
| 隔离副本组内调用点 | 8 | 4 |
| 选区内未解析调用点 | 3 | 7 |
| 前后行为观测匹配 | 33/33 | 88/88 |
| 基线与候选各自测试套件 | 6 通过 | 61 通过，1 跳过 |

分组表为 gzip 压缩的 JSON，保留每一组的成员、组内计数和组间调用计数。复算核对函数集合完整、不重复，组内与组间调用总数和输入索引一致。目录时间是本机单次观测。装饰器线索、业务分组和职责建议尚无独立领域专家正确率。

## 校正和同步的实测过程

1. 首先记录未经校正的发现结果。脚本分别确认“受理中心”“翻页兜底处理”。关闭索引并重开后，两个名称均能召回对应入口及成员。两个项目没有自动共享记录。
2. 用已确认分组生成隔离功能包。给候选实现的返回表达式加等价括号。旧的预览标识被拒绝。重新读取后只有源码表示变化，接收为候选图 v2，再从图生成不同模块名的新副本。确认语法、调用边与同步后节点摘要，核对新实现文件保留了手工修改。
3. 在最后一份基线与候选上运行公开样例探针和固定测试套件，比较接口、结果、状态、异常、分支和调用轨迹。Django 测试只覆盖指定分页与工具模块，`test_func_accepts_kwargs_deferred_annotations` 因解释器版本跳过。通过的有限用例不能证明全项目行为等价。
4. 在另行复制的测试源目录中，给 `read_roles` 和 `Paginator._get_page` 的定义行分别加注释触发证据变化，确认旧分组转为待复核、人工别名停止参与检索，再恢复并核对快照。工单固定契约绑定完整样例摘要，所以改动也使其他工单契约失去样例配置。单元测试另覆盖独立的传递依赖变化、同目标集合的调用别名改绑和无关文件变动。
5. 两轮主实验都拦截并计数平台模型发送入口，触发次数为零。独立模型实验仅发送固定公开工单。DeepSeek Flash 返回 4 组建议，8 个引用均落在对应函数的执行或条件行。耗时约 1.82 秒，输入 945、输出 345 个 token。只发布分组成员、行号、响应字段摘要和调用元数据。引用合法无法证明描述准确。

## 陌生项目泛化

Rich 13.9.4 的[首次结果](system.md)用于改进中文词表及类名与方法名的联合匹配。故本轮 Rich 只能当回归集。另在 `30e2f73` [预登记 Click 8.1.8](../benchmarks/holdout_click.json) 的 wheel 摘要与 12 道题。冻结后才获取这个包，仅静态解包分析，未导入、安装或执行。测试设计者知道库名和公开 API，未实行独立双盲。每题一个指定目标，缺失或前五未命中记零。问题、目标、全部排名和纳秒计时保存在文件中。

| 数据 | 文件 / 函数 | 首位 | 前五 | MRR@5 | 边界入口首位 |
| --- | --- | ---: | ---: | ---: | ---: |
| Rich 旧题回归 | 78 / 879 | 12/12 | 12/12 | 1.000 | 11/12 |
| Click 首次留出 | 16 / 499 | 2/12 | 7/12 | 0.361 | 4/12 |

两个项目的 24 个指定目标均已索引。入口重排考虑下游调用数，效果有升有降。Rich 的 `Console.capture` 首位检索正确，入口却选中 `Console.print`。Click 的以下结果暴露了回调、转发、装饰器和测试环境定位的不足。

| Click 问题 | 指定目标 | 跨语言名次 | 入口首位 |
| --- | --- | ---: | --- |
| 向命令组添加子命令 | Group.add_command | 2 | CommandCollection.add_source |
| 解析命令的参数 | Command.parse_args | 2 | Command.parse_args |
| 通过上下文调用回调函数 | Context.invoke | 未中 | _make_cached_stream_func 内部函数 |
| 向另一个命令转发当前参数 | Context.forward | 未中 | Command.parse_args |
| 显示选项的帮助记录 | Option.get_help_record | 1 | Option.get_help_record |
| 将路径参数转换为文件路径 | Path.convert | 2 | File.convert |
| 给命令添加选项装饰器 | option | 未中 | CommandCollection.add_source |
| 在终端提示用户输入 | prompt | 2 | prompt |
| 让用户确认是否继续 | confirm | 1 | confirm |
| 输出消息到控制台 | echo | 未中 | Result.output |
| 在测试运行器中执行命令 | CliRunner.invoke | 3 | CliRunner.isolation |
| 为测试创建隔离文件系统 | CliRunner.isolated_filesystem | 未中 | Editor.edit_file |

留出后 `6baa6e2` 增加入口候选比较及人工确认入口，没有重新评分或更改排序规则。以上成绩只描述当次本地检索。`matched` 用于核验实验约束和观测，不表示全部检索成功。

## 复算

```sh
python -m benchmarks.learning_run --verify evidence/learning-20261231T015259Z
python -m benchmarks.learning_run --verify evidence/learning-20261231T020037Z
python -m benchmarks.learning_run --verify evidence/advice-20261231T015924Z
```

复算只读本仓库材料。重新测量请使用干净检出，准备[固定 Django 包、源码和测试依赖](engineering.md)及[Rich](../benchmarks/unseen.json) 对应 wheel 到 `.local/`，运行 `python -m benchmarks.learning_run`。复现留出需另准备 [Click](../benchmarks/holdout_click.json) 的指定 wheel 并追加 `--holdout`。`--ticket-model` 独立执行，需获得联网授权并配置 `DEEPSEEK_API_KEY`，最多发起一次付费请求。

[冻结轮单测](check-8dc3c32/tests.txt) · [客户端更新后单测](check-6baa6e2/tests.txt) · [工作台](check-6baa6e2/browser.txt) · [报价](check-6baa6e2/studio.txt) · [递归调度](check-6baa6e2/tree.txt) · [功能规则](../docs/adr/0012-architecture-learning.md)
