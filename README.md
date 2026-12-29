# Code Atlas · 代码图谱工作台

[English](README.en.md) · [总体设计 v1.2](docs/superpowers/specs/2026-12-29-graph-engineering-design.md) · [研究记录](evidence/README.md) · [参与开发](CONTRIBUTING.md)

从“工单审核流程”找到入口函数，沿调用图定位到源码行，再把准备调整的模块与调用关系导出为一份供人审查的方案。

![随仓库提供的工单样例，本机真实界面](docs/images/tickets.png)

<a id="quickstart"></a>
## 本地运行

需要 Git 和 Python 3.10+，应用仅使用标准库和本地静态文件。已实测 Windows 上的 CPython 3.10.4。

```sh
git clone https://github.com/CR4ZYJZ/code_rebuild.git
cd code_rebuild
python -m atlas
```

用浏览器打开终端打印的 [本机地址](http://127.0.0.1:8765)，用 Ctrl+C 停止。端口忙时加 `--port 0`。在本仓库目录执行以下命令可分析另一份获准读取的 Python 源码，路径指向导入根目录。

```sh
python -m atlas "/path/to/python-source" --port 0
```

- **查入口**　样例会自动查询“工单审核流程”。试试 `review_ticket`、`驳回工单` 和 `海洋气压预测`。图扩展会把前三个候选的两跳下游纳入排序。
- **看证据**　点击编号 2 的连线核对 `review.py` 第 10 行。第 12 行是驳回分支。选择 `read_roles`，点“以此为入口”，切换上游可回查权限链路。图最多显示 45 个节点和 300 处调用。
- **做核验**　写备注后点击“确认核验”或“标记疑问”。修改源码后点击“更新索引”。本函数或直接相邻的证据变化时提示复核。函数搬移按新身份处理，原记录可在核验历史中查阅。
- **拟方案**　在“重构草案”中点函数调整模块归属，或点连线选择本图内的第三个函数，点击“在此插入”。切换“预览草案”查看带绿色加号的拟新增关系。若原图已有相同调用，注意核对重复副作用。参数绑定、条件和业务等价性仍需人工判断。
- **带走证据**　工具栏导出当前显示的 Mermaid。草案面板导出的 Markdown 同时记录原图、拟议图、签名、条件、各函数前 30 处未解析调用、范围与回归清单。草案只保留在当前视图，请在关闭或切换前导出。

<details>
<summary>示例截图 · 如何识别可能引入的重复通知</summary>

把通知函数插到通过分支之前，会与原有通知形成重复调用。图中的绿色加号是待审查的变更，草案面板会提示检查副作用。这个例子专门用来展示风险，不建议将其应用到工单系统。

![在草案中插入节点并检查重复调用](docs/images/draft-preview.png)

</details>

## 从调用边检查契约

1. 在“源码核验”中展开“节点契约”，查看入参、默认值、返回类型、写入和异常依据。
2. 在“重构草案”中点通过分支的第 2 条边（第 10 行），选择 `actions.py::notify`。沿用原工单可以保留草案，留意已有的通知调用。
3. 将下游 `ticket` 改成“插入节点返回值”，就能看到 `None → Ticket` 冲突，插入按钮禁用。改回“原实参 · ticket”后再插入。
4. 展开“影响分析”，查看画布之外的关联调用、位置、写入和环路。导出的 Markdown 也会保留参数映射和待核验原因。

工单样例使用与源码快照绑定的声明。其他项目按可见注解及语法证据推断。语义、运行时分派与业务等价性仍需核验。[规则和边界](docs/adr/0002-contract-checks.md) · [工单测量和复算](evidence/contracts.md)

![把无返回值的函数绑定为下游工单时的冲突提示](docs/images/contract-check.png)

<a id="concepts"></a>
## 工作范围

当前是 P1 只读原型。语言适配默认保留 Python 里的限定名与文件布局。平台不导入或运行被分析项目，不生成或改写其业务代码，不改变其 Agent 的决策、记忆或审核路径。双向同步、执行编排和行为等价验证属于后续阶段。

| 概念 | 目前能核对的事实 |
| --- | --- |
| 工程图谱 Code Knowledge Graph | 函数以相对路径和限定名区分。调用边带位置、语法次序及部分条件，允许有环。 |
| 证据 Evidence | 支持常见导入、别名、同模块、闭包及部分方法调用。静态边是推断。多态、反射、条件定义、框架注入、装饰器或名称重绑定可能漏连或误连。 |
| 混合检索 Hybrid Search | 函数名、文档分词及[中英词表](atlas/concepts.txt)的稀疏概念余弦相似度。没有接入通用嵌入模型或对话模型。 |
| 行为保持重构 Behavior-Preserving Refactoring | 本阶段产出待核验草案。需另行验证返回值、异常、分支及副作用。 |
| 检查点 Checkpoint | 未来用于恢复运行实例，当前索引缓存只用于复用解析结果。 |

只分析本机可信目录，默认跳过隐藏路径、链接、常见构建与依赖目录。选定目录内的其他 `.py` 文件即使被 Git 忽略也可能进入索引。源码片段和核验记录明文保存在 `~/.cache/code_rebuild` 下的本机 SQLite 文件。可通过 `--cache` 指定源码树以外的私有位置。仅绑定 IPv4 回环地址，适用于可信的单人环境。请勿通过代理对外开放，分享导出前请自行审查内容。启动后一次连接一个项目，源文件改变后需要手动更新索引。

<a id="extensions"></a>
## 实现与验证

`atlas/parser.py` 提取符号和调用点，`atlas/index.py` 按文件指纹复用语法结果，有改变时全量重连边。`atlas/search.py` 提供三种检索模式。`atlas/workbench.py` 和 `atlas/web/` 实现本机查询、核验和草案。扩展入口与测试方法见[贡献说明](CONTRIBUTING.md)和[技术决策](docs/adr/0001-read-only.md)。

```sh
python -m unittest discover -v
python -m benchmarks.verify evidence/20261229T140912Z
python -m benchmarks.contract_run --verify evidence/contracts-20261229T172725Z
```

[试验档案](evidence/README.md)包含真实标准库、工单样例及合成负载，记录了漏检和已知局限。仓库已公开，代码和实验数据的许可条款尚未选定。
