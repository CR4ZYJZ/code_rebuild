# Code Atlas · 代码图谱工作台

[English](README.en.md) · [目标与进度](docs/roadmap.md) · [总体设计 v1.3](docs/superpowers/specs/2026-12-29-graph-engineering-design.md) · [研究记录](evidence/README.md) · [参与开发](CONTRIBUTING.md)

提问“工单审核流程”，沿权限判断、通过或驳回、记录与通知逐层展开，点行号核对源码。可以按共同写入、业务概念和调用关系选出跨文件的实现，先预览变更，再生成隔离副本供人工核验。原项目保持只读。

![Windows 桌面的工单审核流程，条件分支可展开到调用行](docs/images/desktop.png)

**首次分析陌生 Python 项目可以断网。** 解析器把函数和调用点存入本地 SQLite，客户端按模块或业务职责浏览。输入 `review_ticket → read_roles`，就能沿两跳调用核对权限读取。静态图保留未解析位置，不保证覆盖运行时分派。

[桌面使用指南](docs/adr/0019-desktop.md) · [离线、隐私、环境与模型授权](docs/adr/0020-privacy.md) · [首次打开与陌生项目评测](evidence/desktop.md)

<a id="quickstart"></a>
## 本地运行

**Windows x64 便携包** 需要 WebView2 Runtime 和 .NET Framework 4.8。按[构建指南](windows/README.md)生成 ZIP 并完整解压。双击 `CodeAtlas.exe` 打开工单，点左上角项目名选择本机目录。敏感工程请直接双击 `CodeAtlas-Private.exe`，只在内存里建图。仓库提供构建脚本，未提交二进制包。

**源码方式** 需要 Git 和 Python 3.10+。基础分析只使用标准库和本地静态文件。

```sh
git clone https://github.com/CR4ZYJZ/code_rebuild.git
cd code_rebuild
python -m atlas.desktop
```

使用终端打印的本机地址，按 Ctrl+C 停止。要直接分析获准读取的项目，使用 `python -m atlas.desktop "/path/to/python-source"`。私密模式追加 `--private`，不读取持久项目历史，关闭后丢弃内存索引和问答。日常模式会缓存可读源码，请保护本机缓存。两种模式都无需密钥。

点 **完整工作台** 可进入以下高级功能，也可以运行 `python -m atlas "/path/to/python-source" --port 0`。如需用自己的账号咨询候选入口，按[项目授权指南](docs/adr/0020-privacy.md)单独启用。

### 用工单试一次审查

1. 在 **项目全景与知识库** 点击 **载入证据**，选择仓库中的 [tickets.json](evidence/deep-20270102T013300Z/tickets.json)。查看“工单审核流程”的模型检索词、源码描述与审核入口。
2. 打开 **分支对照 → 对照运行轨迹**，选择 [tickets-trace.json](evidence/replay-20270102T013304Z/tickets-trace.json)。也可以在仓库根目录运行 `python -B -m benchmarks.capture_tickets`，在 `.local` 生成新的轨迹。
3. 确认业务组后在画布分包。回读并确认人工编辑，再分配职责，点 **继承副本再分包**。检查移动清单，再生成子副本。

以上回放无需模型密钥。支持的改动、保留父版本的方式与限制见[操作手册](docs/adr/0018-evidence.md)。[四项目实测与原始数据](evidence/replay.md) · [市场与研究问题](docs/research-direction.md)

### 从业务问题到隔离分包

在 **项目全景与知识库** 输入“工单审核流程”，默认的 **混合检索** 会列出命中词、函数描述、调用依据与源码行。可以在 **分支对照** 导入[实测数据](evidence/hybrid-20270101T125646Z/raw.json)，查看哪些用例走到了每条路径。

确认业务组后，在 **业务聚焦 → 编辑画布** 选中函数并 **分配选区**。保存草稿后预览职责包、确认生成隔离副本，再回读副本的代码差异。原工程保持只读。**架构演化** 可以在两次索引后分别记录和比较函数与调用变化。

