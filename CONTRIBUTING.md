# 参与开发 · Contributing

请用自建的最小 Python 样例复现问题，写明预期、实际结果、平台与 Python 版本。不要提交真实客户源码、提示词、密钥、索引、人工备注或含本机路径的运行日志。报告请关联相关设计章节、ADR、测试命令与已知局限。公共许可仍待确定。

## 本地检查

在仓库根目录运行 `python -m unittest discover -v` 和 `python -m benchmarks.verify evidence/20261229T140912Z`。从干净工作区执行 `python -m benchmarks.run` 产生自己的一轮结果，先保留在默认忽略目录。新测量不要替换旧档案。详细口径见[研究记录](evidence/README.md)。

浏览器测试是独立可选项。用能加载 `playwright` 的 Node.js 环境执行 `node tests/browser.cjs`。默认使用 Playwright 的 Chromium，可通过环境变量 `BROWSER_PATH` 指向本机 Edge 或 Chromium，通过 `PYTHON` 指定 Python 解释器。脚本临时分配端口和缓存，结束即关闭测试服务。

## 扩展边界

1. 解析器以 `atlas.parser.extract(path, text)` 为当前 Python 参照。提交新语言适配之前，先用最小样例覆盖同名、别名、条件、环、损坏输入与动态调用。保留语法位置和无法解析的表达式。不要运行目标模块。
2. SQLite 缓存格式 v1 使用相对路径与限定名作为函数身份，重复定义含行号后缀。`calls` 中每项含表达式、符号、行号、语法次序和提取到的条件。没有可靠目标时符号可空。同一源码两处调用必须保留两项，不能按函数对去重。解析器内容和 Python 版本变化触发重解析。破坏兼容的持久化改动需提供版本和历史迁移说明。
3. 检索接口为 `search(index, query, mode, k)`。添加新策略需保留位置、分数和原因，报告代价及无匹配情况。产品不得读取评测标注。运行时和 Skill 尚无可执行插件入口，相关提案先说明权限、输入、输出、失效与测试边界，避免改变目标 Agent 原有行为。
4. 工作台只接受启动时确定的源目录。新增导出必须区分事实与提议。提交前用浏览器核对两类图并验证样例源码指纹。提交物需说明兼容性、已知例外和验证依据。

Use a minimal self-authored fixture and include expected and observed behavior, Python version, test command and scope. Keep private sources, caches and local logs out of commits. Keep new parsers static, preserve unresolved expressions and call sites, and keep ground truth outside the product. Run the commands above before submitting a change.
