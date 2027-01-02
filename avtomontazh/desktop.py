# -*- coding: utf-8 -*-
"""Автомонтаж — вікно, значок у треї, запуск і закриття програми.

Звичайний шлях — програму запускає Avtomontazh.exe (host.cs): у нього власне вікно і значок біля годинника, а ця
частина лише відповідає на його запити (HOST у core.py). Запасний шлях, якщо програму запущено без нього, —
вікно Edge/Chrome у режимі застосунку і значок через PowerShell."""
from core import *
from library import *
from production import *
from extras import *
from rqueue import *
from server import *
from updates import update_watch
from core import _old_logs

MODULE_VERSION = "123"


# ============================================================== window ==
def find_browser():
    env = os.environ
    cands = []
    for base in (env.get("ProgramFiles(x86)"), env.get("ProgramFiles"), env.get("LOCALAPPDATA")):
        if base:
            cands += [Path(base) / "Microsoft/Edge/Application/msedge.exe",
                      Path(base) / "Google/Chrome/Application/chrome.exe"]
    for c in cands:
        if c.exists():
            return str(c)
    for name in ("msedge", "google-chrome", "chromium", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


def open_window(url):
    if HOST["on"] and not HOST["edge"]:                  # власне вікно програми саме знає, що робити
        HOST["show"] = True
        return
    exe = find_browser()
    if exe and not os.environ.get("AVT_NO_WINDOW"):
        prof = E.DATA_DIR / "window"
        ws = load_settings().get("winsize") or [1280, 860]
        subprocess.Popen([exe, f"--app={url}", f"--window-size={int(ws[0])},{int(ws[1])}",
                          f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check",
                          "--disable-features=Translate,msEdgeSidebarV2", "--disable-background-timer-throttling",
                          "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows"],
                         creationflags=E.NO_WINDOW)
    elif not os.environ.get("AVT_NO_WINDOW"):
        webbrowser.open(url)


# ============================================================ трей ==

TRAY_PS = r"""
param([int]$Port, [string]$Icon)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$base = "http://127.0.0.1:$Port"
function Post($p, $body = '{}') { try { Invoke-RestMethod -UseBasicParsing -Uri "$base$p" -Method Post -Body $body -ContentType 'application/json' -TimeoutSec 5 | Out-Null } catch {} }
function Action($a) { Post "/api/tray/action" ('{"action":"' + $a + '"}') }
$shell = New-Object -ComObject WScript.Shell
function ShowApp() {
  # програма сама вирішує: вікно відкрите — виводить його наперед, закрите — відкриває заново
  Post "/api/show"
}
$ni = New-Object System.Windows.Forms.NotifyIcon
try { $ni.Icon = New-Object System.Drawing.Icon($Icon) } catch { $ni.Icon = [System.Drawing.SystemIcons]::Application }
$ni.Text = "Автомонтаж"
$menu = New-Object System.Windows.Forms.ContextMenuStrip
$open = $menu.Items.Add("Відкрити Автомонтаж")
$open.Font = New-Object System.Drawing.Font($open.Font, [System.Drawing.FontStyle]::Bold)
$open.add_Click({ ShowApp })
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
$menu.Items.Add("Пісні").add_Click({ Action "songs" })
$menu.Items.Add("Пакетно").add_Click({ Action "batch" })
$menu.Items.Add("Готові ролики").add_Click({ Action "ready" })
$menu.Items.Add("Налаштування").add_Click({ Action "settings" })
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
$menu.Items.Add("Пауза після поточного ролика").add_Click({ Action "pause" })
$menu.Items.Add("Продовжити пакет").add_Click({ Action "resume" })
$menu.Items.Add("Відкрити папку роликів").add_Click({ Action "folder" })
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
$quit = $menu.Items.Add("Закрити програму")
$quit.add_Click({ $ni.Visible = $false; Post "/api/quit"; [System.Windows.Forms.Application]::Exit() })
$ni.ContextMenuStrip = $menu
$ni.add_MouseClick({ param($s, $e) if ($e.Button -eq [System.Windows.Forms.MouseButtons]::Left) { ShowApp } })
$ni.Visible = $true
$script:fails = 0
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 2000
$timer.add_Tick({
  try {
    $r = Invoke-RestMethod -UseBasicParsing -Uri "$base/api/tray" -Method Post -Body '{}' -ContentType 'application/json' -TimeoutSec 3
    $script:fails = 0
    if ($r.quit) { $timer.Stop(); $ni.Visible = $false; [System.Windows.Forms.Application]::Exit(); return }
    if ($r.balloon) { $ni.ShowBalloonTip(5000, "Автомонтаж", $r.balloon, [System.Windows.Forms.ToolTipIcon]::Info) }
    if ($r.busy) { $ni.Text = "Автомонтаж — створюю відео…" } else { $ni.Text = "Автомонтаж" }
  } catch {
    $script:fails++
    if ($script:fails -ge 3) { $ni.Visible = $false; [System.Windows.Forms.Application]::Exit() }
  }
})
$timer.Start()
[System.Windows.Forms.Application]::Run()
$ni.Dispose()
"""


def start_tray(port):
    """Значок у системному треї Windows (через вбудований PowerShell — нічого не треба встановлювати)."""
    if os.name != "nt" or os.environ.get("AVT_NO_WINDOW") or HOST["on"]:
        return
    try:
        ps1 = E.DATA_DIR / "tray.ps1"
        ps1.write_text(TRAY_PS, encoding="utf-8-sig")
        TRAY["proc"] = subprocess.Popen(
            ["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
             "-File", str(ps1), "-Port", str(port), "-Icon", str(E.APP_DIR / "icon.ico")],
            creationflags=E.NO_WINDOW)
    except Exception as e:
        log(f"Не вдалось показати значок у треї: {e}")
        TRAY["proc"] = None


def tray_on():
    if HOST["on"]:
        return True
    if os.environ.get("AVT_FAKE_TRAY"):                 # лише для перевірки без Windows
        return True
    return TRAY["proc"] is not None and TRAY["proc"].poll() is None


def on_window_alive():
    if TRAY["hidden"]:
        TRAY["hidden"] = False
        WORKER.wake()


FOCUS_PS = r"""
param([string]$Prof)
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class W { [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h); }
"@
$ids = Get-CimInstance Win32_Process -Filter "Name='msedge.exe' or Name='chrome.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($Prof) } | ForEach-Object { $_.ProcessId }
$found = $false
foreach ($id in $ids) {
  $p = Get-Process -Id $id -ErrorAction SilentlyContinue
  if ($p -and $p.MainWindowHandle -ne 0) {
    if ([W]::IsIconic($p.MainWindowHandle)) { [void][W]::ShowWindowAsync($p.MainWindowHandle, 9) }
    [void][W]::SetForegroundWindow($p.MainWindowHandle); $found = $true; break
  }
}
if ($found) { exit 0 } else { exit 3 }
"""


def focus_window():
    """Вікно програми вже відкрите (Edge/Chrome з її профілем)? Розгортаємо і виводимо наперед. True — знайшли."""
    if os.name != "nt" or os.environ.get("AVT_NO_WINDOW"):
        return False
    try:
        ps1 = E.DATA_DIR / "focus.ps1"
        if not ps1.exists() or ps1.read_text(encoding="utf-8-sig") != FOCUS_PS:
            ps1.write_text(FOCUS_PS, encoding="utf-8-sig")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
                            "-Prof", str(E.DATA_DIR / "window")], creationflags=E.NO_WINDOW, capture_output=True, timeout=15)
        return r.returncode == 0
    except Exception:
        return False


