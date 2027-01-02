# 构建与核对 Windows x64 便携包

目标机需要 Windows 10 或 11 x64、.NET Framework 4.8 和本机 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。包内有独立的 CPython，双击启动无需安装 Python。浏览器源码入口仍可跨平台运行。当前由本地构建产出 ZIP，仓库不包含可执行文件或密钥。

## 使用方式

完整解压后双击 `CodeAtlas.exe` 进入本地工作台。`CodeAtlas-Private.exe` 使用内存索引、独立的 WebView2 InPrivate 窗口，不读取普通会话的工程记录，不生成副本，不向外部模型发请求。普通可执行文件也接受 `--private`。敏感项目请先选模式再选目录。

有权限向外发送问题和候选资料时，可在本机自行配置密钥，单独运行 `.\CodeAtlas.exe --allow-models`。授权、预览和发送分开操作。即使设置了密钥，普通双击窗口也不会开启此能力。私密可执行文件始终关闭模型咨询。见[模式和限制](../docs/adr/0020-privacy.md)。

## 准备输入

在有 .NET Framework x64 编译器、Git 和 Python 3.10+ 的 Windows 构建机，从项目根执行。将以下两个原始文件放入 `.local/windows-inputs`。构建命令只读本地文件，校验 SHA-256 后解压。依赖元数据可查 [CPython 3.13.17 发行页](https://www.python.org/downloads/release/python-31317/) 和 [WebView2 NuGet 包](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.2903.40/)。

| 文件 | SHA-256 |
| --- | --- |
| [python-3.13.17-embed-amd64.zip](https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip) | `9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38` |
| [microsoft.web.webview2.1.0.2903.40.nupkg](https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.2903.40/microsoft.web.webview2.1.0.2903.40.nupkg) | `ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74` |

```powershell
python -m windows.build CodeAtlas-x64
Get-FileHash -Algorithm SHA256 -LiteralPath .local/releases/CodeAtlas-x64.zip
python -m windows.build CodeAtlas-x64 --verify .local/releases/CodeAtlas-x64/CodeAtlas
python -m windows.check .local/releases/CodeAtlas-x64.zip
```

每次构建使用新名称。应用文件来自当前提交的白名单，包内 `build.json` 记录来源。编译器时间戳和归档时间会随机器与构建时间变化，不能把两次构建的 ZIP 摘要相等当作验收条件。`SHA256SUMS` 只用于检查文件完整性，不能确认分发者身份。应用未做商业代码签名。请使用可信来源，完整解压后运行，保留相邻 DLL、runtime 和 atlas。

## 窗口与验证范围

- WinForms 通过 WebView2 将本地 `atlas/web` 挂在固定虚拟源。只接受两张应用页面的消息，拦截外部导航、弹窗和非应用资源。页面不能指定新的源目录，只允许原生目录选择器引入新路径。目录历史与图谱数据库在本机用户目录。参见 [WebView2 宿主安全建议](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security)。
- Windows 宿主只启动随包的 `runtime/python.exe`。进程以 `-I -B` 运行，模块路径由 `python313._pth` 限定，保留少量系统环境，输入输出走本地管道。桌面窗口不监听 HTTP 端口。源码运行命令使用固定项目的本机 HTTP 服务。
- `windows.check` 用新建的中文带空格目录，隐藏系统 Python 路径并使用独立状态目录。测试版宿主验证工单源码行、归档证据、拒绝伪造路径、真实对话框取消、项目切换和旧页面往返。成功选择目录的返回值由单独的测试入口提供。正式包不含该入口。随后启动 ZIP 自带的正式程序，核对它从磁盘恢复上次工程，发送关闭消息，再检查原文件和包内文件摘要。测试需可用的 Windows 图形会话。
- 应用不导入目标工程。打开一个项目会将解析过的源码、历史等写入本机缓存。客户端不提供主机级网络隔离或多租户边界。行为试验在独立的受信任公开样例副本中由研究脚本执行。

- `windows.check` 还会用正式私密程序检查首次启动没有创建工程缓存，并用独立的测试宿主核对 InPrivate 标志、切换目录、隐藏迁移入口和普通缓存完整性。这不代表系统级的“零痕迹”或“零网络数据”。见 [WebView2 隐私说明](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/data-privacy)。
- 隔离测试按需从 PowerShell 手动启动 `.\runtime\python.exe -I -B -X utf8 -m atlas.rehearsal`。需要本机已有 Docker 引擎、Linux 镜像和相应的测试依赖，基本的源码分析不需要这些条件。

[使用与限制](../docs/adr/0019-desktop.md) · [离线实验记录](../evidence/desktop.md)
