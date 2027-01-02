using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace AtlasDesktop
{
    static class Program
    {
        [STAThread]
        static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
#if PRIVATE
            Application.Run(new MainWindow(false, true));
#else
            bool privateSession = Array.IndexOf(args, "--private") >= 0;
            Application.Run(new MainWindow(args.Length == 1 && args[0] == "--allow-models", privateSession));
#endif
        }
    }

    sealed partial class MainWindow : Form
    {
        const string Origin = "https://atlas.invalid";
        static readonly string AppDir = AppDomain.CurrentDomain.BaseDirectory;
        static readonly string Store = Path.Combine(
            Environment.GetEnvironmentVariable("LOCALAPPDATA") ??
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CodeAtlas");
        readonly WebView2 view = new WebView2();
        readonly Process child = new Process();
        readonly SemaphoreSlim writer = new SemaphoreSlim(1, 1);
        readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 16777216, RecursionLimit = 100 };
        StreamWriter input;
        bool closing;
        bool started;
        bool selecting;

        readonly bool allowModels;
        readonly bool memoryOnly;
        readonly Dictionary<string,string> credentials = new Dictionary<string,string>();

        public MainWindow(bool enableModels, bool privateSession)
        {
            memoryOnly = privateSession;
            allowModels = enableModels && !privateSession;
            // Only the opted-in Python worker should inherit provider credentials.
            foreach (string key in new [] { "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY" })
            {
                string value = allowModels ? Environment.GetEnvironmentVariable(key) : null;
                if (!String.IsNullOrWhiteSpace(value)) credentials[key] = value;
                Environment.SetEnvironmentVariable(key, null, EnvironmentVariableTarget.Process);
            }
            Text = "Code Atlas · 图谱桌面";
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(900, 600);
            Size area = Screen.PrimaryScreen.WorkingArea.Size;
            using (Graphics desktop = Graphics.FromHwnd(IntPtr.Zero))
            {
                double scale = desktop.DpiX / 96.0;
                ClientSize = new Size(Math.Min((int)(1480 * scale), area.Width - 50),
                    Math.Min((int)(910 * scale), area.Height - 90));
                if (area.Width < 1320 * scale || area.Height < 840 * scale)
                    WindowState = FormWindowState.Maximized;
            }
            BackColor = Color.White;
            view.Dock = DockStyle.Fill;
            Controls.Add(view);
            Shown += Start;
        }

        static bool Trusted(string url, bool page)
        {
            Uri uri;
            if (!Uri.TryCreate(url, UriKind.Absolute, out uri) || uri.Scheme != "https" ||
                uri.Host != "atlas.invalid" || !uri.IsDefaultPort || uri.UserInfo != "" || uri.Query != "")
                return false;
            string path = uri.AbsolutePath;
            return path == "/desktop.html" || path == "/index.html" ||
                (!page && Regex.IsMatch(path, @"^/[a-zA-Z0-9_-]+\.(css|js)$"));
        }

        async void Start(object sender, EventArgs args)
        {
            try
            {
                string web = Path.Combine(AppDir, "atlas", "web");
                if (!File.Exists(Path.Combine(web, "desktop.html")))
                    throw new FileNotFoundException();
                var options = new CoreWebView2EnvironmentOptions(
                    "--disable-background-networking --disable-sync --disable-component-update --no-first-run");
                var profile = Path.Combine(Store, memoryOnly ? "PrivateView" : "WebView");
                var env = await CoreWebView2Environment.CreateAsync(null, profile, options);
                if (closing) return;
                if (memoryOnly)
                {
                    var control = env.CreateCoreWebView2ControllerOptions();
                    control.IsInPrivateModeEnabled = true;
                    await view.EnsureCoreWebView2Async(env, control);
                }
                else await view.EnsureCoreWebView2Async(env);
                if (closing) return;
                CoreWebView2 core = view.CoreWebView2;
                if (memoryOnly && !core.Profile.IsInPrivateModeEnabled)
                    throw new InvalidOperationException("Private profile unavailable");
                core.Settings.AreHostObjectsAllowed = false;
                core.Settings.AreDevToolsEnabled = false;
                core.Settings.AreDefaultContextMenusEnabled = false;
                core.Settings.IsStatusBarEnabled = false;
                core.Settings.IsWebMessageEnabled = true;
                core.Settings.IsPasswordAutosaveEnabled = false;
                core.Settings.IsGeneralAutofillEnabled = false;
                core.SetVirtualHostNameToFolderMapping("atlas.invalid", web, CoreWebView2HostResourceAccessKind.DenyCors);
                core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
                core.WebResourceRequested += (s, e) => {
                    if (!Trusted(e.Request.Uri, false) || e.Request.Method != "GET")
                        e.Response = env.CreateWebResourceResponse(null, 403, "Offline", "Content-Type: text/plain");
                };
                core.NavigationStarting += (s, e) => { e.Cancel = !Trusted(e.Uri, true); };
                core.NewWindowRequested += (s, e) => { e.Handled = true; };
                core.PermissionRequested += (s, e) => { e.State = CoreWebView2PermissionState.Deny; };
                core.WebMessageReceived += Receive;
                core.ProcessFailed += (s, e) => {
                    if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited ||
                        e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited)
                        Fail("图谱窗口意外退出，请重新打开客户端。");
                };
                core.DocumentTitleChanged += (s, e) => { Text = core.DocumentTitle; };
                StartEngine();
                core.Navigate(Origin + "/desktop.html");
                Smoke();
            }
            catch (WebView2RuntimeNotFoundException)
            {
                Fail("未找到 Microsoft Edge WebView2 Runtime。请安装运行时后再启动。");
            }
            catch (Exception err)
            {
                Fail("无法启动，请确认已完整解压且本机 WebView2 和 .NET Framework 可用。\n" + err.GetType().Name);
            }
        }

        void StartEngine()
        {
            var info = new ProcessStartInfo {
                FileName = Path.Combine(AppDir, "runtime", "python.exe"),
                Arguments = "-I -B -u -X utf8 -m atlas.desktop --pipe" +
                    (memoryOnly ? " --private" : allowModels ? " --allow-models" : ""),
                WorkingDirectory = AppDir,
                UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
            };
            info.EnvironmentVariables.Clear();
            foreach (string key in new [] { "SYSTEMROOT", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "TEMP", "TMP" })
            {
                string value = Environment.GetEnvironmentVariable(key);
                if (!String.IsNullOrEmpty(value)) info.EnvironmentVariables[key] = value;
            }
            info.EnvironmentVariables["PATH"] = Environment.SystemDirectory;
            foreach (var item in credentials) info.EnvironmentVariables[item.Key] = item.Value;
            credentials.Clear();
            child.StartInfo = info;
            child.EnableRaisingEvents = true;
            child.OutputDataReceived += (s, e) => {
                if (e.Data != null) Post(() => view.CoreWebView2.PostWebMessageAsJson(e.Data));
            };
            child.Exited += (s, e) => Post(() => Fail("本地分析进程已停止，请检查便携包文件与本机缓存权限。"));
            child.Start();
            started = true;
            input = new StreamWriter(child.StandardInput.BaseStream, new UTF8Encoding(false)) { AutoFlush = true };
            child.BeginOutputReadLine();
            child.BeginErrorReadLine();
        }

        void Post(Action action)
        {
            if (closing || !IsHandleCreated) return;
            try { BeginInvoke(new Action(() => { if (!closing) action(); })); }
            catch (InvalidOperationException) { }
        }

        string PickFolder()
        {
            using (var dialog = new FolderBrowserDialog {
                Description = memoryOnly
                    ? "选择本地 Python 项目。私密只读，项目索引仅保存在内存中。"
                    : "选择本地 Python 项目。目录只读，索引保存在用户目录。",
                ShowNewFolderButton = false, RootFolder = Environment.SpecialFolder.Desktop
            })
            {
#if SMOKE
                if (testFolder != null)
                {
                    CheckPicker(dialog);
                    return testFolder;
                }
#endif
                return dialog.ShowDialog(this) == DialogResult.OK ? dialog.SelectedPath : null;
            }
        }

        async void Receive(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            if (closing || !Trusted(e.Source, true) || !Trusted(view.CoreWebView2.Source, true)) return;
            string id = "";
            try
            {
                string raw = e.WebMessageAsJson;
                if (raw.Length > json.MaxJsonLength) return;
                var msg = json.Deserialize<Dictionary<string, object>>(raw);
                if (msg == null || !msg.ContainsKey("id") || !msg.ContainsKey("action")) return;
                id = msg["id"] as string;
                string action = msg["action"] as string;
                if (id == null || !Regex.IsMatch(id, @"^[a-zA-Z0-9_-]{1,80}$")) return;
                if (action == "pick" && !selecting)
                {
                    selecting = true;
                    string folder;
                    // Open modal UI outside WebView2's message callback.
                    await Task.Yield();
                    if (closing) return;
                    try { folder = PickFolder(); }
                    finally { selecting = false; }
                    if (folder == null)
                    {
                        view.CoreWebView2.PostWebMessageAsJson(json.Serialize(new { id = id, ok = true, result = (string)null }));
                        return;
                    }
                    msg["action"] = "hostOpen";
                    msg["folder"] = folder;
                }
                else if (action != "workspace" && action != "recent" && action != "forget" &&
                         action != "sample" && action != "api" && action != "cancel")
                    throw new ArgumentException();
                else if (msg.ContainsKey("folder") || msg.ContainsKey("path"))
                    throw new ArgumentException();
                string request = json.Serialize(msg);
                await writer.WaitAsync();
                try { if (!closing) await input.WriteLineAsync(request); }
                finally { writer.Release(); }
            }
            catch (Exception)
            {
                if (!closing && !String.IsNullOrEmpty(id))
                    view.CoreWebView2.PostWebMessageAsJson(json.Serialize(new { id = id, ok = false, error = "请求被拒绝或工作区不可用。" }));
            }
        }

        void Fail(string why)
        {
            if (closing) return;
#if SMOKE
            SmokeFailure(why);
#else
            MessageBox.Show(this, why, "Code Atlas", MessageBoxButtons.OK, MessageBoxIcon.Error);
#endif
            Close();
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            closing = true;
            if (started)
            {
                try
                {
                    if (input != null) input.Close();
                    if (!child.WaitForExit(2500)) { child.Kill(); child.WaitForExit(1500); }
                }
                catch (InvalidOperationException) { }
                catch (IOException) { }
            }
            FinishSmoke();
            child.Dispose();
            view.Dispose();
            base.OnFormClosing(e);
        }

        partial void Smoke();
        partial void FinishSmoke();
    }
}