_SHOW_LOCK = threading.Lock()


def show_window():
    """«Відкрити» зі значка в треї чи повторний запуск exe: відкрите вікно — наперед, закрите — відкрити заново."""
    if not _SHOW_LOCK.acquire(blocking=False):          # подвійний клік по значку — не відкриваємо два вікна
        return
    try:
        recent = time.time() - LAST_PING[0] < 10
        LAST_PING[0] = time.time()
        on_window_alive()
        if HOST["on"] and not HOST["edge"]:
            HOST["show"] = True
            return
        if recent and focus_window():
            return
        open_window(URL[0])
    finally:
        _SHOW_LOCK.release()


def watchdog(server):
    t0 = time.time()
    while True:
        time.sleep(3)
        with LOCK:
            busy = JOB["busy"]
        quiet = time.time() - LAST_PING[0]
        # ощадлива пам'ять: кілька хвилин нічого не розпізнаємо — моделі не тримаємо, навіть якщо вікно відкрите
        if not busy and not QUEUE.get("running") and time.time() - WORKER.used > ECO_IDLE and WORKER.alive() and eco():
            WORKER.sleep("Розпізнавання давно не потрібне")
            trim_memory()
        if HOST["on"] and time.time() - (HOST["seen"] or t0 + 60) > 90:
            log("Вікно програми зникло — завершую роботу.")
            quit_now()
        if tray_on():
            # вікно закрили хрестиком — програма ховається в трей і «засинає»
            bye = TRAY.get("bye", 0) and time.time() - TRAY["bye"] > 3 and LAST_PING[0] < TRAY["bye"]
            if HOST["on"] and not HOST["edge"]:
                gone = bool(HOST["seen"]) and not HOST["window"]
                if not gone and TRAY["hidden"]:
                    on_window_alive()
            else:
                gone = bye or quiet > HIDE_AFTER
            if not TRAY["hidden"] and gone:
                TRAY["bye"] = 0
                TRAY["hidden"], TRAY["hidden_at"] = True, time.time()
                log("Вікно закрите — програма працює у фоні (значок біля годинника).")
                # Закриття вікна в трей — штатна дія, не показуємо сповіщення.
            if TRAY["hidden"] and TRAY.get("was_busy") and not busy:
                with LOCK:
                    err = JOB.get("error")
                TRAY["balloon"] = ("Не вдалось створити відео — відкрий програму, щоб побачити причину." if err
                                   else "Відео готове! Натисни на значок, щоб подивитись.")
                TRAY["hidden_at"] = time.time()
            TRAY["was_busy"] = busy
            if TRAY["hidden"] and not busy and time.time() - TRAY["hidden_at"] > SLEEP_AFTER and WORKER.alive():
                WORKER.sleep()
                trim_memory()
        elif not busy and quiet > 150:            # без трею (не Windows) — як раніше
            log("Вікно закрите — завершую роботу.")
            server.shutdown()
            return


