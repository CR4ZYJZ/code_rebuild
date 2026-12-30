# 工单与 Django · 隔离重构对照试验

## 结果

按工单、Django 的顺序，在 Windows、CPython 3.10.4 上完成了两轮本地测量。当前实现版本为 `ab47703740265ee0a7e5a237c51ab7a1ca0977d3`。两轮中每个项目都各建一份未修改基线和一份重构副本，两个进程分别执行同一批输入。未调用模型。

| 最终轮 | 已索引 Python 文件 | 聚合范围 | 入口静态路径 | 实际提取 | 一致用例 |
| --- | ---: | --- | ---: | --- | ---: |
| [工单记录](refactor-tickets-20261230T021729Z/raw.json) · [汇总](refactor-tickets-20261230T021729Z/summary.json) | 3 | 3 文件、8 函数、8 处调用、10 组 | 3 | 8 个函数 | 9 / 9 |
| [Django 记录](refactor-django-20261230T021730Z/raw.json) · [汇总](refactor-django-20261230T021730Z/summary.json) | 883 | 5 文件、17 函数、43 处调用、5 组 | 4 | 4 个分页方法 | 14 / 14 |

- 工单从 `review_ticket` 聚合和拆分。通过时，实测依次进入审核、权限、角色、通过、设置状态、记录和通知。缺失角色字段时，轨迹在角色读取结束，得到 `KeyError`，状态仍为 pending，历史与发件箱为空。另有驳回、其他决定、权限不足、跨团队、缺失历史或发件箱以及已有审核记录等输入。
- Django 从 `Paginator.count` 考察跨模块关系。检查函数签名的公共工具将其连接到管理文档相关函数，说明聚合会混入共享工具的其他调用方。以 `Paginator.get_page` 检查控制流和拆分，只提取 `get_page`、`validate_number`、`page` 和 `_get_page`。保留原方法及子类可覆盖的入口。非法页码、越界、零、负数、小数、字符串、空集、孤页合并和严格接口异常都在输入集中。
- 两组试验均检查冻结拦截、重开索引后的记忆召回和归档退出，原始源码快照、两份副本运行前后指纹、选择范围和接口核验均通过。工单新增 `_atlas_ticket_review.py`，Django 新增 `django/core/_atlas_pagination.py`。新实现有额外调用帧。组间允许重叠，路径是静态候选，未评估业务分组准确率或运行覆盖率。

## 观测与边界

[输入和预期](../benchmarks/refactor_cases.json)固定了节点、顺序和预期返回值或异常类名。[探针](../benchmarks/refactor_probe.py)记录原入口调用序列，新增实现帧不纳入轨迹。另存签名、模块、限定名、文档摘要、返回值、异常类型及消息。工单额外观察状态、审核历史、发件箱和审核人。分页观察输入、页内容、总页数、前后页和所属分页器。Django 关闭国际化且未加载应用，输入为列表。

[测量程序](../benchmarks/refactor_run.py)检查基线预期、调用序列非空和两边逐例记录指纹相同，缺失、重复、错序会失败。单独检查接口、源快照与副本摘要。`elapsed_ns` 为完整探针子进程的墙钟时长，含启动开销，不能据此宣称提速。未测完整 Django 套件、数据库、网络副作用、第三方集成或任意项目的行为等价性。

[首轮工单](refactor-tickets-20261230T021315Z/)与[首轮 Django](refactor-django-20261230T021316Z/)对应 `fd0635c`，结果同为 9 / 9 和 14 / 14。试跑阶段发现 `_get_page` 与 `get_page` 生成名冲突，改为区分私有前缀。首轮后补充了特殊行分隔符、包根导入、多行签名、模块常量变更、循环初始化及探针失败保留的回归测试。修复后重新建立副本、独立测量。两轮复用同一批输入，不合并计算样本量。

[单元测试日志](check-ab47703/tests.txt)记录 110 项测试。[浏览器日志](check-ab47703/browser.txt)对应 [Playwright 脚本](../tests/browser.cjs)，覆盖控制流、确认记忆、图选择、预览和隔离副本创建。超时和异常退出保留测试使用模拟故障，与业务差分实测分开。

## 核对和复现

在仓库根目录执行以下命令。离线核验会校验文件清单和 SHA-256、用例指纹、干净版本标记并从记录重算汇总。不会再次执行项目。摘要用于发现文件变动，不能独立证明来源。

```sh
python -m benchmarks.refactor_run --verify evidence/refactor-tickets-20261230T021729Z
python -m benchmarks.refactor_run --verify evidence/refactor-django-20261230T021730Z
python -m benchmarks.refactor_run --verify evidence/refactor-tickets-20261230T021315Z
python -m benchmarks.refactor_run --verify evidence/refactor-django-20261230T021316Z
python -c "from benchmarks.verify import ROOT, check_files; check_files(ROOT/'evidence/check-ab47703')"
```

从干净检出重做时，先跑内置工单，再准备 [Django 5.2.9 发行包](https://pypi.org/project/Django/5.2.9/) 和依赖。下载需要联网，脚本直接读取本地 wheel。Django 包与源码树的固定指纹见 [scale_run.py](../benchmarks/scale_run.py)，依赖摘要见 [Django 清单](refactor-django-20261230T021730Z/manifest.json)。若要精确对应最终轮，请使用上述实现提交。

```sh
python -m benchmarks.refactor_run --project tickets
python -m pip download --no-deps --only-binary=:all: --dest .local Django==5.2.9
python -m pip download --no-deps --only-binary=:all: --dest .local/probe-deps asgiref==3.8.1 sqlparse==0.5.3 typing-extensions==4.12.2
python -m benchmarks.refactor_run --project django
```

探针只在固定公开来源的副本中执行，使用独立解释器、最小环境、禁用字节码写入、30 秒超时和限制部分外部操作的审计钩子。它没有操作系统级隔离，不能用于执行不可信项目。每次运行在 `benchmarks/runs/` 保留清单、原始结果、汇总、校验和。失败阶段会保留已完成的探针数据和错误类型。`.local/<运行名>/cache/sandboxes/` 保存实际副本和差异。仓库只收录检查过的结构数据、合成输入对应的结果、摘要及日志。
