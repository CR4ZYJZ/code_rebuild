# 功能包往返与行为核验 · 两轮本机测量

## 实测结论

每轮固定顺序先工单、再 Django 5.2.9。运行环境 Windows、CPython 3.10.4，无模型调用。最终测量对应 `b05cacd186405478729874261aa0c0ae20e8667d`，环境和时刻按本机 UTC 记录。数据来自实际子进程执行，输入为自有示例和公开项目构造的测试用例。

| 最终轮 | 选择范围 | 既有用例 | 新生成 | 逐例观测一致 | 语句路径种类 |
| --- | --- | ---: | ---: | ---: | ---: |
| [工单记录](nodes-tickets-20261230T074342Z/raw.json) · [汇总](nodes-tickets-20261230T074342Z/summary.json) | 3 文件的 8 个函数 | 9 | 24 | 33 / 33 | 8 |
| [Django 记录](nodes-django-20261230T074343Z/raw.json) · [汇总](nodes-django-20261230T074343Z/summary.json) | 索引 883 个 Python 文件，提取 4 个分页方法 | 14 | 74 | 88 / 88 | 12 |

1. **功能包往返**　从图选区生成隔离父副本。仅在其 `handler.py` 给工单角色读取或分页调用返回表达式加一对冗余括号，模拟 IDE 编辑。旧指纹不能继续改名。重新解析、确认候选图 v2，再将模块名追加 `_next`，生成独立子副本。每次只有一个实现的源码文本变化，节点 UID 保持不变，接收后与子副本重新解析得到的图摘要相同。逻辑变更、缺参和签名冲突另用回归测试验证。
2. **行为核验**　比较子副本和未修改基线。使用[原用例](../benchmarks/refactor_cases.json)与[扩展规则](../benchmarks/node_run.py)生成去重输入。工单组合批准、拒绝、大小写及空值和权限、缺字段、已有记录等状态。分页覆盖 0、1、4、5、8、9、12、13 条输入，围绕首页、末页及越界生成请求，保留原有空集限制、非法值和孤页场景。
3. **实际执行**　按原入口记录限定名、签名和文档摘要。逐例对照结果类型、异常及消息、原入口调用序列、[语句位置轨迹](../benchmarks/refactor_probe.py)和状态。工单包括审核人、状态、历史、发件箱。分页包括输入、页内容、总页数、前后页、所属对象。两边均检查进程退出和副本摘要，额外核对基线预期及源项目未变。路径种类为基线轨迹去重计数，不能推导分支覆盖率。
4. **独立调度器**　工单记录的 `demo` 字段是另一个工程的整数示范，与工单业务没有调用关系。两实例从 3 开始，末值均为 7。实例一经历临时日志插拔、人工等待与批准、连续两次模拟超时、一次自动重试和一次人工重试。重新连接后乘法节点没有重复执行。实例二只走原有的乘法和加一。保存完整事件、尝试序号、角色和执行键。

[首轮工单](nodes-tickets-20261230T074019Z/)与[首轮 Django](nodes-django-20261230T074020Z/)对应 `b0ce302`。复查后增加了数值类型、子集入口、文件编码、参数绑定、证据完整性和调度器声明校验，再对相同输入执行最终轮。两轮使用相同用例，不累计独立样本量。另附[127 项单测](check-b05cacd/tests.txt)和[浏览器测试输出](check-b05cacd/browser.txt)。模拟故障与反例测试不计入目标项目的一致用例。

## 复核与复现

工作台“行为核验”可载入本页链接的 `raw.json` 查看逐例记录。命令行复算不执行目标代码，校验各目录文件清单、SHA-256、用例指纹和汇总。

```sh
python -m benchmarks.node_run --verify evidence/nodes-tickets-20261230T074342Z
python -m benchmarks.node_run --verify evidence/nodes-django-20261230T074343Z
python -m benchmarks.node_run --verify evidence/nodes-tickets-20261230T074019Z
python -m benchmarks.node_run --verify evidence/nodes-django-20261230T074020Z
python -c "from benchmarks.verify import ROOT, check_files; check_files(ROOT/'evidence/check-b05cacd')"
```

重新执行可从干净检出按以下顺序运行。下载需要联网，已有固定依赖时跳过下载步骤。指纹和运行边界沿用[首版隔离重构试验](refactor.md)。只执行经过固定指纹验证的来源和本次生成的副本，测试不加载外部提供的候选代码。

```sh
python -m benchmarks.node_run --project tickets
python -m pip download --no-deps --only-binary=:all: --dest .local Django==5.2.9
python -m pip download --no-deps --only-binary=:all: --dest .local/probe-deps asgiref==3.8.1 sqlparse==0.5.3 typing-extensions==4.12.2
python -m benchmarks.node_run --project django
```

`benchmarks/runs/` 保存每次独立档案，`.local/<运行名>/cache/sandboxes/` 保存父子副本、契约和变更。测试中断会保留已完成阶段及错误类型。父副本的 `manifest.json` 反映生成时的版本，括号编辑后以 `raw.edited` 摘要核对。实际第三方代码、缓存和数据库不公开。

本次范围只包含列表分页、关闭国际化的最小 Django 配置与工单示例。没有执行 Django 全量回归、第三方服务、真实并发或未知项目。行跟踪无法区分同一行内的全部短路表达式。包装入口还会影响调用栈和反射。观测一致仅适用于这些输入与观测字段。