def close_windows():
    """Закриває вікно програми (Edge/Chrome з окремим профілем програми)."""
    if os.name != "nt" or (HOST["on"] and not HOST["edge"]):
        return
    prof = str(E.DATA_DIR / "window").replace("'", "''")
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' or Name='chrome.exe'\" | Where-Object { "
          f"$_.CommandLine -and $_.CommandLine.Contains('{prof}') }} | "
          "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    try:
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       creationflags=E.NO_WINDOW, capture_output=True, timeout=20)
    except Exception:
        pass


def quit_now():
    queue_save(closing=True)                # черга продовжиться після наступного запуску
    TRAY["quitting"] = True                 # значок у треї сам прибирається (без «привида» біля годинника)
    t = time.time()
    while tray_on() and TRAY["proc"] and time.time() - t < 3:
        time.sleep(0.2)
    if HOST["on"]:                          # вікно забирає відповідь «закриваємось» і чекає, поки ми приберемо за собою
        time.sleep(0.4)
    time.sleep(0.4)
    log("Програму закрито.")
    try:
        WORKER.proc.kill()
    except Exception:
        pass
    try:
        if TRAY["proc"]:
            TRAY["proc"].kill()
    except Exception:
        pass
    close_windows()
    try:
        cleanup_session()
    except Exception:
        pass
    os._exit(0)


