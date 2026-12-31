# 大型项目架构探索与业务解释 Implementation Plan

> 使用 executing-plans 逐项实现并独立审查。基线 `30c1608`，222 项单测通过。

面向开发者，从项目、模块、功能聚合到函数和调用行，在同一画布读图，确认业务判断后能用于工程上下文和隔离重构。参考[总体设计](../specs/2026-12-29-graph-engineering-design.md)与[校正规则](../../adr/0012-architecture-learning.md)。Python 标准库、SQLite、原生 HTML/SVG。保留既有接口。原项目只读，示范工程独立。默认本地推理，已有公开工单开关才提供外部模型。跨项目只手动分享。

复核重点为环和同名节点、跨页漏边、变化后的旧证据、回调推断和调用的区分、重排函数导致错误映射。

- [ ] 用 `tests/test_explorer.py` 先验证失败，再在 `atlas/explorer.py`、`atlas/workbench.py` 以 `/api/explore` 构建按焦点展开的分页邻域、层级目录、调用点与源码。验证跨页、环、过期视图。
- [ ] 用 `tests/test_reasoning.py` 先验证意图和代码行，再在 `atlas/reasoning.py` 结合对象、动作、代码和调用链重排，区分可核验事实和线索，提供本地业务解释。保留 Click 旧排名，作为已知题回归。
- [ ] 在 `atlas/context.py` 接入生效校正，过期、撤销或超预算跳过。`atlas/sync.py` 支持隔离包中由图调整实现顺序和原入口定位，保护代码和调用绑定，拒绝变更实现。覆盖回读、恢复、冻结及失效。
- [ ] `atlas/web/explorer.js` 与 `explorer.css` 接入客户端，支持缩放平移、目录、历史、问题、局部展开、联动源码和校正。`tests/browser.cjs` 覆盖真实路径。
- [ ] `benchmarks/explorer_run.py` 先工单后 Django 验证分层浏览、语义问题、记忆、双向重构和行为对照，封存原始观测、输入版本、校验及复算方法。运行 `python -m unittest discover`、浏览器检查、独立复查和图谱更新。
