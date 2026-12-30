# 插拔节点与工程级对照试验

正式运行顺序为工单、Django。每个项目使用同一份输入对比原始基线、隔离插入版和拔除恢复版。最终轮实现提交为 `878e694152614fefd810543335df84f2bafaad04`，环境 Windows、CPython 3.10.4，无外部模型调用。

| 样例 | 原项目规模与选区 | 插入后逐例一致 | 拔除后逐例一致 | 转发节点实测调用 | 各版本的项目测试 |
| --- | --- | ---: | ---: | ---: | --- |
| [工单原始记录](engineering-tickets-20261230T102923Z/raw.json) · [汇总](engineering-tickets-20261230T102923Z/summary.json) | 3 个文件，提取 8 个函数 | 33/33 | 33/33 | 4 | 6 通过 |
| [Django 原始记录](engineering-django-20261230T102926Z/raw.json) · [汇总](engineering-django-20261230T102926Z/summary.json) | 883 个 Python 文件，提取 4 个分页方法 | 88/88 | 88/88 | 47 | 61 通过，1 跳过 |

## 核对内容

- 工单选择 `review_ticket → approve_ticket`，沿用权限与批准条件。Django 选择 `Paginator.get_page → Paginator.page`，只在原调用点转发。两者都是各自函数的第 2 处调用。其他调用点保持原样。
- [工程试验](../benchmarks/engineering_run.py)从同一项目快照先生成未插入的功能包，再生成插入版和拔除版，分别保留在三个目录。实际业务运行使用第一目录的 `baseline`、第二及第三目录的 `candidate`。拔除版与初始功能包的文件树摘要逐字节一致，三个目录的基线与原项目指纹相同。包装器仍保留在功能包中。
- [对照探针](../benchmarks/refactor_probe.py)记录目标接口、原入口调用序列、语句路径、输出、异常和状态。转发帧另计，按用例对照原入口轨迹中的可达性。未插入和拔除后均为零。输入生成规则沿用[上轮测量](nodes.md)。计数仅覆盖探针输入，不包括套件内部调用。
- [项目测试](../benchmarks/suite_probe.py)单独在每个版本运行。工单原样例未自带套件，本次增加六项跨模块检查，包含权限、通过、拒绝、依赖替换和通知异常后的状态。Django 使用原版 `pagination.tests`、`utils_tests.test_inspect`、`utils_tests.test_functional`，包括内存 SQLite 的模型分页、子类和入参测试。`test_func_accepts_kwargs_deferred_annotations` 要求 Python 3.14 及以上，三版均跳过。复算核对测试标识清单、逐项状态、跳过白名单和退出结果。未运行整个 Django 套件。
- 工单报告的 `dynamic` 来自独立的整数子图示例。对 `[1,[2,3],4]` 展开四个叶子与两个汇合节点。分支 `0.1.0` 模拟超时，其余三个叶子完成。关闭再重开数据库，操作员仅重试失败分支。按输入次序完成内层和根汇合，根输入为 `[2,8,8]`，输出 18。校验计划、实例、事件顺序、逻辑执行键和已完成兄弟节点。一次恢复示范不能证明并发吞吐或生产容错能力。
- `lesson` 记录平台只读 Skill 的合成审批试验。仅在临时库启用并撤回，任务上下文召回条数为 0、1、0。用例预期和评测标签不作为 Skill 的学习材料。

首轮[工单](engineering-tickets-20261230T102637Z/)和[Django](engineering-django-20261230T102640Z/)来自 `7625012`。复查后增强了恢复证据和测试身份核验，修复已撤回经验继承、长历史和特殊换行等边界，重新生成副本再跑。两轮使用相同输入，不合并样本量。另存[143 项单元测试](check-878e694/tests.txt)与[浏览器记录](check-878e694/browser.txt)。

## 复算和复现

对照已归档数据，无需下载 Django 或重新执行目标。工作台“行为核验”可选取 `raw.json` 切换查看两种对照。完整核验请使用下列命令。

```sh
python -m benchmarks.engineering_run --verify evidence/engineering-tickets-20261230T102923Z
python -m benchmarks.engineering_run --verify evidence/engineering-django-20261230T102926Z
python -m benchmarks.engineering_run --verify evidence/engineering-tickets-20261230T102637Z
python -m benchmarks.engineering_run --verify evidence/engineering-django-20261230T102640Z
python -c "from benchmarks.verify import ROOT, check_files; check_files(ROOT/'evidence/check-878e694')"
```

从干净检出重新测量，先跑工单。Django 需要 [5.2.9 的 wheel 和同版源码分发包](https://pypi.org/project/Django/5.2.9/#files)及三项固定依赖。按下列命令准备即可，已经下载时跳过相应步骤。

```sh
python -m benchmarks.engineering_run --project tickets
python -m pip download --no-deps --only-binary=:all: --dest .local Django==5.2.9
python -m pip download --no-deps --no-binary=:all: --dest .local Django==5.2.9
python -m pip download --no-deps --only-binary=:all: --dest .local/probe-deps asgiref==3.8.1 sqlparse==0.5.3 typing-extensions==4.12.2
python -m benchmarks.engineering_run --project django
```

脚本校验分发包与依赖 SHA-256，只从源码包读取 7 个指定测试文件，原始代码来自固定 wheel。测试使用受限环境的独立 Python 解释器和超时机制。目录隔离和审计钩子不具备操作系统级沙箱的保证。禁止用此入口执行未知工程。结果保存在 `benchmarks/runs/`，实际副本与测试库在 `.local/<运行名>/`，不公开第三方源码。原始记录和校验和用于复算，不能凭有限观察证明所有路径等价。