[操作与限制](docs/adr/0017-hybrid.md) · [三项目对照与 Matplotlib 中英文盲测](evidence/hybrid.md)

### 多路径对照与架构编辑

在 **项目全景与知识库** 查找“工单审核流程”，点 **分支对照**，比较权限不足、通过、驳回三条候选路径。每一步可定位源码。将审核入口 **设为起点**，点 **业务聚焦** 并选择 `set_status`，可以比较到同一目标的两条调用链。

点 **编辑画布**，框选、移动、组合或拆分节点。草稿保存在当前工程，函数选区可以 **带入业务校正** 供人工确认。原项目保持只读。平台 Agent 在预算内保留条件与调用点，并复用未变的推理结果。[操作与限制](docs/adr/0016-branches.md) · [工单、Django 和 pandas 实测](evidence/branches.md)

![分支对照与源码定位](docs/images/branches.png)

### 业务聚焦与精准检索

在 **项目全景与知识库** 查找“工单审核流程”。点 **设为起点** 和 **业务聚焦**，再点 `set_status`。可以只看路径、切换上下游、调整跳数，或返回全景继续查找。左侧可切换 **混合检索**、**精选** 和 **全部匹配**。在架构检查中保存判断后，相关依赖变化会触发复核。

![工单入口、审核分支、权限依赖与状态写入](docs/images/focus.png)

[聚焦、反馈与分包核验](docs/adr/0015-focus.md) · [开发集逐题对照与实测记录](evidence/focus.md)

### 项目全景与知识库

打开 **项目全景与知识库**，查找“工单审核流程”。在右栏点 **设为起点**，再选 `set_status`。画布会展开经过的模块和函数，点击高亮连线可核对调用处的源码。左栏可切换业务职责和项目模块，**架构检查** 提供待核验的循环、依赖集中和相同实现线索。

![从审核入口沿两跳调用定位到状态写入](docs/images/panorama.png)

已确认的业务组支持 **按职责分包**，在隔离副本预览和核验跨包调用。[操作与限制](docs/adr/0014-panorama.md) · [工单与 Django 实测，含失败轮](evidence/panorama.md)

### 从项目架构找到实现

打开 **架构探索**，从模块逐层进入功能和函数，或输入“工单审核流程”点击 **分析路径**。沿调用线查看真实行号，点 **展开多跳图** 对照通过和驳回两条路径。点节点核对源码，切换到 **校正业务组** 保存判断。重构 Agent 可以显式沿用已确认的入口和成员，副本同步支持按调用层级整理函数定义。

![架构探索与源码联动](docs/images/explorer.png)

[操作说明与限制](docs/adr/0013-explorer.md) · [工单、Django 实测与 Click、Rich 回归](evidence/explorer.md)

### 校正一条业务流程

进入 **业务理解与校正**，输入“工单审核流程”。查看候选入口、分支和写入证据。点选函数可改变选区，填写业务名称和依据，核对前后分组再确认。之后可直接按新名称提问。更新索引时，证据变化的校正转入待复核。查看 **分组关系图** 可以追查跨组调用。

![业务分组、函数证据与校正选区](docs/images/mind.png)

已确认分组可以预览隔离提取。生成后，在 **副本同步** 查看业务清单和调用边，重新读取手工编辑，再由图生成新副本。该路径仅接受实现语法树保持一致的编辑。跨项目只通过手动导出的名称模板传递用语。[操作规则与边界](docs/adr/0012-architecture-learning.md) · [行为核验与 Click 首次检索结果](evidence/learning.md)

### 从整张图看项目

打开 **项目业务架构图**。从模块展开功能组和函数，或者切换 **业务归属** 找到跨文件的实现。点左侧“工单审核流程”，选择 `set_status`，展开 **归属依据**。通过与驳回都能修改状态，两处调用来自同一审核入口。点右侧调用证据跳回源码。

