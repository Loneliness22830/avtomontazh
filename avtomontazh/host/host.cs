// Автомонтаж — власне вікно програми (Avtomontazh.exe).
//
// Що воно робить:
//  • тримає вікно (вбудований у Windows компонент WebView2, без браузера) і значок біля годинника;
//  • запускає двигун програми (Python з цієї ж папки: runtime\python.exe або venv\Scripts\python.exe) без чорних вікон;
//  • закрили хрестиком — вікно звільняє пам'ять, а програма лишається біля годинника; відкрили знову — вікно створюється заново;
//  • показує діалоги Windows (папка з піснями, файли), повноекранне відео, підказки «Відео готове».
// Програму можна оновлювати заміною .py і ui\index.html — перезбирати exe потрібно лише коли змінився цей файл.
//
// Компілюється вбудованим у Windows компілятором .NET Framework (C# 5), тож без новіших конструкцій мови.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("Автомонтаж")]
[assembly: AssemblyProduct("Автомонтаж")]
[assembly: AssemblyDescription("Автомонтаж")]
[assembly: AssemblyVersion("74.0.0.0")]
[assembly: AssemblyFileVersion("74.0.0.0")]

static class Native
{
    [DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr h, int attr, ref int val, int size);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool AllowSetForegroundWindow(int pid);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr CreateJobObject(IntPtr a, string name);
    [DllImport("kernel32.dll")] public static extern bool SetInformationJobObject(IntPtr job, int cls, IntPtr info, uint len);
    [DllImport("kernel32.dll")] public static extern bool AssignProcessToJobObject(IntPtr job, IntPtr proc);
    [DllImport("kernel32.dll")] public static extern bool SetProcessWorkingSetSize(IntPtr proc, IntPtr min, IntPtr max);

    [StructLayout(LayoutKind.Sequential)]
    struct BASIC { public long a, b; public uint LimitFlags; public UIntPtr c, d; public uint e; public UIntPtr f; public uint g, h; }
    [StructLayout(LayoutKind.Sequential)]
    struct IO { public ulong a, b, c, d, e, f; }
    [StructLayout(LayoutKind.Sequential)]
    struct EXT { public BASIC Basic; public IO Io; public UIntPtr a, b, c, d; }

    // Усі процеси програми закриваються разом з нею — навіть якщо її завершили через «Диспетчер завдань».
    public static IntPtr KillOnCloseJob()
    {
        try
        {
            IntPtr job = CreateJobObject(IntPtr.Zero, null);
            EXT x = new EXT();
            x.Basic.LimitFlags = 0x2000 | 0x0800;             // KILL_ON_JOB_CLOSE | BREAKAWAY_OK
            int n = Marshal.SizeOf(typeof(EXT));
            IntPtr p = Marshal.AllocHGlobal(n);
            Marshal.StructureToPtr(x, p, false);
            SetInformationJobObject(job, 9, p, (uint)n);
            Marshal.FreeHGlobal(p);
            return job;
        }
        catch { return IntPtr.Zero; }
    }

    public static void TrimMemory()
    {
        try { GC.Collect(); GC.WaitForPendingFinalizers(); SetProcessWorkingSetSize(Process.GetCurrentProcess().Handle, (IntPtr)(-1), (IntPtr)(-1)); }
        catch { }
    }
}

static class Http
{
    public static string Send(string url, string method, string body, int timeoutMs)
    {
        HttpWebRequest r = (HttpWebRequest)WebRequest.Create(url);
        r.Method = method; r.Timeout = timeoutMs; r.ReadWriteTimeout = timeoutMs; r.Proxy = null; r.KeepAlive = false;
        if (method == "POST")
        {
            byte[] b = Encoding.UTF8.GetBytes(body ?? "{}");
            r.ContentType = "application/json"; r.ContentLength = b.Length;
            using (Stream s = r.GetRequestStream()) s.Write(b, 0, b.Length);
        }
        using (HttpWebResponse resp = (HttpWebResponse)r.GetResponse())
        using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8)) return sr.ReadToEnd();
    }
}

static class Program
{
    public const string Title = "Автомонтаж";

    // Перевірка після встановлення: 0 — усе є, 10 — немає компонента WebView2, 20 — немає бібліотек вікна.
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    static int Check()
    {
        try { return string.IsNullOrEmpty(CoreWebView2Environment.GetAvailableBrowserVersionString()) ? 10 : 0; }
        catch (WebView2RuntimeNotFoundException) { return 10; }
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool tray = Array.IndexOf(args, "--tray") >= 0;
        string dir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (Array.IndexOf(args, "--uninstall") >= 0) return Uninstall.Run(dir);
        if (Array.IndexOf(args, "--check") >= 0) { try { return Check(); } catch { return 20; } }

        // Одна копія програми: другий запуск лише показує вікно першої.
        bool first;
        Mutex one = new Mutex(true, "Local\\AvtomontazhWindow", out first);
        EventWaitHandle show = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\AvtomontazhShow");
        if (!first)
        {
            if (tray) return 0;
            try { Native.AllowSetForegroundWindow(-1); } catch { }
            show.Set();
            try { first = one.WaitOne(3000); }                 // перша саме закривається — тоді стартуємо замість неї
            catch (AbandonedMutexException) { first = true; }
            if (!first) return 0;
            show.Reset();
        }
        ServicePointManager.DefaultConnectionLimit = 8;
        ServicePointManager.Expect100Continue = false;
        App app = new App(dir, tray, show);
        Application.ThreadException += delegate(object s, ThreadExceptionEventArgs e) { app.Log("Помилка вікна: " + e.Exception); };
        Application.Run(app);
        try { one.ReleaseMutex(); } catch { }
        GC.KeepAlive(one);
        return app.ExitCode;
    }
}

