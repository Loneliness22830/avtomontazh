# -*- coding: utf-8 -*-
"""
Автомонтаж — спільна основа: журнал, налаштування, стан роботи, процес розпізнавання, дрібні помічники.
Інші модулі: library (пісні), production (створення ролика), extras (додаткове), rqueue (черга),
server (запити від вікна), desktop (вікно, трей, запуск). Точка входу — app.py.
"""
MODULE_VERSION = "123"
import hashlib
import json
import mimetypes
import queue
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import Request, urlopen

_d = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Avtomontazh"
try:                                                   # журнал не росте безкінечно: >2 МБ — у log.old.txt
    if (_d / "log.txt").stat().st_size > 2 * 2 ** 20:
        os.replace(_d / "log.txt", _d / "log.old.txt")
except OSError:
    pass
if sys.stdout is None or sys.stderr is None:          # запуск без консолі (pythonw)
    _d.mkdir(parents=True, exist_ok=True)
    _log = open(_d / "log.txt", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log


class _DailyLog:
    """Усе, що пишеться в журнал, ще й у logs/РРРР-ММ-ДД.txt — окремий файл на кожен день."""
    def __init__(self, stream):
        self.stream, self.day, self.f = stream, "", None

    def write(self, text):
        try:
            self.stream.write(text)
        except Exception:
            pass
        try:
            day = time.strftime("%Y-%m-%d")
            if day != self.day:
                (_d / "logs").mkdir(parents=True, exist_ok=True)
                if self.f:
                    self.f.close()
                self.f, self.day = open(_d / "logs" / f"{day}.txt", "a", encoding="utf-8", buffering=1), day
            self.f.write(text)
        except Exception:
            pass
        return len(text)

    def flush(self):
        for x in (self.stream, self.f):
            try:
                x and x.flush()
            except Exception:
                pass

    def __getattr__(self, k):
        return getattr(self.stream, k)


def _old_logs():
    """Журнали старші за день — стискаються в .gz, старші за 30 днів — видаляються."""
    import gzip
    d = _d / "logs"
    if not d.is_dir():
        return
    today = time.strftime("%Y-%m-%d")
    for f in d.iterdir():
        try:
            age = (time.time() - f.stat().st_mtime) / 86400
            if age > 30:
                f.unlink()
            elif f.suffix == ".txt" and f.stem != today:
                with open(f, "rb") as a, gzip.open(f.with_suffix(".txt.gz"), "wb") as b:
                    shutil.copyfileobj(a, b)
                f.unlink()
        except OSError:
            pass


sys.stdout, sys.stderr = _DailyLog(sys.stdout), _DailyLog(sys.stderr)

import engine as E
import lyric as LY
import styles as ST
FILE_WARNINGS = []
try:
    import falign as _FA
except Exception:
    _FA = None
    FILE_WARNINGS.append("Не знайдено файл falign.py поруч з app.py — заміни файли з останнього архіву.")
for _m, _name in ((E, "engine.py"), (LY, "lyric.py"), (ST, "styles.py"), *(((_FA, "falign.py"),) if _FA else ())):
    if str(getattr(_m, "MODULE_VERSION", "")) != "123":
        FILE_WARNINGS.append(f"Файл {_name} не тієї версії — заміни його на файл з останнього архіву.")
try:
    if 'MODULE_VERSION = "123"' not in (Path(__file__).with_name("worker.py")).read_text(encoding="utf-8"):
        FILE_WARNINGS.append("Файл worker.py не тієї версії — заміни його на файл з останнього архіву.")
except OSError:
    FILE_WARNINGS.append("Не знайдено файл worker.py поруч з app.py.")

APP_VERSION = os.environ.get("AVT_FAKE_VERSION") or "123"      # номер збірки: за ним порівнюються оновлення, лише зростає
APP_NAME = os.environ.get("AVT_FAKE_NAME") or "1.3.2"          # версія, яку бачить людина
UI_DIR = E.APP_DIR / "ui"
for _asset in ("studio.css", "studio.js", "batch.css", "batch.js"):
    if not (UI_DIR / _asset).is_file():
        FILE_WARNINGS.append(f"Не знайдено ui/{_asset} — онови файли інтерфейсу повністю.")
SESSION = E.DATA_DIR / "session"
OUT_DIR = Path(os.environ.get("AVT_OUT_DIR") or (Path.home() / "Videos" / "Avtomontazh"))
SYSTEM_FONTS = ["Georgia", "Times New Roman", "Palatino Linotype", "Cambria", "Constantia",
                "Arial", "Segoe UI", "Bahnschrift", "Impact"]
LANGS = [("", "Визначити автоматично"), ("uk", "Українська"), ("en", "English"),
         ("pl", "Polski"), ("de", "Deutsch"), ("es", "Español"), ("fr", "Français"), ("ru", "Русский")]

FILES = {}          # id -> інформація про завантажений файл
LOCK = threading.Lock()
JOB = {"busy": False, "kind": None, "stage": None, "progress": 0.0, "message": "",
       "error": None, "result": None, "started": 0.0}
SETTINGS_FILE = E.DATA_DIR / "settings.json"
PROJECTS = {}       # pid -> проєкт готового ролика (можна редагувати й перемонтовувати)
LAST_PING = [time.time() + 60]
RENDER_PROC = [None]


class Cancelled(Exception):
    pass


# ============================================================ worker ==
class Worker:
    """Окремий процес розпізнавання (моделі живуть у ньому між роликами)."""

    def __init__(self):
        self.proc = None
        self.used = 0.0                                 # коли востаннє був потрібен (для вивантаження без роботи)
        self.lock = threading.Lock()
        self.waiters = {}
        self.state = {"state": "starting", "quality": None, "progress": 0.0, "message": ""}
        self.n = 0

    def start(self):
        log_f = open(E.DATA_DIR / "worker_log.txt", "a", encoding="utf-8", buffering=1)
        flags = E.NO_WINDOW | (0x00004000 if os.name == "nt" else 0)      # знижений пріоритет
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        # -X utf8: у власному Python програми змінні PYTHON* не діють, а команди містять кирилицю
        self.proc = subprocess.Popen([sys.executable, "-X", "utf8", "-u", str(E.APP_DIR / "worker.py")],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log_f,
                                     text=True, encoding="utf-8", errors="replace", bufsize=1,
                                     cwd=str(E.APP_DIR), env=env, creationflags=flags)
        threading.Thread(target=self.reader, args=(self.proc,), daemon=True).start()

    def reader(self, proc):
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            cid = ev.get("id")
            if cid and cid.startswith("prep"):
                self.on_prepare(ev)
            elif cid in self.waiters:
                self.waiters[cid].put(ev)
        for q in list(self.waiters.values()):          # процес завершився
            q.put({"type": "died"})

    def on_prepare(self, ev):
        typ = ev.get("type")
        if typ == "stage":
            self.state.update(state=ev["stage"], progress=0.0, message=ev.get("message", ""))
        elif typ == "progress":
            self.state.update(progress=ev.get("v", 0), message=ev.get("message", self.state["message"]))
        elif typ == "ready":
            self.state.update(state="ready", progress=1.0, message="")
        elif typ == "error":
            self.state.update(state="error", message=ev.get("message", ""))

    def send(self, obj):
        self.used = time.time()
        if not self.alive():
            self.start()
        with self.lock:
            self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()

    def prepare(self, quality):
        if self.state.get("quality") == quality and self.state["state"] in ("ready", "download", "load"):
            return
        self.n += 1
        self.state.update(state="load", quality=quality, progress=0.0, message="Готую розпізнавання…")
        self.send({"cmd": "prepare", "id": f"prep{self.n}", "quality": quality})

    def call(self, obj, on_event):
        self.n += 1
        cid = f"job{self.n}"
        q = queue.Queue()
        self.waiters[cid] = q
        try:
            self.send({**obj, "id": cid})
            while True:
                ev = q.get()
                if ev["type"] == "result":
                    return ev
                if ev["type"] == "error":
                    raise RuntimeError(ev.get("message", "Помилка розпізнавання") + "\n\n" + ev.get("details", ""))
                if ev["type"] == "died":
                    if JOB.get("cancel"):
                        raise Cancelled()
                    raise RuntimeError("Процес розпізнавання несподівано завершився. "
                                       "Подробиці: %LOCALAPPDATA%\\Avtomontazh\\worker_log.txt")
                on_event(ev)
        finally:
            self.waiters.pop(cid, None)
            self.used = time.time()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def sleep(self, why="Програма у фоні"):
        """Розпізнавання зараз не потрібне — вивантажуємо моделі, щоб звільнити пам'ять (це найбільша її частина)."""
        if not self.alive() or self.waiters:
            return
        self.last_quality = self.state.get("quality") or getattr(self, "last_quality", "fast")
        try:
            self.proc.kill()
        except Exception:
            pass
        self.state.update(state="sleep", quality=None, progress=0.0, message="")
        log(f"{why} — розпізнавання вивантажено з пам'яті.")

    def wake(self):
        if not self.alive() and not eco():
            self.start()
            self.prepare(getattr(self, "last_quality", None) or "fast")

    def restart(self):
        quality = self.state.get("quality") or "fast"
        try:
            self.proc.kill()
        except Exception:
            pass
        self.state.update(quality=None)
        if eco():                                        # ощадливий режим: запуститься, коли знову знадобиться
            self.last_quality = quality
            self.state.update(state="sleep", progress=0.0, message="")
            return
        self.start()
        self.prepare(quality)


WORKER = Worker()


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# ================================================================ пам'ять ==
ECO_IDLE = int(os.environ.get("AVT_ECO_IDLE") or 180)           # с без розпізнавання — моделі вивантажуються (ощадливий режим)


def eco():
    """Ощадлива пам'ять (увімкнена, якщо не вимкнути в «Налаштуваннях»): моделі вантажаться лише тоді, коли вони потрібні."""
    try:
        return load_settings().get("eco", True) is not False
    except Exception:
        return True


def trim_memory():
    """Після роботи віддаємо системі пам'ять, яка вже не потрібна."""
    import gc
    gc.collect()
    try:
        import ctypes
        if os.name == "nt":
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
            k.SetProcessWorkingSetSize(k.GetCurrentProcess(), ctypes.c_size_t(-1).value, ctypes.c_size_t(-1).value)
        else:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


def ease_for_render():
    """Перед монтажем: якщо вільної пам'яті обмаль — розпізнавання вивантажується, щоб FFmpeg мав де працювати."""
    free = E.free_ram_gb()
    if eco() and WORKER.alive() and not WORKER.waiters and free is not None and free < 4:
        WORKER.sleep("Мало вільної пам'яті перед монтажем")


# ================================================================ власне вікно програми (Avtomontazh.exe) ==
# Коли програму запускає її власне вікно, воно тримає значок біля годинника, показує діалоги Windows і саме
# питає «що робити?» запитом /api/host. Без нього (запуск з .bat) усе працює по-старому: Edge + PowerShell.
HOST = {"on": bool(os.environ.get("AVT_HOST")), "seen": 0.0, "window": False, "edge": False, "show": False,
        "restart": False, "ask": None, "answers": {}, "n": 0}


def host_ask(kind, **kw):
    """Діалог Windows («Вибрати папку», «Відкрити файл») показує вікно програми. Повертає шлях або None."""
    HOST["n"] += 1
    n = HOST["n"]
    HOST["ask"] = {"id": n, "kind": kind, **kw}
    t = time.time()
    while time.time() - t < 900:
        if n in HOST["answers"]:
            return HOST["answers"].pop(n) or None
        if HOST["ask"] and HOST["ask"]["id"] == n and time.time() - t > 60:      # вікно не відповідає
            HOST["ask"] = None
            return None
        time.sleep(0.05)
    return None


def host_poll(r):
    """Вікно програми чекає тут до 20 с, поки з'явиться що сказати: показатись, закритись, підказка, діалог."""
    HOST["seen"] = time.time()
    HOST["window"], HOST["edge"] = bool(r.get("window")), bool(r.get("edge"))
    t = time.time()
    while True:
        out = {}
        if TRAY.get("quitting"):
            out["quit"] = True
        if HOST["restart"]:
            HOST["restart"], out["restart"] = False, True
        if HOST["show"]:
            HOST["show"], out["show"] = False, True
        if TRAY["balloon"]:
            out["balloon"], TRAY["balloon"] = TRAY["balloon"], ""
        if HOST["ask"]:
            out["ask"], HOST["ask"] = HOST["ask"], None
        busy = bool(JOB["busy"])
        if out or busy != bool(r.get("busy")) or time.time() - t > 20:
            HOST["seen"] = time.time()
            return {"ok": True, "busy": busy, **out}
        HOST["seen"] = time.time()
        time.sleep(0.1 if time.time() - t < 3 else 0.25)


# ================================================================ пам'ять вікна ==
UI_STATE_FILE = E.DATA_DIR / "ui_state.json"
_UIS = {"d": None, "r": {}, "t": 0.0, "lock": threading.Lock()}


def ui_state():
    """Persistent window preferences, with per-key revision timestamps."""
    with _UIS["lock"]:
        if _UIS["d"] is None:
            try:
                j = json.loads(UI_STATE_FILE.read_text(encoding="utf-8"))
                _UIS["d"], _UIS["t"] = {str(k): str(v) for k, v in j["d"].items()}, float(j.get("t") or 0)
                _UIS["r"] = {str(k): int(v) for k, v in (j.get("r") or {}).items() if isinstance(v,(int,float))}
                for k in _UIS["d"]:
                    _UIS["r"].setdefault(k, int(_UIS["t"]*1000))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
                _UIS["d"], _UIS["r"], _UIS["t"] = {}, {}, 0.0
        return {"d": dict(_UIS["d"]), "r": dict(_UIS["r"]), "t": _UIS["t"]}


def ui_state_put(ch, rev=None):
    """An older delayed / closing-window request cannot overwrite newer edits.
    Deletions retain their revision across changing host ports."""
    if not isinstance(ch, dict):
        raise ValueError("Некоректні налаштування вікна")
    ui_state()
    with _UIS["lock"]:
        d, revisions = dict(_UIS["d"]), dict(_UIS["r"])
        now = time.time()
        for k, v in ch.items():
            if not isinstance(k,str) or not k.startswith("avt") or k.startswith("avt__"):
                continue
            if v is not None and (not isinstance(v,str) or len(v)>200000):
                raise ValueError("Запис налаштувань завеликий")
            if isinstance(rev,dict) and k in rev:
                try: stamp = int(rev[k])
                except (ValueError,TypeError,OverflowError): continue
                if stamp <= revisions.get(k,0): continue
            else:
                stamp=max(int(now*1000),revisions.get(k,0)+1)
            if v is None: d.pop(k,None)
            else: d[k]=v
            revisions[k]=stamp
        while sum(len(v) for v in d.values()) > 4_000_000:
            k=max(d,key=lambda k:len(d[k]));d.pop(k)
            revisions[k]=max(int(now*1000),revisions.get(k,0))
        # Keep deletion tombstones bounded without dropping live revisions.
        for k in sorted((k for k in revisions if k not in d),key=revisions.get)[:-3000]:
            revisions.pop(k,None)
        E.DATA_DIR.mkdir(parents=True,exist_ok=True)
        # Commit the in-memory state only after the disk write succeeds.
        write_safely(UI_STATE_FILE,json.dumps({"t":now,"d":d,"r":revisions},ensure_ascii=False))
        _UIS.update(d=d,r=revisions,t=now)


# ================================================================ jobs ==
def set_job(**kw):
    with LOCK:
        if "stage" in kw and kw["stage"] != JOB.get("stage"):
            JOB["stage_t0"] = time.time()            # для «залишилось ~…»
        JOB.update(kw)


def job_eta(j):
    """Скільки ще чекати (с): за швидкістю поточного етапу + середній час монтажу з минулих роликів."""
    p, t0 = float(j.get("progress") or 0), j.get("stage_t0") or 0
    stage = j.get("stage")
    if not j.get("busy") or not t0:
        return None
    left = None
    if p >= 0.07:
        left = (time.time() - t0) * (1 - p) / p
    rate = (load_settings().get("stats") or {}).get("render_rate")     # с монтажу на 1 с ролика
    dur = float(j.get("duration") or 0)
    if stage in ("prepare", "separate", "recognize") and rate and dur:
        if left is None:                               # відсотків ще немає: беремо, скільки розпізнавання займало зазвичай
            rec = sorted(float(x["recog"]) for x in (load_settings().get("stats_log") or [])[-7:] if x.get("ok") and x.get("recog"))
            rest = rec[len(rec) // 2] - (time.time() - float(j.get("started") or t0)) if rec else 0
            if rest < 3:                               # цього разу довше, ніж звичайно: краще мовчати, ніж показувати застиглий час
                return None
            left = rest
        left += rate * dur
    return round(left) if left is not None else None


def add_stats(ok, seconds=0.0, video_s=0.0, render_s=0.0, name="", recog_s=0.0, error="", tpl=""):
    """Статистика лише на цьому комп'ютері: нічого нікуди не надсилається."""
    hist = load_settings().get("stats_log") or []       # кожен ролик — для звіту за тиждень
    hist.append({"t": round(time.time()), "ok": bool(ok), "name": name[:80], "sec": round(seconds, 1), "dur": round(video_s, 1),
                 "render": round(render_s, 1), "recog": round(recog_s, 1), **({"error": error} if error else {}),
                 **({"tpl": tpl} if tpl else {})})
    set_setting("stats_log", hist[-400:])
    st = load_settings().get("stats") or {}
    st["videos"] = st.get("videos", 0) + (1 if ok else 0)
    st["errors"] = st.get("errors", 0) + (0 if ok else 1)
    if ok:
        st["time"] = st.get("time", 0) + seconds
        st["video_s"] = st.get("video_s", 0) + video_s
        if render_s and video_s:
            r = render_s / video_s
            st["render_rate"] = round(r if not st.get("render_rate") else st["render_rate"] * 0.7 + r * 0.3, 3)
    st.setdefault("since", time.strftime("%d.%m.%Y"))
    set_setting("stats", st)


# ===================================================== налаштування за замовчуванням ==
SETTINGS_LOCK = threading.RLock()


def load_settings():
    """Налаштування читаються під замком: поки інший потік записує файл, його не можна прочитати «наполовину»
    (раніше так зрідка губилися всі налаштування, напр. папка з піснями)."""
    with SETTINGS_LOCK:
        for f in (SETTINGS_FILE, SETTINGS_FILE.with_name("settings.bak.json")):
            try:
                d = json.loads(read_patiently(f))
                if not isinstance(d, dict):
                    raise ValueError("не той вигляд")
                return d
            except FileNotFoundError:
                continue
            except Exception:
                log(f"Файл налаштувань {f.name} пошкоджений — беру запасну копію.")
        return {}


def safe_replace(tmp, dst):
    """os.replace з кількома спробами: у Windows файл може на мить тримати антивірус чи інший процес."""
    for i in range(20):
        try:
            return os.replace(tmp, dst)
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.05)


def read_patiently(f):
    """Текст файлу з кількома спробами: у Windows антивірус чи копіювання можуть на мить його тримати."""
    for i in range(20):
        try:
            return Path(f).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise
        except OSError:
            if i == 19:
                raise
            time.sleep(0.05)


def write_safely(f, text):
    """Запис через тимчасовий файл: якщо комп'ютер вимкнеться посеред запису, старий файл лишиться цілим."""
    f = Path(f)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    safe_replace(tmp, f)


def _save_settings(s):
    """Атомарний запис: спершу тимчасовий файл, потім підміна; попередня версія — у settings.bak.json."""
    E.DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_name("settings.tmp.json")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    if SETTINGS_FILE.exists():
        try:
            shutil.copyfile(SETTINGS_FILE, SETTINGS_FILE.with_name("settings.bak.json"))
        except OSError:
            pass
    safe_replace(tmp, SETTINGS_FILE)


def default_style():
    """Заводський стиль + те, що користувач зберіг як «за замовчуванням»."""
    st = dict(E.DEFAULT_STYLE)
    saved = load_settings().get("style") or {}
    st.update({k: v for k, v in saved.items() if k in E.DEFAULT_STYLE})
    return st


def save_default_style(style):
    with SETTINGS_LOCK:
        s = load_settings()
        s["style"] = {k: v for k, v in (style or {}).items() if k in E.DEFAULT_STYLE}
        _save_settings(s)



def set_setting(key, value):
    with SETTINGS_LOCK:                       # прочитати-змінити-записати — без втручання інших потоків
        s = load_settings()
        s[key] = value
        _save_settings(s)




def pick_file(kind="media"):
    """Вікно Windows «Відкрити файл». Повертає шлях або None."""
    if os.name != "nt" and not HOST["on"]:
        return None
    flt = ("Набори оформлення|*.json|Усі файли|*.*" if kind == "json" else
           "Архів оновлення|*.zip|Усі файли|*.*" if kind == "zip" else
           "Картинки|*.jpg;*.jpeg;*.png;*.webp|Усі файли|*.*" if kind == "image" else
           "Фото і відео|*.jpg;*.jpeg;*.png;*.webp;*.mp4;*.mov;*.mkv;*.webm|Усі файли|*.*")
    if HOST["on"]:
        path = host_ask("file", filter=flt, title="Файл наборів" if kind == "json" else "Архів оновлення" if kind == "zip" else "Вибери файл")
        return path if path and Path(path).is_file() else None
    out = Path(tempfile.gettempdir()) / f"avt_pickf_{os.getpid()}.txt"
    out.unlink(missing_ok=True)
    dst = str(out).replace("'", "''")
    ps = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.OpenFileDialog; "
          f"$d.Filter = '{flt}'; $d.Title = '{'Файл наборів' if kind == 'json' else 'Архів оновлення' if kind == 'zip' else 'Вибери файл'}'; "
          f"if ($d.ShowDialog() -eq 'OK') {{ [IO.File]::WriteAllText('{dst}', $d.FileName, (New-Object Text.UTF8Encoding $false)) }}")
    ps1 = Path(tempfile.gettempdir()) / f"avt_pickf_{os.getpid()}.ps1"
    ps1.write_text(ps, encoding="utf-8-sig")
    subprocess.run(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
                   capture_output=True, creationflags=E.NO_WINDOW, timeout=900)
    try:
        path = out.read_text(encoding="utf-8").strip()
        out.unlink()
    except OSError:
        return None
    return path if path and Path(path).is_file() else None