def kill_old_copies():
    """Закриває старі копії програми (і їхні процеси розпізнавання), запущені з цієї ж папки."""
    me, app_dir = os.getpid(), str(E.APP_DIR)
    if os.name == "nt":
        # не чіпаємо себе і свого «батька»: python.exe з venv — це запускач, і якщо його вбити, помре й ця копія
        parent = os.getppid()
        ps = ("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Where-Object { "
              f"$_.CommandLine -and $_.CommandLine.Contains('{app_dir.replace(chr(39), chr(39) * 2)}') "
              f"-and $_.ProcessId -ne {me} -and $_.ProcessId -ne {parent} -and $_.ParentProcessId -ne {me} }} | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       creationflags=E.NO_WINDOW, capture_output=True, timeout=30)
    else:
        import signal
        for d in Path("/proc").iterdir():
            if d.name.isdigit() and int(d.name) != me:
                try:
                    cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="ignore")
                except OSError:
                    continue
                if app_dir in cmd and ("app.py" in cmd or "worker.py" in cmd):
                    try:
                        os.kill(int(d.name), signal.SIGKILL)
                    except OSError:
                        pass


_MUTEX = [None]


def _first_copy():
    """Чи це єдина запущена копія програми (іменований м'ютекс Windows)."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        _MUTEX[0] = k.CreateMutexW(None, False, "Local\\AvtomontazhApp")
        return ctypes.get_last_error() != 183           # 183 — ERROR_ALREADY_EXISTS
    except Exception:
        return True


def _ping(port, tries):
    for i in range(tries):
        try:
            with urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
                return json.load(r)
        except Exception:
            time.sleep(0.7)
    return None


def open_server(port_file):
    """Порт той самий, що й минулого разу. Інакше для вікна це щоразу «новий сайт», і все, що воно запам'ятало
    (ціль, сортування, вигляд, чернетки), губилося після кожного повного закриття програми."""
    ports = []
    if os.environ.get("AVT_PORT"):
        ports = [int(os.environ["AVT_PORT"])]
    else:
        try:
            ports.append(int(port_file.read_text()))
        except (OSError, ValueError):
            pass
        ports += [47813, 0]
    for p in ports:
        try:
            return QuietServer(("127.0.0.1", p), Handler)
        except OSError:
            if p == ports[-1]:
                raise


def main():
    E.DATA_DIR.mkdir(parents=True, exist_ok=True)
    port_file = E.DATA_DIR / "port.txt"
    first = _first_copy()
    # програма вже запущена: та сама версія — відкриваємо її вікно; стара — закриваємо її
    try:
        if first and HOST["on"]:                          # ми єдина копія — питати нікого не треба: це економить 1–3 с запуску
            raise OSError("only copy")
        port = int(port_file.read_text())
        info = _ping(port, 1 if first else 4)            # інша копія є — даємо їй кілька секунд відповісти
        if info is None and not first:
            log("Інша копія програми не відповідає — закриваю її і запускаюсь заново.")
            kill_old_copies()
            time.sleep(1)
        if info is None:
            raise OSError("not running")
        if info.get("app") == "avtomontazh":
            if info.get("version") == APP_VERSION and not HOST["on"]:
                try:                                      # програма у треї — просто показуємо вікно
                    urlopen(Request(f"http://127.0.0.1:{port}/api/show", data=b"{}", method="POST"), timeout=3)
                except Exception:
                    open_window(f"http://127.0.0.1:{port}/")
                return
            log(f"Знайдено стару копію програми (версія {info.get('version', '?')}) — закриваю її.")
            try:
                urlopen(Request(f"http://127.0.0.1:{port}/api/quit", data=b"{}", method="POST"), timeout=2)
            except Exception:
                pass
            time.sleep(1)
            kill_old_copies()
            time.sleep(1)
    except Exception:
        pass
    if not E.FFMPEG or not E.FFPROBE:
        msg = "Не знайдено FFmpeg. " + E.FIX_HINT
        log(msg)
        if HOST["on"]:                                   # помилку покаже вікно програми
            (E.DATA_DIR / "start_error.txt").write_text(msg, encoding="utf-8")
            sys.exit(1)
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, "Автомонтаж", 0x10)
        return
    cleanup_session()
    keep = load_resume()                                          # недороблений ролик — його шматки ще знадобляться
    segs, waiting = E.DATA_DIR / "segs", queue_seg_ids()
    if segs.is_dir():
        for d in segs.iterdir():                                  # готові шматки з минулого запуску вже не знадобляться
            if d.name != keep and d.name not in waiting:
                shutil.rmtree(d, ignore_errors=True)
    def housekeeping():
        """Прибирання — по черзі й коли вікно вже відкрилось: сім потоків одразу забирали диск саме під час запуску."""
        time.sleep(15)
        for f, a in ((trash_purge, ()), (_old_logs, ()), (storage_clean, (30,)), (auto_backup, ()), (ver_cleanup, ()), (cache_limit, ()), (clean_temp, ()), (warm_songs, ())):
            try:
                f(*a)
            except Exception as e:
                log(f"Прибирання {f.__name__}: {e}")
            time.sleep(0.5)
    threading.Thread(target=housekeeping, daemon=True).start()
    threading.Thread(target=check_after_update, daemon=True).start()        # після оновлення — самоперевірка
    threading.Thread(target=update_watch, daemon=True).start()              # чи не вийшла нова версія
    server = open_server(port_file)
    port = server.server_address[1]
    port_file.write_text(str(port))
    log(f"Автомонтаж працює: http://127.0.0.1:{port}/")
    URL[0] = f"http://127.0.0.1:{port}/"
    start_tray(port)
    if HOST["on"]:                                       # власне вікно працює — профіль старого вікна Edge лише займає місце
        def drop_edge():
            time.sleep(120)
            if HOST["window"] and not HOST["edge"] and (E.DATA_DIR / "window").is_dir():
                shutil.rmtree(E.DATA_DIR / "window", ignore_errors=True)
                log("Прибрано файли старого вікна Edge.")
        threading.Thread(target=drop_edge, daemon=True).start()
    if load_settings().get("remote_on"):                 # пульт для телефона був увімкнений минулого разу
        try:
            import remote
            remote.start_remote()
        except Exception as e:
            log(f"Пульт для телефона не запустився: {e}")
    threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    if eco():
        WORKER.state.update(state="sleep", message="")
    else:
        WORKER.start()
        WORKER.prepare("fast")           # модель готується, поки користувач вибирає файли
    queue_restore(45 if "--tray" in sys.argv else 8)      # черга, яка не встигла доробитись минулого разу
    if os.environ.get("AVT_READY_FILE"):                  # власне вікно чекає, коли програма буде готова
        try:
            f = Path(os.environ["AVT_READY_FILE"])
            f.with_suffix(".tmp").write_text(str(port))
            os.replace(f.with_suffix(".tmp"), f)
        except OSError as e:
            log(f"Не вдалось повідомити вікно програми: {e}")
    if "--tray" in sys.argv:                  # Н105: автозапуск з Windows — тихо в треї, вікно відкриється з значка
        log("Запущено разом з Windows — програма в треї")
    elif not HOST["on"]:                      # власне вікно відкривається саме
        open_window(f"http://127.0.0.1:{port}/")
    try:
        server.serve_forever()
    finally:
        try:
            WORKER.proc.kill()
        except Exception:
            pass
        cleanup_session()