// ============================================================== двигун (Python) ==
class Engine
{
    readonly string dir, data;
    readonly IntPtr job = Native.KillOnCloseJob();
    readonly StringBuilder early = new StringBuilder();
    Process p;
    public string Url;

    public Engine(string dir, string data) { this.dir = dir; this.data = data; }

    public static string FindPython(string dir)
    {
        string a = Path.Combine(dir, "runtime", "python.exe"), b = Path.Combine(dir, "venv", "Scripts", "python.exe");
        return File.Exists(a) ? a : File.Exists(b) ? b : null;
    }

    public bool Alive { get { try { return p != null && !p.HasExited; } catch { return false; } } }

    // Запускає двигун і чекає, поки він буде готовий. null — усе гаразд, інакше текст помилки.
    public string Start()
    {
        Url = null;
        string py = FindPython(dir), app = Path.Combine(dir, "app.py");
        if (py == null) return "Не знайдено двигун програми (папка runtime). Збери програму ще раз файлом «Зібрати програму.bat».";
        if (!File.Exists(app)) return "Не знайдено файл app.py. Avtomontazh.exe має лежати в папці програми поруч з ним.";
        string ready = Path.Combine(data, "host_port.txt"), errFile = Path.Combine(data, "start_error.txt");
        try { File.Delete(ready); } catch { }
        try { File.Delete(errFile); } catch { }
        lock (early) early.Length = 0;
        ProcessStartInfo psi = new ProcessStartInfo(py);
        psi.Arguments = "-X utf8 \"" + app + "\"";
        psi.WorkingDirectory = dir;
        psi.UseShellExecute = false;
        psi.CreateNoWindow = true;
        psi.RedirectStandardError = true;                      // лише для помилок до того, як програма відкриє журнал
        psi.RedirectStandardInput = true;
        psi.RedirectStandardOutput = true;                     // щоб двигун завжди мав справні потоки, звідки б не запустили програму
        psi.StandardErrorEncoding = Encoding.UTF8;
        psi.EnvironmentVariables["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1";
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        psi.EnvironmentVariables["AVT_LOG_FILE"] = Path.Combine(data, "log.txt");
        psi.EnvironmentVariables["AVT_HOST"] = "1";
        psi.EnvironmentVariables["AVT_HOST_PID"] = Process.GetCurrentProcess().Id.ToString();
        psi.EnvironmentVariables["AVT_READY_FILE"] = ready;
        try
        {
            p = Process.Start(psi);
            try { if (job != IntPtr.Zero) Native.AssignProcessToJobObject(job, p.Handle); } catch { }
            p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) lock (early) { if (early.Length < 20000) early.AppendLine(e.Data); } };
            p.BeginErrorReadLine();
            p.OutputDataReceived += delegate { };
            p.BeginOutputReadLine();
        }
        catch (Exception e) { return "Не вдалось запустити двигун програми:\n" + e.Message; }
        Stopwatch t = Stopwatch.StartNew();
        while (t.Elapsed.TotalSeconds < 90)
        {
            try
            {
                if (File.Exists(ready))
                {
                    int port;
                    if (int.TryParse(File.ReadAllText(ready).Trim(), out port)) { Url = "http://127.0.0.1:" + port + "/"; return null; }
                }
            }
            catch (IOException) { }
            if (!Alive) return Error(errFile);
            Thread.Sleep(40);
        }
        return "Двигун програми не відповідає вже півтори хвилини.\nЖурнал: " + Path.Combine(data, "log.txt");
    }

    string Error(string errFile)
    {
        string err = "";
        Thread.Sleep(300);
        try { if (File.Exists(errFile)) err = File.ReadAllText(errFile, Encoding.UTF8).Trim(); } catch { }
        if (err.Length == 0) lock (early) err = early.ToString().Trim();
        if (err.Length == 0) err = "(текст помилки порожній — подивись log.txt у папці " + data + ")";
        return err;
    }

    public string LastError() { lock (early) return early.ToString().Trim(); }

    public string Post(string path, string body, int timeoutMs) { return Http.Send(Url.TrimEnd('/') + path, "POST", body, timeoutMs); }

    // Просимо закритись самому (зберегти, прибрати тимчасове); не встиг — закриваємо.
    public void Stop(bool ask)
    {
        try { if (ask && Alive && Url != null) Post("/api/quit", "{}", 3000); } catch { }
        try { if (p != null && !p.WaitForExit(6000)) KillTree(); } catch { }
        Url = null;
    }

    void KillTree()
    {
        try
        {
            ProcessStartInfo k = new ProcessStartInfo("taskkill", "/T /F /PID " + p.Id);
            k.CreateNoWindow = true; k.UseShellExecute = false;
            Process.Start(k).WaitForExit(4000);
        }
        catch { }
        try { if (!p.HasExited) p.Kill(); } catch { }
    }
}