def cancel_job():
    with LOCK:
        if not JOB["busy"]:
            return
        JOB["cancel"] = True
        stage = JOB["stage"]
    if RENDER_PROC[0]:
        try:
            RENDER_PROC[0].kill()
        except Exception:
            pass
    if stage in ("start", "prepare", "separate", "recognize") or JOB.get("kind") == "batch":
        WORKER.restart()


def template_stats():
    """Які шаблони й набори використовуються найчастіше (за останніми роликами)."""
    from collections import Counter
    c = Counter(r.get("tpl") for r in (load_settings().get("stats_log") or []) if r.get("ok") and r.get("tpl"))
    return c.most_common(8)


def weekly_report(days=7):
    """Звіт за останні дні: скільки роликів, скільки часу, що найповільніше, які були помилки."""
    since = time.time() - days * 86400
    rows = [r for r in (load_settings().get("stats_log") or []) if r.get("t", 0) >= since]
    ok = [r for r in rows if r.get("ok")]
    bad = [r for r in rows if not r.get("ok")]
    avg = lambda k: round(sum(r.get(k, 0) for r in ok) / len(ok), 1) if ok else 0
    per_day = {}
    for r in ok:
        d = time.strftime("%d.%m", time.localtime(r["t"]))
        per_day[d] = per_day.get(d, 0) + 1
    slow = sorted(ok, key=lambda r: -r.get("sec", 0))[:3]
    stages = {"розпізнавання": avg("recog"), "монтаж": avg("render")}
    return {"days": days, "videos": len(ok), "errors": len(bad), "video_s": round(sum(r.get("dur", 0) for r in ok)),
            "avg_sec": avg("sec"), "avg_dur": avg("dur"), "stages": stages,
            "slowest_stage": max(stages, key=stages.get) if ok and any(stages.values()) else "",
            "per_day": per_day, "slow": [{"name": r["name"], "sec": r["sec"]} for r in slow],
            "last_errors": [{"name": r.get("name", ""), "error": r.get("error", ""),
                             "when": time.strftime("%d.%m %H:%M", time.localtime(r["t"]))} for r in bad[-5:]]}


