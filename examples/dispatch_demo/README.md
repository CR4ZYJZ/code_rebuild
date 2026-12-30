# 独立示范工程 · 业务积木与动态调度

## 报价图客户端

在仓库根目录运行 `python -m examples.dispatch_demo.studio --port 8767 --database quote.sqlite`，打开 [127.0.0.1:8767](http://127.0.0.1:8767/)。演示仅监听本机。可通过 `--port 0` 自动选择空闲端口。浏览器测试命令为 `node tests/studio.cjs`，需要 Playwright 和可用的 Chromium，支持 `BROWSER_PATH` 指向浏览器可执行文件。

1. 新建实例。商品金额为元，1 至 8 件，最多两位小数。会员价商品序号从 1 开始，0 表示不用会员价。各折扣按分向下取整。
2. 在“汇总商品”后的加号插入“满百减十”。点“标准配送”可替换成“加急配送”或移除。点击“下一步”观察展开，也可点击“运行”持续执行到下一个断点。
3. 勾选模拟超时后新建实例可试验失败重试。处理超时后再运行，已成功的分支保留。刷新网页或重启服务仍可选择最近的实例。已执行部分冻结。
4. 等待复核时切换复核员，通过后切回操作员继续运行。复核后仍可插入不改价的留痕节点。驳回则结束本次实例。
5. 临时插拔仅影响当前实例。发布者可将调整保存为新模板，新实例才会采用。所有角色均在浏览器中模拟，事件仅记录角色，不识别真实用户。

![报价图与执行事件](../../docs/images/studio.png)

报价使用一层动态分支，递归整数子图单独演示。更多约束见[设计说明](../../docs/adr/0009-agent-and-transfer.md)。

## 串行整数调度

这是整数计算示例，不导入工作台、工单或 Django。需要 Python 3.10+ 和 SQLite。复制整个目录后也可从父目录执行 `python -m dispatch_demo demo.sqlite`。

在仓库根目录运行以下命令，查看两份真实实例的最终状态和事件。建议使用新的本地数据库。再次执行会追加两份新实例。

```sh
python -m examples.dispatch_demo demo.sqlite
python -m unittest tests.test_scheduler_demo
```

[flow.json](flow.json) 定义初始流程 `double → finish`，输入 3 先乘 2 再加 1，预期结果 7。每个实例保存当时的节点和流程版本。[engine.py](engine.py) 提供本地注册的处理器、节点端口校验与状态机。

| 操作 | 作用范围 |
| --- | --- |
| `step` 和 `run` | 前进一步，或连续运行至等待、失败、拒绝或完成 |
| `insert` 和 `remove` | operator 仅在该实例尚未进入的边上插入或移除临时节点，不改变静态流程 |
| `decide` | reviewer 处理持久化的人工等待。拒绝进入终态，重复提交被拦截 |
| `retry` | operator 只可恢复允许安全重试且处于失败状态的步骤 |
| `get` 和 `audit` | 读取当前实例及时间、角色、修订、节点、尝试序号和逻辑执行键 |

[可执行示例](__main__.py) 在第一个实例完成乘法后插入日志，移除再插入日志，随后插入人工环节。关闭数据库后重新连接再批准。末步模拟两次超时，一次自动重试耗尽后人工重试。再次打开数据库后从末步继续。第二个实例按原流程完成。示例的角色名由调用方显式传入，仅用于检查状态转换，未接入身份认证。

状态与事件同一事务提交。加载未匹配的引擎版本会拒绝继续。仅限受信任的本地演示，不执行任意插件，暂不处理外部副作用、并行汇合、超时调度或分布式恢复。实例插件不发布为通用流程，也不会写入被分析的项目。

## 动态模板与递归子图

执行 `python -m examples.dispatch_demo.fanout fanout.sqlite`。模块只依赖同一目录的引擎和标准库。演示将 `[1, [2, 3], 4]` 按 [template.json](template.json) 展开。偶数走乘二，奇数走加一，也可显式指定已注册的子类。数组表达并行子任务，按位置取回各子任务的输出，求和后再进入上层汇合。空数组输出 0。

```python
from contextlib import closing
from examples.dispatch_demo.fanout import Fanout

with closing(Fanout("fanout.sqlite")) as scheduler:
    job = scheduler.start([1, {"kind": "double", "value": 3}, [4, 5]], {"workers": 2})
    print(scheduler.advance(job)["steps"])

with closing(Fanout("fanout.sqlite")) as scheduler:
    print(scheduler.run(job)["output"])  # 22
```

[Fanout](fanout.py) 每次提交一批就绪任务与事件。默认深度 5、宽度 12、最多 128 个节点、4 个工作线程，允许按实例调整到上限 16、64、1024、16。启动后按已保存的实例计划执行，校验引擎和计划指纹。演示在一个分支首次运行时模拟超时，其余分支可以继续。状态转为 `paused` 后重新连接并调用 `retry(job, "0.1.0", "operator")`，只恢复指定失败的分支。

批次内的线程只执行已注册的纯计算。单机 SQLite 写事务覆盖整个批次，进程中途退出时未提交的批次可能重算。此机制不承诺外部副作用只执行一次。该示范没有开启远程脚本、LLM 任意路由、生产认证或跨机器调度。