// ============================================================== програма: значок, вікно, зв'язок з двигуном ==
class App : ApplicationContext
{
    public readonly string Dir, Data;
    public readonly Engine Eng;
    public Icon Ico;
    public int ExitCode;
    public bool Quitting;
    public Color Back = Color.FromArgb(20, 29, 63), Cap = Color.FromArgb(24, 39, 79);
    public bool Dark = true, Own;
    readonly Control ui = new Control();
    readonly NotifyIcon ni = new NotifyIcon();
    readonly JavaScriptSerializer js = new JavaScriptSerializer();
    MainWindow win;
    volatile bool edge, busy, restarting;
    string error;

    public App(string dir, bool tray, EventWaitHandle show)
    {
        Dir = dir;
        Data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Avtomontazh");
        Directory.CreateDirectory(Data);
        Eng = new Engine(dir, Data);
        IntPtr h = ui.Handle;                                   // щоб працював виклик з інших потоків
        try { Ico = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        try { string f = Path.Combine(dir, "icon.ico"); if (File.Exists(f)) Ico = new Icon(f); } catch { }
        if (Ico == null) Ico = SystemIcons.Application;
        ReadTheme();
        ContextMenuStrip m = new ContextMenuStrip();
        ToolStripItem o = m.Items.Add("Відкрити Автомонтаж");
        o.Font = new Font(o.Font, FontStyle.Bold);
        o.Click += delegate { ShowWindow(); };
        m.Items.Add(new ToolStripSeparator());
        AddTrayAction(m, "Пісні", "songs");
        AddTrayAction(m, "Пакетно", "batch");
        AddTrayAction(m, "Готові ролики", "ready");
        AddTrayAction(m, "Налаштування", "settings");
        m.Items.Add(new ToolStripSeparator());
        AddTrayAction(m, "Пауза після поточного ролика", "pause");
        AddTrayAction(m, "Продовжити пакет", "resume");
        AddTrayAction(m, "Відкрити папку роликів", "folder");
        m.Items.Add(new ToolStripSeparator());
        m.Items.Add("Закрити програму").Click += delegate { Quit(true, true); };
        ni.Icon = Ico; ni.Text = Program.Title; ni.ContextMenuStrip = m; ni.Visible = true;
        ni.MouseClick += delegate(object s, MouseEventArgs e) { if (e.Button == MouseButtons.Left) ShowWindow(); };
        ni.BalloonTipClicked += delegate { ShowWindow(); };
        if (!tray) ShowWindow();
        Run(delegate { while (!Quitting) { if (show.WaitOne(1000)) Ui(ShowWindow); } });
        Run(EngineLoop);
    }

    void AddTrayAction(ContextMenuStrip menu, string title, string action)
    {
        ToolStripItem item = menu.Items.Add(title);
        menu.Opening += delegate { item.Enabled = Eng.Url != null && !restarting && !Quitting; };
        item.Click += delegate {
            if (Quitting || Eng.Url == null || restarting) return;
            Run(delegate {
                try { Eng.Post("/api/tray/action", "{\"action\":\"" + action + "\"}", 5000); }
                catch (Exception e) { Log("Дія трею: " + e.Message); }
            });
        };
    }

    static void Run(ThreadStart f) { Thread t = new Thread(f); t.IsBackground = true; t.Start(); }
    public void Ui(MethodInvoker f) { try { ui.BeginInvoke(f); } catch (InvalidOperationException) { } }

    public void Log(string s)
    {
        try { File.AppendAllText(Path.Combine(Data, "window_log.txt"), DateTime.Now.ToString("dd.MM HH:mm:ss ") + s + "\r\n", Encoding.UTF8); } catch { }
    }

    // ---- двигун: запуск, перезапуск, вказівки
    void EngineLoop()
    {
        while (!Quitting)
        {
            error = Eng.Start();
            if (Quitting) { Eng.Stop(true); return; }
            if (error != null) { string e = error; Ui(delegate { StartFailed(e); }); return; }
            restarting = false;
            Ui(delegate { if (win != null) win.Go(Eng.Url); });
            string reason = Listen();
            if (reason == "quit") { Ui(delegate { Quit(false, false); }); return; }
            if (reason == "restart")
            {
                restarting = true;
                Ui(delegate { if (win != null) win.Splash("Перезапускаю…"); });
                Eng.Stop(true);
                continue;
            }
            if (Quitting) return;
            // двигун зник сам — пропонуємо запустити знову
            string why = Eng.LastError();
            Log("Двигун зупинився. " + why);
            bool again = false;
            ManualResetEvent done = new ManualResetEvent(false);
            Ui(delegate
            {
                ShowWindow();
                again = MessageBox.Show(win, "Програма несподівано зупинилась." + (why.Length > 0 ? "\n\n" + Tail(why, 900) : "") + "\n\nЗапустити її знову?",
                                        Program.Title, MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes;
                done.Set();
            });
            done.WaitOne();
            if (!again) { Ui(delegate { Quit(false, false); }); return; }
            Ui(delegate { if (win != null) win.Splash("Запускаю…"); });
        }
    }

    // Питаємо двигун, чи є щось для вікна. Повертає, чому перестали: quit, restart або "" (двигун зник).
    string Listen()
    {
        int bad = 0;
        while (!Quitting)
        {
            try
            {
                string body = "{\"window\":" + (win != null ? "true" : "false") + ",\"edge\":" + (edge ? "true" : "false") + ",\"busy\":" + (busy ? "true" : "false") + "}";
                Dictionary<string, object> r = js.Deserialize<Dictionary<string, object>>(Eng.Post("/api/host", body, 40000));
                bad = 0;
                if (r.ContainsKey("busy") && (bool)r["busy"] != busy)
                {
                    busy = !busy;
                    Ui(delegate { ni.Text = busy ? "Автомонтаж — створюю відео…" : Program.Title; });
                }
                if (r.ContainsKey("balloon")) { string b = (string)r["balloon"]; Ui(delegate { ni.ShowBalloonTip(5000, Program.Title, b, ToolTipIcon.Info); }); }
                if (r.ContainsKey("show")) Ui(ShowWindow);
                if (r.ContainsKey("ask")) { Dictionary<string, object> a = (Dictionary<string, object>)r["ask"]; Ui(delegate { Ask(a); }); }
                if (r.ContainsKey("restart")) return "restart";
                if (r.ContainsKey("quit")) return "quit";
            }
            catch (Exception e)
            {
                if (!Eng.Alive) return "";
                if (++bad == 10) Log("Двигун не відповідає: " + e.Message);
                Thread.Sleep(500);
            }
        }
        return "quit";
    }

    void StartFailed(string err)
    {
        Log("Не запустилось: " + err);
        try { Clipboard.SetText(err); } catch { }
        MessageBox.Show(win, "Програма не запустилась.\n\n" + Tail(err, 1500) + "\n\nТекст помилки вже скопійовано — встав його в чат (Ctrl+V).",
                        Program.Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
        ExitCode = 1;
        Quit(false, false);
    }

    static string Tail(string s, int n) { return s.Length > n ? "…" + s.Substring(s.Length - n) : s; }

    // ---- вікно
    public void ShowWindow()
    {
        if (Quitting) return;
        if (edge && win == null) { try { Eng.Post("/api/show", "{}", 5000); } catch { } return; }
        if (win == null)
        {
            win = new MainWindow(this);
            win.Show();
            Tell(true);
            if (Eng.Url != null && !restarting) win.Go(Eng.Url); else win.Splash(restarting ? "Перезапускаю…" : "Запускаю…");
        }
        if (win.WindowState == FormWindowState.Minimized) win.WindowState = win.LastState;
        win.Activate();
        try { Native.SetForegroundWindow(win.Handle); } catch { }
    }

    // Вікно закрили хрестиком: воно зникає повністю разом зі своєю пам'яттю, програма лишається біля годинника.
    public void WindowClosed()
    {
        win = null;
        Tell(false);
        System.Windows.Forms.Timer t = new System.Windows.Forms.Timer();
        t.Interval = 1500;
        t.Tick += delegate { t.Stop(); t.Dispose(); if (win == null) Native.TrimMemory(); };
        t.Start();
    }

    void Tell(bool open)
    {
        if (Eng.Url == null) return;
        Run(delegate { try { Eng.Post("/api/host/state", "{\"window\":" + (open ? "true" : "false") + "}", 5000); } catch { } });
    }

    // Немає WebView2: працюємо, як раніше, у вікні Edge.
    public void UseEdge(string why)
    {
        Log("WebView2 недоступний: " + why);
        edge = true;
        if (win != null) { MainWindow w = win; win = null; w.Dispose(); }
        DialogResult r = MessageBox.Show("Щоб програма мала власне вікно, потрібен компонент Windows «WebView2». На цьому комп'ютері його немає.\n\n" +
            "«Так» — завантажити маленький безкоштовний установник з сайту Microsoft. Після встановлення запусти програму знову.\n" +
            "«Ні» — поки що працювати у вікні Edge.", Program.Title, MessageBoxButtons.YesNo, MessageBoxIcon.Information);
        if (r == DialogResult.Yes) OpenOutside("https://go.microsoft.com/fwlink/p/?LinkId=2124703");
        Run(delegate { for (int i = 0; i < 100 && Eng.Url == null; i++) Thread.Sleep(200); Thread.Sleep(600); try { Eng.Post("/api/show", "{}", 5000); } catch { } });
    }

    public static void OpenOutside(string url)
    {
        if (!url.StartsWith("http://", StringComparison.OrdinalIgnoreCase) && !url.StartsWith("https://", StringComparison.OrdinalIgnoreCase)) return;
        try { ProcessStartInfo p = new ProcessStartInfo(url); p.UseShellExecute = true; Process.Start(p); } catch { }
    }

    // ---- діалоги Windows
    void Ask(Dictionary<string, object> a)
    {
        string kind = Str(a, "kind"), path = "";
        try
        {
            if (win != null) win.Activate();
            if (kind == "folder")
            {
                using (FolderBrowserDialog d = new FolderBrowserDialog())
                {
                    d.Description = Str(a, "title"); d.ShowNewFolderButton = false;
                    try { d.SelectedPath = Str(a, "start"); } catch { }
                    if (d.ShowDialog(win) == DialogResult.OK) path = d.SelectedPath;
                }
            }
            else
            {
                using (OpenFileDialog d = new OpenFileDialog())
                {
                    d.Title = Str(a, "title"); d.Filter = Str(a, "filter"); d.RestoreDirectory = true;
                    if (d.ShowDialog(win) == DialogResult.OK) path = d.FileName;
                }
            }
        }
        catch (Exception e) { Log("Діалог: " + e.Message); }
        Dictionary<string, object> o = new Dictionary<string, object>();
        o["id"] = a["id"]; o["path"] = path;
        string body = js.Serialize(o);
        Run(delegate { try { Eng.Post("/api/host/answer", body, 5000); } catch (Exception e) { Log("Відповідь діалогу: " + e.Message); } });
    }

    static string Str(Dictionary<string, object> a, string k) { object v; return a.TryGetValue(k, out v) && v != null ? v.ToString() : ""; }

    // ---- тема (колір рамки й заставки)
    void ReadTheme()
    {
        try { string[] p = File.ReadAllText(Path.Combine(Data, "window_theme.txt")).Trim().Split(':'); if (p.Length == 2) SetTheme(p[0], p[1], false); } catch { }
    }

    public void SetTheme(string name, string cap, bool save)
    {
        try
        {
            Dark = name != "light";
            Cap = ColorTranslator.FromHtml(cap);
            // заставка — в кольорі вибраного стилю; для «Нічного неба» і «Світанку» — як була
            Own = cap != "#18274f" && cap != "#91b5ed";
            Back = Own ? Cap : Dark ? Color.FromArgb(20, 29, 63) : Color.FromArgb(237, 242, 255);
            if (save) File.WriteAllText(Path.Combine(Data, "window_theme.txt"), name + ":" + cap);
            if (win != null) win.Paint2();
        }
        catch { }
    }

    // ---- вихід
    // ask — питати, якщо відео ще створюється; tell — попросити двигун закритись (він сам міг це почати)
    public void Quit(bool ask, bool tell)
    {
        if (Quitting) return;
        if (ask && busy && MessageBox.Show(win, "Відео ще створюється — воно не збережеться. Закрити?", Program.Title,
                                           MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
        Quitting = true;
        ni.Visible = false;
        if (win != null) { MainWindow w = win; win = null; w.SavePlace(); w.Dispose(); }
        Eng.Stop(tell);
        ni.Dispose();
        ExitThread();
    }
}

// ============================================================== заставка, поки програма запускається ==
// Лежить поверх вікна: сторінка під нею вже видима для системи (схований компонент нічого не малює) і з'являється готовою.
class SplashPanel : Panel
{
    readonly App app;
    readonly Image logo;
    readonly System.Windows.Forms.Timer anim = new System.Windows.Forms.Timer();
    int tick;
    float k = 1;
    string text = "Запускаю…";

    public SplashPanel(App a)
    {
        app = a;
        Dock = DockStyle.Fill;
        SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.UserPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        try { logo = Image.FromFile(Path.Combine(a.Dir, "ui", "icon.png")); } catch { }
        anim.Interval = 80;
        anim.Tick += delegate { tick++; Invalidate(Bar()); };
    }

    public void Say(string t) { text = t; tick = 0; Visible = true; BringToFront(); anim.Start(); Invalidate(); }
    public void Done() { anim.Stop(); Visible = false; }

    int P(float v) { return (int)Math.Round(v * k); }
    Rectangle Bar() { return new Rectangle(ClientSize.Width / 2 - P(110), ClientSize.Height / 2 + P(76), P(220), P(4)); }

    protected override void OnPaint(PaintEventArgs e)
    {
        Graphics g = e.Graphics;
        k = g.DpiX / 96f;
        g.Clear(app.Back);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        int cx = ClientSize.Width / 2, cy = ClientSize.Height / 2;
        if (logo != null) { g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.DrawImage(logo, new Rectangle(cx - P(36), cy - P(104), P(72), P(72))); }
        Color main = app.Dark ? Color.FromArgb(242, 245, 255) : Color.FromArgb(23, 32, 74), dim = app.Dark ? Color.FromArgb(150, 165, 210) : Color.FromArgb(96, 110, 160);
        if (app.Own) { main = app.Dark ? Color.FromArgb(247, 243, 238) : Color.FromArgb(28, 24, 40); dim = Color.FromArgb(170, main); }
        using (StringFormat f = new StringFormat())
        using (Font f1 = new Font("Segoe UI Semibold", 20f))
        using (Font f2 = new Font("Segoe UI", 10.5f))
        using (Brush b1 = new SolidBrush(main))
        using (Brush b2 = new SolidBrush(dim))
        {
            f.Alignment = StringAlignment.Center;
            g.DrawString(Program.Title, f1, b1, new PointF(cx, cy - P(18)), f);
            g.DrawString(text, f2, b2, new PointF(cx, cy + P(32)), f);
        }
        Rectangle r = Bar();
        using (Brush t = new SolidBrush(app.Own ? Color.FromArgb(40, main) : Color.FromArgb(46, 130, 150, 230))) g.FillRectangle(t, r);
        int w = P(70), x = (tick * P(9)) % (r.Width + w) - w, x0 = Math.Max(0, x), x1 = Math.Min(r.Width, x + w);
        if (x1 > x0) using (Brush t = new SolidBrush(app.Own ? Color.FromArgb(210, main) : Color.FromArgb(94, 120, 255))) g.FillRectangle(t, r.X + x0, r.Y, x1 - x0, r.Height);
    }

    protected override void Dispose(bool d) { if (d) { anim.Dispose(); if (logo != null) logo.Dispose(); } base.Dispose(d); }
}

// ============================================================== вікно ==
class MainWindow : Form
{
    readonly App app;
    readonly string place;
    WebView2 web;
    readonly SplashPanel splash;
    string url;
    bool shown, full, starting;
    FormWindowState oldState;
    FormBorderStyle oldBorder;
    Rectangle oldBounds;
    public FormWindowState LastState = FormWindowState.Normal;

    public MainWindow(App a)
    {
        app = a;
        splash = new SplashPanel(a);
        place = Path.Combine(a.Data, "window_place.txt");
        Text = Program.Title; Icon = a.Ico;
        AutoScaleMode = AutoScaleMode.None;
        StartPosition = FormStartPosition.Manual;
        BackColor = a.Back;
        Rectangle wa = Screen.PrimaryScreen.WorkingArea;
        MinimumSize = new Size(Math.Min(900, wa.Width), Math.Min(600, wa.Height));
        Size sz = new Size(Math.Min(wa.Width, Math.Max(1100, wa.Width * 88 / 100)), Math.Min(wa.Height, Math.Max(700, wa.Height * 92 / 100)));
        Bounds = new Rectangle(wa.X + (wa.Width - sz.Width) / 2, wa.Y + (wa.Height - sz.Height) / 2, sz.Width, sz.Height);
        LoadPlace();
        Controls.Add(splash);
        splash.Say("Запускаю…");
    }

    protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); Paint2(); }

    // Вікно перетягли на монітор з іншим масштабом — беремо розмір, який радить Windows.
    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x02E0 && !full && WindowState == FormWindowState.Normal)
        {
            int[] r = new int[4];
            Marshal.Copy(m.LParam, r, 0, 4);
            Bounds = Rectangle.FromLTRB(r[0], r[1], r[2], r[3]);
        }
        base.WndProc(ref m);
    }

    // Рамка вікна в колір неба (Windows 11), темна чи світла (Windows 10).
    public void Paint2()
    {
        BackColor = app.Back;
        try
        {
            int on = app.Dark ? 1 : 0;
            if (Native.DwmSetWindowAttribute(Handle, 20, ref on, 4) != 0) Native.DwmSetWindowAttribute(Handle, 19, ref on, 4);
            int cap = ColorTranslator.ToWin32(app.Cap), txt = ColorTranslator.ToWin32(app.Dark ? Color.FromArgb(225, 232, 255) : Color.FromArgb(23, 32, 74));
            Native.DwmSetWindowAttribute(Handle, 35, ref cap, 4);
            Native.DwmSetWindowAttribute(Handle, 34, ref cap, 4);
            Native.DwmSetWindowAttribute(Handle, 36, ref txt, 4);
        }
        catch { }
        splash.Invalidate();
    }

    protected override void OnResize(EventArgs e)
    {
        base.OnResize(e);
        if (WindowState != FormWindowState.Minimized) LastState = WindowState;
        Memory(WindowState == FormWindowState.Minimized);
    }

    // згорнуте вікно просить компонент віддати зайву пам'ять
    void Memory(bool low)
    {
        try { if (web != null && web.CoreWebView2 != null) web.CoreWebView2.MemoryUsageTargetLevel = low ? CoreWebView2MemoryUsageTargetLevel.Low : CoreWebView2MemoryUsageTargetLevel.Normal; }
        catch { }
    }

    public void Splash(string text)
    {
        shown = false; url = null;
        splash.Say(text);
    }

    public void Go(string u)
    {
        url = u;
        if (web != null && web.CoreWebView2 != null) web.CoreWebView2.Navigate(u);      // інакше відкриється, щойно компонент буде готовий
    }

    // Компонент вікна готується одночасно з двигуном — програма відкривається швидше.
    protected override void OnShown(EventArgs e)
    {
        base.OnShown(e);
        if (!starting) { starting = true; StartWeb(); }
    }

    async void StartWeb()
    {
        try
        {
            await CreateWeb();
        }
        catch (Exception e)
        {
            if (IsDisposed) return;
            string why = e.GetType().Name + ": " + e.Message;
            app.Ui(delegate { app.UseEdge(why); });
        }
    }

    async Task CreateWeb()
    {
        CoreWebView2EnvironmentOptions o = new CoreWebView2EnvironmentOptions(
            "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection,Translate --disable-background-networking --disable-sync --disable-extensions --no-first-run", "uk");
        CoreWebView2Environment env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(app.Data, "webview"), o);
        if (IsDisposed) return;
        web = new WebView2();
        web.Dock = DockStyle.Fill;
        web.DefaultBackgroundColor = app.Back;
        web.AllowExternalDrop = true;
        Controls.Add(web);
        splash.BringToFront();
        await web.EnsureCoreWebView2Async(env);
        if (IsDisposed || web == null) return;
        CoreWebView2 c = web.CoreWebView2;
        CoreWebView2Settings s = c.Settings;
        s.AreDevToolsEnabled = false; s.IsStatusBarEnabled = false; s.IsZoomControlEnabled = false; s.IsBuiltInErrorPageEnabled = false;
        Try(delegate { s.AreBrowserAcceleratorKeysEnabled = false; });       // F5, Ctrl+P, Ctrl+F — це для браузера, не для програми
        Try(delegate { s.IsPasswordAutosaveEnabled = false; s.IsGeneralAutofillEnabled = false; });
        Try(delegate { s.IsPinchZoomEnabled = false; });
        Try(delegate { s.IsSwipeNavigationEnabled = false; });
        c.WebMessageReceived += OnMessage;
        c.ContainsFullScreenElementChanged += delegate { Full(c.ContainsFullScreenElement); };
        c.NewWindowRequested += delegate(object x, CoreWebView2NewWindowRequestedEventArgs e) { e.Handled = true; App.OpenOutside(e.Uri); };
        c.NavigationStarting += delegate(object x, CoreWebView2NavigationStartingEventArgs e)
        {
            if (url != null && !e.Uri.StartsWith(url, StringComparison.OrdinalIgnoreCase) && e.Uri.StartsWith("http", StringComparison.OrdinalIgnoreCase)) { e.Cancel = true; App.OpenOutside(e.Uri); }
        };
        c.NavigationCompleted += delegate(object x, CoreWebView2NavigationCompletedEventArgs e)
        {
            if (e.IsSuccess) Reveal(); else if (url != null) Later(700, delegate { if (web != null && web.CoreWebView2 != null && url != null) web.CoreWebView2.Navigate(url); });
        };
        c.PermissionRequested += delegate(object x, CoreWebView2PermissionRequestedEventArgs e)
        {
            // «Вставити з буфера» — без запитань; камера, місце і решта програмі не потрібні
            e.State = e.PermissionKind == CoreWebView2PermissionKind.ClipboardRead ? CoreWebView2PermissionState.Allow : CoreWebView2PermissionState.Deny;
        };
        c.ProcessFailed += delegate(object x, CoreWebView2ProcessFailedEventArgs e)
        {
            app.Log("Вікно: збій процесу " + e.ProcessFailedKind);
            if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited || e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessUnresponsive)
                Later(300, delegate { if (web != null && web.CoreWebView2 != null) web.CoreWebView2.Reload(); });
            else if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited)
                app.Ui(delegate { SavePlace(); Dispose(); app.WindowClosed(); app.ShowWindow(); });
        };
        Try(delegate { c.ContextMenuRequested += OnMenu; });
        if (url != null) c.Navigate(url);
    }

    static void Try(MethodInvoker f) { try { f(); } catch { } }          // старіший WebView2 може не знати новіших налаштувань

    void Later(int ms, MethodInvoker f)
    {
        System.Windows.Forms.Timer t = new System.Windows.Forms.Timer();
        t.Interval = ms;
        t.Tick += delegate { t.Stop(); t.Dispose(); if (!IsDisposed) f(); };
        t.Start();
    }

    void Reveal()
    {
        if (shown || web == null) return;
        shown = true;
        splash.Done();
        web.Focus();
    }

    void OnMessage(object s, CoreWebView2WebMessageReceivedEventArgs e)
    {
        string m;
        try { m = e.TryGetWebMessageAsString(); } catch { return; }
        if (m == null) return;
        if (m == "ready") Reveal();
        else if (m.StartsWith("theme:")) { string[] p = m.Split(':'); if (p.Length == 3) app.SetTheme(p[1], p[2], true); }
    }

    // Права кнопка миші: меню браузера («Назад», «Друк»…) не показуємо; у полях з текстом лишаємо копіювання і вставку.
    void OnMenu(object s, CoreWebView2ContextMenuRequestedEventArgs e)
    {
        CoreWebView2ContextMenuTarget t = e.ContextMenuTarget;
        if (!t.IsEditable && !t.HasSelection) { e.Handled = true; return; }
        string[] keep = { "undo", "redo", "cut", "copy", "paste", "pasteAndMatchStyle", "selectAll", "emoji" };
        for (int i = e.MenuItems.Count - 1; i >= 0; i--)
            if (Array.IndexOf(keep, e.MenuItems[i].Name) < 0) e.MenuItems.RemoveAt(i);
        if (e.MenuItems.Count == 0) e.Handled = true;
    }

    // ---- відео на весь екран
    void Full(bool on)
    {
        if (on == full) return;
        full = on;
        if (on)
        {
            oldState = WindowState; oldBorder = FormBorderStyle; oldBounds = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
            Rectangle r = Screen.FromControl(this).Bounds;
            WindowState = FormWindowState.Normal; FormBorderStyle = FormBorderStyle.None; Bounds = r;
        }
        else
        {
            FormBorderStyle = oldBorder; Bounds = oldBounds; WindowState = oldState;
        }
    }

    // ---- розмір і місце вікна
    void LoadPlace()
    {
        try
        {
            string[] p = File.ReadAllText(place).Trim().Split(' ');
            Rectangle r = new Rectangle(int.Parse(p[0]), int.Parse(p[1]), int.Parse(p[2]), int.Parse(p[3]));
            Rectangle wa = Screen.FromRectangle(r).WorkingArea;                  // монітор могли від'єднати
            Rectangle vis = Rectangle.Intersect(r, wa);
            if (vis.Width >= 300 && vis.Height >= 200) Bounds = new Rectangle(r.X, r.Y, Math.Min(r.Width, wa.Width), Math.Min(r.Height, wa.Height));
            if (p.Length > 4 && p[4] == "max") WindowState = FormWindowState.Maximized;
        }
        catch { }
    }

    public void SavePlace()
    {
        try
        {
            if (full) Full(false);
            Rectangle r = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
            FormWindowState st = WindowState == FormWindowState.Minimized ? LastState : WindowState;
            File.WriteAllText(place, r.X + " " + r.Y + " " + r.Width + " " + r.Height + (st == FormWindowState.Maximized ? " max" : ""));
        }
        catch { }
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        base.OnFormClosing(e);
        if (app.Quitting) return;
        SavePlace();
        if (e.CloseReason == CloseReason.WindowsShutDown) app.Quit(false, true);
    }

    protected override void OnFormClosed(FormClosedEventArgs e)
    {
        base.OnFormClosed(e);
        if (web != null) { WebView2 w = web; web = null; w.Dispose(); }          // разом з ним закриваються процеси WebView2
        if (!app.Quitting) app.WindowClosed();
        Dispose();
    }
}