![工单项目从审核入口追踪到权限、分支、写入和通知](docs/images/map.png)

架构图保留递归、共享函数、未连接函数和未解析调用。当前页可导出 Mermaid，完整图可导出 JSON。所有候选业务边界都需要人工核对。[判定规则](docs/adr/0011-system-map.md) · [Django 结构核验与 Rich 中文盲测](evidence/system.md)

### 从问题发现业务边界

1. 打开 **从问题发现业务边界**，输入“工单审核流程”，点击 **发现边界**。无需指定入口函数。跨语言检索结合中英文词组、文档、代码和静态调用，展示函数、行号、条件、其他调用方与未解析调用。也可在检索下拉框单独选择 **跨语言检索**。
2. 核对候选范围，点击 **预览隔离方案**。确认后只创建独立副本。Django 示例问题为“分页获取指定页面，页码超出范围时怎么办”。
3. 在 **行为核验** 打开[协作实测报告](evidence/system-20261231T012126Z/raw.json)，切换项目或选择“冻结依赖 · 重新规划”。对照四个本地角色的交接、首轮受阻原因、缩小后的范围及逐例结果。自动执行只由固定公开样例的独立脚本提供，网页不会运行任意项目测试。

![从工单问题查看业务边界和隔离提取方案](docs/images/boundary.png)

[边界与重规划规则](docs/adr/0010-discovery-cycle.md) · [真实结果、失败记录与复算命令](evidence/cycle.md)

### 重构 Agent 与共享核验

1. 搜索“工单审核流程”，选中 `review_ticket`，打开 **重构 Agent**。本地模式只提取当前函数。启动时加 `--online-tickets` 并显式选择 DeepSeek，才会按自然语言目标规划提取范围。联网仅适用于未改动的公开工单样例，输入内容会发给服务商。
2. 核对调用点、保留的依赖、建议和差异。点 **确认生成隔离副本**，打开候选图继续核对。网页不执行目标代码。打开 **行为核验**，加载[真实模型轮记录](evidence/lab-20261230T131751Z/raw.json)可切换工单和 Django。
3. **工程 Skill** 中已启用的经验可从 **共享核验** 发布通用核验规则。其他本机项目使用同一工程记忆目录，选中函数后逐条决定是否采纳。原项目的代码和笔记不会随规则共享。

![工单提取的本地调用图与候选补丁](docs/images/agent.png)

### 运行独立报价图与递归编辑器

