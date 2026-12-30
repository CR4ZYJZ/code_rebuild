# 工单与 Django 增量索引试验

这是一组开发验证。先用本仓库工单，再用 [Django 5.2.9 官方发布](https://www.djangoproject.com/weblog/2025/dec/02/security-releases/)的 [PyPI 发布包](https://pypi.org/project/Django/5.2.9/#files)。仅读取 wheel 内 `django/` 下的 Python 代码，未安装或执行目标软件。未覆盖 Django 仓库中的开发测试、文档或其他发布包。仓库不分发 Django 源码或向量。

## 证据与版本

| 阶段 | 原始数据 | 汇总 | 输入和环境 |
|---|---|---|---|
| [初版](https://github.com/CR4ZYJZ/code_rebuild/commit/c8a1458356139d782b427942cf2a8b23f21674ef)工单 | [逐题和索引记录](scale-tickets-20261230T014857Z/raw.json) | [汇总](scale-tickets-20261230T014857Z/summary.json) | [清单](scale-tickets-20261230T014857Z/manifest.json) |
| 初版 Django | [逐题和索引记录](scale-django-20261230T014910Z/raw.json) | [汇总](scale-django-20261230T014910Z/summary.json) | [清单](scale-django-20261230T014910Z/manifest.json) |
| [修复版](https://github.com/CR4ZYJZ/code_rebuild/commit/42685f10e6f82e426a2d6473b0e1fda9f3ababce)离线工单 | [逐题和索引记录](scale-tickets-20261230T015341Z/raw.json) | [汇总](scale-tickets-20261230T015341Z/summary.json) | [清单](scale-tickets-20261230T015341Z/manifest.json) |
| 修复版离线 Django | [逐题和索引记录](scale-django-20261230T015341Z/raw.json) | [汇总](scale-django-20261230T015341Z/summary.json) | [清单](scale-django-20261230T015341Z/manifest.json) |

[86 项单测](check-42685f1/tests.txt)与 [Edge 浏览器交互](check-42685f1/browser.txt)均通过。[固定用例](../benchmarks/scale_cases.json)在第一次运行前与基准代码一同提交。问题及目标由开发者参考源码选取，包含函数名线索。检索与模型提示不读取预设答案。修复版针对初测中发现的问题改过算法，再用同一组问题复测。两轮不能算作独立样本或作为论文泛化结论。

## 规模与增量

| 阶段 | 首次建库 | 无变化刷新 | 重开数据库 | 单文件增量 | 变更后独立重建 |
|---|---:|---:|---:|---:|---:|
| 工单初测 | 27.58 ms | 2.12 ms | 3.84 ms | 22.54 ms | 14.52 ms |
| 工单复测 | 24.59 ms | 1.94 ms | 2.07 ms | 23.00 ms | 14.48 ms |
| Django 初测 | 25.374 s | 0.447 s | 0.489 s | 0.739 s | 17.164 s |
| Django 复测 | 21.138 s | 0.427 s | 0.428 s | 0.444 s | 17.260 s |

同一台 Windows 机器，CPython 3.10.4，计时覆盖 `Index.refresh`，不含网络问答、压缩包提取、UI 和建库前的数据库初始化。各阶段单次计时，未控制磁盘缓存、其他进程或模型服务负载。

- 工单 3 个文件、8 个函数、8 个调用点。仅在临时副本给 `notify` 定义改名。快照离开样例专用契约配置，8 个函数的本地语义投影都要重建。小样例的增量比重新建库更慢。
- Django 883 个 Python 文件、9,122 个函数、6,067 个已链接调用点、547 个有函数的模块、2,359 个模块内功能组。没有解析警告。功能组标签是导航线索，未做业务领域正确性标注。
- 在独立临时副本中仅改名 `django/core/paginator.py::Page.end_index` 的定义，保留调用方。一次刷新重解析 1 个文件，替换 1 个函数记录，复用 9,121 个，重新检查 23 个相关调用者或定义 ID（含旧 ID）。这不等于 9,121 个远端向量缓存命中。
- 两个项目的增量库与同一变更副本的独立冷建库，文件快照、调用边、反向引用、函数投影及检索倒排表的行数和规范排序后的摘要均一致。另有单测验证截断图邻居顺序。重开会话可恢复原任务，修改后检查点标为过期。Django 分页任务在 1500 字符预算下使用 1427 个字符，包含入口、两跳调用链及相关证据。

## 检索、模型和路径

两轮工单入口均为 3/3，指定调用路径 2/2。初测只对“工单审核流程”发出模型请求，另外两题利用已有职责和文档向量缓存。Django 指定调用路径两轮均为 4/4，按预设函数对的每个调用行检查。路径测量独立于问答入口排名。

| Django 问题 | 初测联网首选 | 修复后离线首选 |
|---|---|---|
| send_mail 如何获取连接 | 同名的 PasswordResetForm.send_mail | send_mail |
| 分页越界处理 | Paginator.get_page | Paginator.get_page |
| redirect 如何决定地址 | redirect | redirect |
| get object or 404 查不到对象 | 无返回入口 | get_object_or_404 |

初测首选入口本地和联网均命中 2/4。模型只能看到首选入口的有限邻域。首题答到了另一个同名方法，第二题模型响应未通过结构或引用检查，降级后仍可定位分页函数。第三题返回带引用的解释，第四题模型返回无匹配。可展示的模型回答共 2 条，不能视为两条正确业务回答。清单中 `django_requests` 为 16，含 1 次返回数据未通过校验的请求。汇总 `live` 为 15，统计可用响应，包含合法的无匹配结果。DeepSeek 报告 10,654 tokens，百炼报告 998 tokens。每题最多提交 6 个函数，本轮分别为 4、6、4、1 个。未提交完整工程、任务备注或私有文件。

复测改进了限定名、短语与单个动词的排序。离线首选命中 4/4，未再向模型请求答案。回放相等仅对照候选 ID 与已接受的模型答案。失败响应不缓存，回放时可能显示离线状态。仍缺少独立留出题集、人工双标、完整语义准确率、大规模向量覆盖和重复计时。

## 复算

检查原始数据、文件摘要并复算已保存的指标不需要联网或下载 Django。

```sh
python -m benchmarks.scale_run --verify evidence/scale-tickets-20261230T014857Z
python -m benchmarks.scale_run --verify evidence/scale-django-20261230T014910Z
python -m benchmarks.scale_run --verify evidence/scale-tickets-20261230T015341Z
python -m benchmarks.scale_run --verify evidence/scale-django-20261230T015341Z
```

独立重跑须使用干净提交。先执行 `python -m benchmarks.scale_run`。下载 PyPI 的 `django-5.2.9-py3-none-any.whl` 至忽略目录 `.local`，再执行 `python -m benchmarks.scale_run --wheel .local/django-5.2.9-py3-none-any.whl`。脚本验证发布包 SHA-256 为 `3a4ea88a70370557ab1930b332fd2887a9f48654261cdffda663fef5976bb00a`。默认离线，输出保存在 `benchmarks/runs`，不会覆盖同名档案。校验摘要不能证明上游服务内部推理或源码所有行为的正确性。

`--online` 是单独的收费试验开关，只可在授权范围内使用。Django 的问题集和发布包按固定指纹限定。修复版在当前工作区的忽略目录持久化请求计数，发出前占用额度，网络失败也计数。初版的 16 次已计入本工作区的 20 次限额。不同工作区之间不共享这个计数器。非本次选取的开源版本和私有项目均不在试验范围内。