// ============================================================== видалення програми («Програми та засоби») ==
static class Uninstall
{
    public static int Run(string dir)
    {
        if (!File.Exists(Path.Combine(dir, "installed.txt")))
        {
            MessageBox.Show("Ця копія не була встановлена як програма — просто видали її папку.", Program.Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 1;
        }
        if (MessageBox.Show("Видалити Автомонтаж з комп'ютера?\n\nГотові ролики, тексти пісень і налаштування залишаться.", Program.Title,
                            MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return 0;
        string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Avtomontazh");
        try { int port = int.Parse(File.ReadAllText(Path.Combine(data, "port.txt")).Trim()); Http.Send("http://127.0.0.1:" + port + "/api/quit", "POST", "{}", 3000); Thread.Sleep(3000); } catch { }
        string[] links = { Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Avtomontazh.lnk"),
                           Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Avtomontazh.lnk") };
        foreach (string l in links) try { File.Delete(l); } catch { }
        try { Microsoft.Win32.Registry.CurrentUser.DeleteSubKeyTree("Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Avtomontazh", false); } catch { }
        try { using (Microsoft.Win32.RegistryKey k = Microsoft.Win32.Registry.CurrentUser.OpenSubKey("Software\\Microsoft\\Windows\\CurrentVersion\\Run", true)) if (k != null) k.DeleteValue("Avtomontazh", false); } catch { }
        // папку прибирає окремий процес, коли ця програма вже закриється
        ProcessStartInfo p = new ProcessStartInfo("cmd.exe", ("/c W3 & R & W3 & R & W9 & R").Replace("W3", "ping -n 3 127.0.0.1 >nul").Replace("W9", "ping -n 9 127.0.0.1 >nul").Replace("R", "rmdir /s /q \"" + dir + "\""));
        p.CreateNoWindow = true; p.UseShellExecute = false; p.WorkingDirectory = Path.GetTempPath();
        try { Process.Start(p); } catch { }
        return 0;
    }
}