从仓库根目录另开终端运行 `python -m examples.dispatch_demo.studio`，打开[报价示范](http://127.0.0.1:8767/)。新建实例，点击汇总后的加号插入优惠，点击配送节点可替换或移除。运行时可观察按商品展开的分支，模拟超时并恢复，切换角色完成人工复核。默认使用本地 `quote.sqlite`。演示角色用于验证权限与审计流程，未接入身份认证。

![商品分支汇合、优惠、配送与人工复核](docs/images/studio.png)

同一服务的[递归子图](http://127.0.0.1:8767/tree)支持拖动嵌套分支、修改节点、折叠、单步运行、失败重试与事件回放。编辑的是独立整数演示，运行中的计划保持固定。

![独立递归编辑器和事件回放](docs/images/tree.png)

[设计边界](docs/adr/0009-agent-and-transfer.md) · [真实实验与留出集结果](evidence/lab.md) · [独立示范说明](examples/dispatch_demo/README.md)

### 从业务问题到源码

默认离线。样例会自动查询“工单审核流程”。点击权限校验旁的 **＋**，再展开 `read_roles`，可沿页内路径返回。点图上的行号可检查调用语句，点回答中的引用可定位不同文件的证据。功能组可展开查看成员，联网结果还支持按实体反查关联函数。业务图可导出当前层的 Mermaid。

<details>
<summary>查看从审核入口进入角色读取函数的界面</summary>

![逐层展开到 read_roles](docs/images/role-flow.png)

</details>

要使用模型，在运行进程中设置 `DEEPSEEK_API_KEY` 和百炼北京的 `DASHSCOPE_API_KEY`，执行 `python -m atlas --online-tickets`。只接受内置工单的原始源码快照。未缓存的业务问答会将公开样例材料和提交的问题发送给 DeepSeek 与百炼，可能计费，请勿输入敏感信息。不要将密钥保存在仓库中。启动后会自动查询一次示例问题。

可试问“谁有资格审批这张票据？”或“审核结果存到了哪个发件箱？”。模型状态显示在线、缓存或异常。无模型时按静态证据分组并展示源码摘要。复杂控制块和模型理解仍需人工核验。[实现与范围](docs/adr/0004-semantic-flows.md) · [工单实测和未命中记录](evidence/flows.md)

### 分层浏览、路径推理与跨会话任务

- **项目结构**　从左栏展开模块、功能组和函数，按名称过滤。点击函数进入流程图，再点源码行。更新索引后可看到本地投影的重建、复用和删除数量。
- **路径推理**　在工单流程图上展开“路径推理”，选择“抛出异常”，点击结果可高亮无权限分支。按第 8 行成立、第 9 行不成立可查看驳回后的记录与通知。
- **任务上下文**　将 `access.py::read_roles` 设为优先关联函数，选 500 字符预算，检查调用位置、证据和省略数。填写交接备注并保存检查点。重开同一项目并使用相同缓存可以恢复。源码或契约变化后需重新取证。

![无权限路径与对应源码](docs/images/conditional-path.png)

<details>
<summary>查看任务上下文与两跳调用链</summary>

![角色读取与上下文预算](docs/images/task-context.png)

</details>

[增量与检查点机制](docs/adr/0005-incremental-context.md) · [Django 5.2.9 实测、错误案例与复算](evidence/scale.md)

### 从工单流程生成隔离副本

1. 选中 `review_ticket`，打开 **控制流细图**。分别检查通过、驳回、无权限三条候选路径。点击步骤跳回源码，或导出 Mermaid。循环、异常处理和清理分支会单独展示，展开量受限。
2. 在 **工程记忆** 记录“审核完成后保留通知顺序”等决策。保存为候选后还要确认，才能进入本地任务上下文。确认“冻结迁移”会拦截该节点的拆分。可查历史、修订、归档。更新索引后，源码快照变化会使原记忆待复核，已经确认的冻结继续生效。
3. 打开 **跨模块与沙箱**，选“写入 ticket.status”查看涉及的函数，或全选 8 个函数。输入 `ticket_review`，点击 **预览拆分差异**。也可载入仅含移动到同一功能模块的草案。插入、替换、拔除仍仅用于方案评审。
4. 检查依赖和差异后点 **生成隔离副本**。在页面给出的新目录中对照 `baseline/`、`candidate/`、`change.diff`、`manifest.json`。工单实现集中到 `candidate/_atlas_ticket_review/handler.py`，同目录的 `node.json` 描述接口、依赖和调用。原函数保留入口。工作台不会执行副本或写回项目。

![跨模块选择、依赖映射与工单拆分预览](docs/images/sandbox.png)

默认在缓存下的 `engineering/` 保存平台记忆。用 `--memory-root` 指定独立的私有目录，可在重建索引后继续使用。缓存下的 `sandboxes/` 为每次操作保存两套已索引的 Python 文件，需自行管理空间。副本不含非 Python 资源、环境和版本库。请按敏感源码保管。

### 在图和代码之间同步

点击 **打开候选图**，或从左侧 **副本同步** 重新打开。选中函数查看下游调用、参数和实现。试着用编辑器给副本的 `handler.py` 中一个返回表达式加一对括号。点 **重新读取副本**，核对变化后确认。输入新模块名，预览后生成子副本，检查人工编辑是否保留。旧副本不会被覆盖。仅支持已登记的函数体和功能包级改名，接口漂移或版本冲突会拦截操作。

![检查候选图并预览新功能包](docs/images/sync.png)

### 选边插拔与工程核验

1. 在 **副本同步** 选工单入口 `review_ticket`，点第二处调用 `approve_ticket` 旁边的 **插入**。检查原判断、参数对应关系和代码差异，点击 **生成新副本**。转发节点保留原有目标、入参和返回。只影响这一处调用。
2. 在新版本中点击 **拔除**，预览后再生成副本。带有转发节点的实现处于锁定状态，全部拔除后可继续手改。基于原项目的任意业务插拔仍保留为评审草案。
3. 打开 **工程 Skill**，查看平台从操作中总结的候选步骤与参数正反检查。人工启用后，相关任务上下文可复用该版本。可拒绝、撤回或恢复。Skill 只提供本项目内的核验建议。
4. 点击 **行为核验**，选择[工单原始报告](evidence/engineering-tickets-20261230T102923Z/raw.json)或[Django 原始报告](evidence/engineering-django-20261230T102926Z/raw.json)。切换插入后和拔除后，逐例查看输入、预期、调用、语句路径、状态和异常。完整性检查和重跑见[工程试验](evidence/engineering.md)。

![工单批准调用点的转发预览与参数绑定](docs/images/links.png)

<details>
<summary>查看逐例结果</summary>

![工单三版本对照与项目测试结果](docs/images/engineering-report.png)

</details>

另可在仓库根目录运行 `python -m examples.dispatch_demo demo.sqlite`，观察独立整数流程的人工等待、日志插拔、故障重试与断点继续。运行 `python -m examples.dispatch_demo.fanout fanout.sqlite` 查看递归任务、并行分支、故障隔离与有序汇合。两个演示都不接管目标项目的业务流程。

[插拔、Skill 与子图](docs/adr/0008-graph-operations.md) · [功能包与双向同步协议](docs/adr/0007-node-sync.md) · [独立调度示范](examples/dispatch_demo/README.md) · [隔离边界](docs/adr/0006-isolated-refactoring.md)

### 调用图与重构草案

- **查入口**　试试“发件箱”“团队”和 `review_ticket`。图扩展会把前三个候选的两跳上下游纳入排序，显示代表路径和调用行。
- **看证据**　切换到“调用图”，点击编号 2 的连线核对 `review.py` 第 10 行。第 12 行是驳回分支。选择 `read_roles`，点“以此为入口”，切换上游可回查权限链路。调用图最多显示 45 个节点和 300 处调用。
- **做核验**　写备注后点击“确认核验”或“标记疑问”。修改源码后点击“更新索引”。本函数或直接相邻的证据变化时提示复核。函数搬移按新身份处理，原记录可在核验历史中查阅。
- **拟方案**　在“重构草案”中点函数调整模块归属，或点连线选择本图内的第三个函数，点击“在此插入”。切换“预览草案”查看带绿色加号的拟新增关系。若原图已有相同调用，注意核对重复副作用。参数绑定、条件和业务等价性仍需人工判断。
- **带走证据**　工具栏导出当前显示的 Mermaid。草案面板导出的 Markdown 同时记录原图、拟议图、签名、条件、各函数前 30 处未解析调用、范围与回归清单。关闭或切换前可在“草案版本”保存。

## 尝试替换、拔除和恢复

1. 打开“契约中心”查询函数和修订。可以补充缺失类型及职责，或为登记的记录类型添加单字段适配器。登记变化会使旧草案只能对比。
2. 在“重构草案”点第 2 条边，选“替换节点”，选择 `actions.py::set_status`。缺少 `status` 时应用被阻止。选择 `ticket.status` 适配器，从 `ticket` 取值，绑定到 `status`，即可预览待核验的紫色适配器。**沿用当前状态不能保证工单被设为通过**，该示例用于演示风险。
3. 撤销后试“拔除与重连”。通过分支会保留原条件，并转接到写入 `approved` 的调用。权限检查返回值被条件使用，直接拔除会被阻止。默认只处理所选位置，可显式切换到全部已解析调用方逐处检查。
4. 在“草案版本”保存命名版本，比较两次修改，或从旧版本恢复后另存。全部操作仅影响本地草案。详见[规则和限制](docs/adr/0003-registry-and-drafts.md)与[复现实验](evidence/registry.md)。

![字段适配器的草案预览](docs/images/adapter-node.png)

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

工作台以静态方式读取 Python 项目，不导入或运行目标代码，不调整目标 Agent 的决策、记忆或审核路径。仅在显式确认后向独立目录写入候选代码。命令行对照试验仅执行固定指纹的公开样例及其重构副本。运行实例编排只在独立示范工程提供。

| 概念 | 目前能核对的事实 |
| --- | --- |
| 工程图谱 Code Knowledge Graph | 函数以相对路径和限定名区分。调用边带位置、语法次序及部分条件，允许有环。 |
| 证据 Evidence | 支持常见导入、别名、同模块、闭包及部分方法调用。静态边是推断。多态、反射、条件定义、框架注入、装饰器或名称重绑定可能漏连或误连。 |
| 混合检索 Hybrid Search | 函数名、文档、人工职责、函数体标识符和短字面量，结合[中英词表](atlas/concepts.txt)的稀疏概念余弦相似度。公开工单可选择 DeepSeek 语义提取与问答、百炼 1024 维向量召回。 |
| 行为保持重构 Behavior-Preserving Refactoring | 有限制地提取普通函数和方法，保留原入口与签名。额外栈帧、反射和导入时机可能影响行为，仍需按项目复测。 |
| 检查点 Checkpoint | 支持平台工程任务的保存、复核和恢复。独立调度器以 SQLite 保存串行演示的实例、断点和审计事件。 |

只分析本机可信目录，默认跳过隐藏路径、链接、常见构建与依赖目录。选定目录内的其他 `.py` 文件即使被 Git 忽略也可能进入索引。源码片段和核验记录明文保存在 `~/.cache/code_rebuild` 下的本机 SQLite 文件。可通过 `--cache` 指定源码树以外的私有位置。仅绑定 IPv4 回环地址，适用于可信的单人环境。请勿通过代理对外开放，分享导出前请自行审查内容。启动后一次连接一个项目，源文件改变后需要手动更新索引。

<a id="extensions"></a>
## 实现与验证

`atlas/parser.py` 提取符号和调用点。`atlas/index.py` 与 `atlas/units.py` 按文件指纹、定义名及反向引用增量更新函数投影和边。`atlas/search.py` 查询倒排表，`atlas/context.py` 负责路径与任务证据。`atlas/workbench.py` 和 `atlas/web/` 实现本机查询、核验和草案。扩展入口与测试方法见[贡献说明](CONTRIBUTING.md)和[技术决策](docs/adr/0001-read-only.md)。

```sh
python -m unittest discover -v
python -m benchmarks.verify evidence/20261229T140912Z
python -m benchmarks.contract_run --verify evidence/contracts-20261229T172725Z
python -m benchmarks.flow_run --verify evidence/flow-20261230T013333Z
python -m benchmarks.scale_run --verify evidence/scale-django-20261230T015341Z
python -m benchmarks.refactor_run --verify evidence/refactor-tickets-20261230T021729Z
python -m benchmarks.refactor_run --verify evidence/refactor-django-20261230T021730Z
python -m benchmarks.node_run --verify evidence/nodes-tickets-20261230T074342Z
python -m benchmarks.node_run --verify evidence/nodes-django-20261230T074343Z
python -m benchmarks.engineering_run --verify evidence/engineering-tickets-20261230T102923Z
python -m benchmarks.engineering_run --verify evidence/engineering-django-20261230T102926Z
```

[试验档案](evidence/README.md)包含真实标准库、工单样例及合成负载，记录了漏检和已知局限。仓库已公开，代码和实验数据的许可条款尚未选定。