def friendly_error(e):
    text = str(e) or e.__class__.__name__
    if isinstance(e, ModuleNotFoundError):
        text = f"Не встановлена бібліотека {e.name}. {E.FIX_HINT}"
    return {"message": text[:400], "details": traceback.format_exc()[-3000:]}


def start_job(kind, target, req):
    with LOCK:
        if JOB["busy"]:
            return False
        JOB.update(busy=True, kind=kind, stage="start", progress=0.0, message="", error=None,
                   result=None, started=time.time(), cancel=False, batch_i=0, batch_n=1, batch_items=[])
    def run(r):
        awake(True)                                 # поки йде робота — ноутбук не засинає
        try:
            target(r)
        finally:
            awake(False)
            trim_memory()
    threading.Thread(target=run, args=(req,), daemon=True).start()
    return True


def awake(on):
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if on else 0))
    except Exception:
        pass


# =============================================================== files ==
_FID_BY_PATH = {}


def register_file(path, kind, **info):
    """Той самий файл — той самий номер: раніше кожен показ списку роликів додавав сотні нових записів (пам'ять росла)."""
    key = (str(path), kind)
    fid = _FID_BY_PATH.get(key)
    if not fid or FILES.get(fid, {}).get("path") != str(path):
        fid = uuid.uuid4().hex[:12]
        _FID_BY_PATH[key] = fid
    FILES[fid] = {"id": fid, "path": str(path), "kind": kind, **info}
    return fid




TRASH_NAME = ".Кошик"     # видалені ролики лежать тут 7 днів (див. extras.py)
TRASH_DAYS = 7


# ============================================================ стан вікна і трею ==
URL = [""]
TRAY = {"proc": None, "hidden": False, "hidden_at": 0.0, "told": False, "balloon": ""}
HIDE_AFTER = 120         # с без сигналу від вікна (якщо вікно не встигло попрощатись) — вважаємо, що його закрили
SLEEP_AFTER = 30         # с у фоні без роботи — вивантажуємо розпізнавання
