// Compiled only into a separate test executable, never copied to the application ZIP.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

namespace AtlasDesktop
{
    sealed partial class MainWindow
    {
        [DllImport("user32.dll")] static extern IntPtr GetLastActivePopup(IntPtr owner);
        [DllImport("user32.dll")] static extern bool PostMessage(IntPtr hwnd, int msg, IntPtr wp, IntPtr lp);
        string testFolder;
        readonly List<string> checks = new List<string>();
        string error = "";
        string stage = "initialize";
        string browser = "";
        readonly string folder = Path.GetFullPath(Path.Combine(AppDir, ".."));

        async Task WaitFor(string step, string expression)
        {
            stage = step;
            for (int tries = 0; tries < 80; ++tries)
            {
                if (await view.CoreWebView2.ExecuteScriptAsync("Boolean(" + expression + ")") == "true")
                {
                    checks.Add(step); return;
                }
                await Task.Delay(100);
            }
            string text = await view.CoreWebView2.ExecuteScriptAsync("document.body?.innerText?.slice(-200)");
            throw new TimeoutException(text);
        }

        async Task PressControl(string selector)
        {
            await view.CoreWebView2.ExecuteScriptAsync("document.querySelector('" + selector + "').dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}))");
        }

        void CheckPicker(FolderBrowserDialog dialog)
        {
            bool valid = memoryOnly
                ? dialog.Description.Contains("内存") && !dialog.Description.Contains("用户目录")
                : dialog.Description.Contains("用户目录");
            if (!valid) error = "Picker storage notice disagrees with active session";
            else checks.Add("picker-storage");
        }

        async partial void Smoke()
        {
            try
            {
                var web = view.CoreWebView2;
                browser = web.Environment.BrowserVersionString;
                await WaitFor("ticket", "document.querySelector('#sourceName')?.textContent==='review_ticket' && document.querySelectorAll('.fn').length===8");
                await WaitFor("packet", "document.querySelector('#evidenceMode')?.textContent.includes('5')");
                if (memoryOnly)
                {
                    if (!web.Profile.IsInPrivateModeEnabled || allowModels) throw new InvalidOperationException();
                    checks.Add("in-private");
                    await WaitFor("private-controls", "document.querySelector('#modeName').textContent==='私密只读' && document.querySelector('#tab-move').hidden && document.querySelector('#classic').hidden");
                    await PressControl("#privacyOpen");
                    await WaitFor("private-storage", "document.querySelector('#dialogBody').textContent.includes('内存') && !document.querySelector('#advicePreview')");
                    await PressControl("#closeDialog");
                    testFolder = Path.Combine(folder, "第二个 项目");
                    await PressControl("#projects");
                    await PressControl("#chooseFolder");
                    await WaitFor("private-project", "document.querySelector('#sourceName')?.textContent==='farewell'");
                    await PressControl("#projects");
                    await WaitFor("no-history", "!document.querySelector('#dialogBody .flat')");
                    Close();
                    return;
                }
                await PressControl("#privacyOpen");
                await WaitFor("default-offline", "document.querySelector('#dialogBody').textContent.includes('DEEPSEEK_API_KEY') && !document.querySelector('#advicePreview')");
                await PressControl("#closeDialog");
                await Task.Delay(200);
                using (var f = File.Create(Path.Combine(folder, "native.png")))
                    await web.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, f);
                await PressControl(".site[data-line=\"10\"]");
                await WaitFor("line10", "document.querySelector('#code .hit')?.textContent.includes('approve_ticket')");
                await web.ExecuteScriptAsync("chrome.webview.addEventListener('message',e=>{if(e.data.id==='deny')window.denied=e.data.ok===false;});chrome.webview.postMessage({action:'hostOpen',id:'deny',folder:'x'});");
                await WaitFor("forged-folder-blocked", "window.denied");
                if (Trusted("https://other.invalid/index.html",true) || Trusted("https://atlas.invalid:4200/index.html",true) ||
                    Trusted("file:///D:/other",true) || Trusted("https://atlas.invalid/desktop.js",true))
                    throw new InvalidOperationException();
                checks.Add("origin-policy");
                await PressControl("#projects");
                stage = "cancel-dialog";
                using (var timer = new Timer { Interval = 180 })
                {
                    bool sent = false;
                    timer.Tick += (s, e) => {
                        var popup = GetLastActivePopup(Handle);
                        if (popup != IntPtr.Zero && popup != Handle)
                        {
                            sent = true; PostMessage(popup, 0x10, IntPtr.Zero, IntPtr.Zero);
                        }
                    };
                    timer.Start();
                    await PressControl("#chooseFolder");
                    for (int n = 0; n < 90 && !sent; ++n) await Task.Delay(100);
                    timer.Stop();
                    if (!sent) throw new TimeoutException("No picker");
                }
                await WaitFor("picker-cancelled", "!document.querySelector('#dialogs').open && document.querySelector('#projectName').textContent==='tickets' && document.querySelector('#shade').hidden");
                await Task.Delay(250);
                testFolder = Path.Combine(folder, "第二个 项目");
                await PressControl("#projects");
                await PressControl("#chooseFolder");
                await WaitFor("switch", "document.querySelector('#sourceName')?.textContent==='farewell' && document.querySelector('#projectName').textContent==='第二个 项目'");
                await PressControl("#projects");
                await PressControl("#openSample");
                await WaitFor("sample", "document.querySelector('#sourceName')?.textContent==='review_ticket'");
                await PressControl("#classic");
                await WaitFor("classic", "document.querySelector('#project')?.textContent==='tickets' && document.querySelector('#evidence h3')");
                await PressControl("#backDesk");
                await WaitFor("return", "document.querySelector('#sourceName')?.textContent==='review_ticket'");
                await PressControl("#projects");
                await PressControl("#dialogBody .flat");
                await WaitFor("recent", "document.querySelector('#sourceName')?.textContent==='farewell'");
                await Task.Delay(400);
            }
            catch (Exception exc) { SmokeFailure(exc.GetType().Name + " " + exc.Message); }
            Close();
        }
        void SmokeFailure(string why) { error = stage + ": " + why; }

        partial void FinishSmoke()
        {
            var result = new { passed = checks, error = error, browser = browser,
                               childExited = started && child.HasExited, childExitCode = started && child.HasExited ? child.ExitCode : -1 };
            File.WriteAllText(Path.Combine(folder, memoryOnly ? "private.json" : "smoke.json"), json.Serialize(result));
        }
    }
}
