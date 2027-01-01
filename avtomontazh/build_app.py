# -*- coding: utf-8 -*-
"""
Автомонтаж — збирання окремої програми.

  «Зібрати програму.bat»  → python build_app.py          готова програма в %LOCALAPPDATA%\\Programs\\Avtomontazh:
                                                          власний Avtomontazh.exe, власний Python, FFmpeg, ярлики.
  «build_exe.bat»         → python build_app.py --here    лише власне вікно (exe) у цій самій папці, без копіювання.

Стара копія не змінюється. Нова збирається поруч, перевіряється і лише тоді стає на місце — якщо щось піде не так,
усе лишається, як було.
"""
MODULE_VERSION = "119"
APP_NAME = "1.2.1"
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Avtomontazh"
TARGET = Path(os.environ.get("AVT_BUILD_DIR") or (DATA.parent / "Programs" / "Avtomontazh"))
LOG = DATA / "build_log.txt"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
HOST_FILES = ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll")

# зі стандартної бібліотеки Python програмі не потрібне
LIB_SKIP = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "site-packages", "venv", "msilib"}
DLL_SKIP = ("_tkinter", "tcl86", "tk86", "_test", "_ctypes_test")
# з бібліотек — лише те, що точно потрібне тільки розробникам (заголовки C++, статичні бібліотеки)
PKG_SKIP = {"pip", "PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6", "PyQt5", "PyQt6", "PyInstaller", "webview"}
PKG_SKIP_IN = {"torch": {"include", "share", "test"}}
APP_SKIP = {"venv", "runtime", "bin", "models", "setup", "_setup", "__pycache__", "launcher.cs", "install.bat", "check_python.py", "Avtomontazh.exe",
            "Автомонтаж.bat", "Зібрати програму.bat", "build_exe.bat", "installed.txt", ".git"}


class Stop(Exception):
    """Зрозуміла причина, чому не вийшло."""


def say(msg="", end="\n"):
    print(msg, end=end, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + str(msg).strip("\r") + "\n")
    except OSError:
        pass


def size_mb(p):
    return sum(f.stat().st_size for f in Path(p).rglob("*") if f.is_file()) / 2 ** 20


def unblock(p):
    """Знімає з файлу позначку «завантажено з інтернету»: з нею .NET відмовляється вантажити бібліотеки."""
    if os.name == "nt":
        try:
            os.remove(str(p) + ":Zone.Identifier")
        except OSError:
            pass


# ============================================================ власне вікно (exe) ==
def find_csc():
    if os.environ.get("AVT_CSC"):
        return os.environ["AVT_CSC"]
    win = os.environ.get("WINDIR", r"C:\Windows")
    for d in ("Framework64", "Framework"):
        c = Path(win) / "Microsoft.NET" / d / "v4.0.30319" / "csc.exe"
        if c.exists():
            return str(c)
    return None


def compile_host(app_dir, out):
    """Компілює host/host.cs вбудованим у Windows компілятором. out — куди покласти exe."""
    h = Path(app_dir) / "host"
    miss = [n for n in ("host.cs", "app.manifest", *HOST_FILES) if not (h / n).exists()]
    if miss:
        raise Stop("У папці host бракує файлів: " + ", ".join(miss) + ". Розпакуй архів оновлення повністю.")
    csc = find_csc()
    if not csc:
        raise Stop("У Windows не знайдено компілятор .NET Framework 4 (csc.exe). Увімкни «.NET Framework 4.8» у «Компоненти Windows».")
    for n in HOST_FILES:
        unblock(h / n)
    out = Path(out)
    out.unlink(missing_ok=True)
    cmd = [csc, "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
           f"/win32manifest:{h / 'app.manifest'}", "/r:System.dll", "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll",
           "/r:System.Web.Extensions.dll", f"/r:{h / HOST_FILES[0]}", f"/r:{h / HOST_FILES[1]}", f"/out:{out}"]
    if (Path(app_dir) / "icon.ico").exists():
        cmd.append(f"/win32icon:{Path(app_dir) / 'icon.ico'}")
    r = subprocess.run(cmd + [str(h / "host.cs")], capture_output=True, creationflags=NO_WINDOW)
    text = b"\n".join(x for x in (r.stdout, r.stderr) if x).decode("utf-8", "replace").strip()
    if r.returncode or not out.exists():
        raise Stop("Не вдалось зібрати Avtomontazh.exe:\n" + text[-1500:])
    for n in HOST_FILES:                                  # бібліотеки вікна мають лежати поруч з exe
        dst = out.parent / n
        try:
            if not dst.exists() or dst.read_bytes() != (h / n).read_bytes():
                dst.write_bytes((h / n).read_bytes())
        except PermissionError:                           # їх саме тримає відкрите вікно програми — нехай лишаються старі
            pass


def swap_host(app_dir):
    """Оновлення замінило host.cs: збирає новий exe і ставить на місце поточного (діє з наступного запуску програми)."""
    app_dir = Path(app_dir)
    exe, new, old = app_dir / "Avtomontazh.exe", app_dir / "Avtomontazh.new.exe", app_dir / "Avtomontazh.old.exe"
    compile_host(app_dir, new)
    try:
        old.unlink(missing_ok=True)
        if exe.exists():
            os.replace(exe, old)                          # запущений exe не можна замінити, але можна перейменувати
        os.replace(new, exe)
    except OSError:
        if not exe.exists() and old.exists():
            os.replace(old, exe)
        raise


# ============================================================ копіювання ==
def copy_list(files, label):
    """files: [(звідки, куди)]. Копіює в кілька потоків і показує відсотки."""
    total = sum(s for *_, s in files) or 1
    done, lock, shown, t0 = [0], threading.Lock(), [-1], time.time()
    for d in {b.parent for _, b, _ in files}:
        d.mkdir(parents=True, exist_ok=True)

    def one(x):
        a, b, s = x
        for i in range(4):                                # антивірус на мить може тримати файл
            try:
                shutil.copy2(a, b)
                break
            except PermissionError:
                if i == 3:
                    raise
                time.sleep(0.3)
        with lock:
            done[0] += s
            p = int(done[0] * 100 / total)
            if p != shown[0]:
                shown[0] = p
                print(f"\r   {label}: {p}% ", end="", flush=True)
    with ThreadPoolExecutor(6) as ex:
        for _ in ex.map(one, files):
            pass
    print("\r", end="")
    say(f"   {label}: готово, {total / 2 ** 20:.0f} МБ за {time.time() - t0:.0f} с")


def walk(src, dst, skip_dir=lambda rel: False, skip_file=lambda rel: False):
    out = []
    src, dst = Path(src), Path(dst)
    for root, dirs, files in os.walk(src):
        r = Path(root).relative_to(src)
        dirs[:] = [d for d in dirs if not skip_dir((r / d).as_posix())]
        for f in files:
            rel = (r / f).as_posix()
            if not skip_file(rel):
                p = Path(root) / f
                try:
                    out.append((p, dst / rel, p.stat().st_size))
                except OSError:
                    pass
    return out


def runtime_files(dst):
    """Власний Python програми: сам Python + бібліотеки з venv, без зайвого."""
    base = Path(sys.base_prefix)
    if not (base / "python.exe").exists() or not (base / "Lib" / "os.py").exists():
        raise Stop(f"Не знайдено встановлений Python ({base}).")
    files = [(f, dst / f.name, f.stat().st_size) for f in base.iterdir()
             if f.is_file() and (f.name.lower() in ("python.exe", "pythonw.exe", "license.txt") or
                                 (f.suffix.lower() == ".dll" and not f.name.lower().startswith(("tcl", "tk"))))]
    files += walk(base / "Lib", dst / "Lib", lambda r: r.split("/")[0] in LIB_SKIP)
    if (base / "DLLs").is_dir():
        files += walk(base / "DLLs", dst / "DLLs", skip_file=lambda r: r.lower().startswith(DLL_SKIP))
    if (base / "Library" / "bin").is_dir():               # Python з conda тримає свої dll тут
        files += [(f, dst / f.name, f.stat().st_size) for f in (base / "Library" / "bin").glob("*.dll")
                  if not f.name.lower().startswith(("tcl", "tk"))]
    site = Path(sys.prefix) / "Lib" / "site-packages"

    def sd(r):
        p = r.split("/")
        return (p[0] in PKG_SKIP or (len(p) == 1 and p[0].split("-")[0] in PKG_SKIP) or
                (len(p) == 2 and p[1] in PKG_SKIP_IN.get(p[0], ())))

    def sf(r):
        return r.lower().endswith((".lib", ".pdb"))
    return files + walk(site, dst / "Lib" / "site-packages", sd, sf)


def write_pth(rt):
    """Python програми дивиться лише у власні папки: ні інші встановлені Python, ні змінні PYTHON* на нього не впливають."""
    n = f"python{sys.version_info[0]}{sys.version_info[1]}._pth"
    (rt / n).write_text("..\nLib\nDLLs\nLib\\site-packages\nimport site\n", encoding="utf-8")


def copy_ffmpeg(dst):
    """ffmpeg.exe і ffprobe.exe — поруч з програмою."""
    dst.mkdir(parents=True, exist_ok=True)
    ok = 0
    for n in ("ffmpeg", "ffprobe"):
        src = HERE / "bin" / (n + ".exe")
        src = src if src.exists() else Path(shutil.which(n) or "")
        if not src.is_file():
            continue
        src = src.resolve()                               # winget кладе в PATH лише посилання на справжній файл
        shutil.copy2(src, dst / (n + ".exe"))
        for d in src.parent.glob("*.dll"):                # збірка з окремими dll
            if d.name.lower().startswith(("av", "sw", "postproc")):
                shutil.copy2(d, dst / d.name)
        try:
            r = subprocess.run([str(dst / (n + ".exe")), "-version"], capture_output=True, creationflags=NO_WINDOW, timeout=60)
            ok += r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    if ok < 2:                                            # «ярлик» замість справжнього файлу (scoop, choco) — лишається той, що в системі
        shutil.rmtree(dst, ignore_errors=True)
    return ok == 2


# ============================================================ перевірка, ярлики, запуск ==
CHECK = r"""
import json, os, sys
os.environ['AVT_NO_WINDOW'] = '1'
out = {'exe': sys.executable}
root = os.path.normcase(os.path.dirname(os.path.dirname(sys.executable)))
out['outside'] = [p for p in sys.path if p and not os.path.normcase(os.path.abspath(p)).startswith(root)]
import extras
out['test'] = extras.selftest()
from core import WORKER
try:
    WORKER.proc.kill()
except Exception:
    pass
print('@@' + json.dumps(out, ensure_ascii=True), flush=True)
os._exit(0)
"""


LIBS = ("numpy", "PIL.Image", "faster_whisper", "torch", "torchaudio", "demucs.apply", "demucs.pretrained")


def import_ok(py, cwd, m):
    """Чи вантажиться бібліотека цим Python — в окремому процесі, щоб аварія однієї не зірвала перевірку інших."""
    try:
        r = subprocess.run([str(py), "-X", "utf8", "-c", f"import {m}"], cwd=str(cwd), capture_output=True, stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, timeout=300)
        return "" if r.returncode == 0 else (r.stderr.decode("utf-8", "replace").strip().splitlines() or [f"код {r.returncode}"])[-1][:300]
    except subprocess.TimeoutExpired:
        return "не відповідає 5 хвилин"


def check_libs(d):
    bad = []
    for m in LIBS:
        print(f"\r   Бібліотеки: {m}…            ", end="", flush=True)
        e = import_ok(d / "runtime" / "python.exe", d, m)
        # не працювала і в старій папці (torchaudio потрібна не всім) — не привід зупинятись
        if e and not import_ok(sys.executable, HERE, m):
            bad.append((m, e))
        elif e:
            say(f"\r   Бібліотека {m} не працює і в старій папці — пропускаю")
    print("\r", end="")
    return bad


def check_build(d):
    r = subprocess.run([str(d / "runtime" / "python.exe"), "-X", "utf8", "-c", CHECK], cwd=str(d), capture_output=True,
                       stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=900)
    text = r.stdout.decode("utf-8", "replace")
    line = next((x for x in reversed(text.splitlines()) if x.startswith("@@")), None)
    if not line:
        raise Stop("Зібрана програма не запускається:\n" + (r.stderr.decode("utf-8", "replace") or text)[-1500:])
    return json.loads(line[2:])


def powershell(code):
    import base64
    enc = base64.b64encode(code.encode("utf-16-le")).decode()
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                       capture_output=True, creationflags=NO_WINDOW, timeout=60)
    return r.returncode == 0


def shortcuts(d, menu=True, desktop=True):
    exe = str(d / "Avtomontazh.exe").replace("'", "''")
    places = (["[Environment]::GetFolderPath('Desktop')"] if desktop else []) + (["[Environment]::GetFolderPath('Programs')"] if menu else [])
    code = "$ErrorActionPreference='Stop'; $w=New-Object -ComObject WScript.Shell; " + "".join(
        f"$s=$w.CreateShortcut((Join-Path ({p}) 'Avtomontazh.lnk')); $s.TargetPath='{exe}'; $s.Arguments=''; "
        f"$s.WorkingDirectory='{str(d).replace(chr(39), chr(39) * 2)}'; $s.IconLocation='{exe},0'; $s.Description='Автомонтаж'; $s.Save(); " for p in places)
    try:
        return powershell(code)
    except Exception:
        return False


def register(d):
    """Запис у «Програми та засоби» — щоб програму можна було видалити, як будь-яку іншу."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Avtomontazh") as k:
        for n, v in (("DisplayName", "Автомонтаж"), ("DisplayVersion", APP_NAME), ("Publisher", "Автомонтаж"),
                     ("InstallLocation", str(d)), ("DisplayIcon", str(d / "Avtomontazh.exe")),
                     ("UninstallString", f'"{d / "Avtomontazh.exe"}" --uninstall')):
            winreg.SetValueEx(k, n, 0, winreg.REG_SZ, v)
        for n, v in (("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", int(size_mb(d) * 1024))):
            winreg.SetValueEx(k, n, 0, winreg.REG_DWORD, v)


def stop_running():
    """Відкрита програма тримає свої файли — просимо її закритись."""
    from urllib.request import Request, urlopen
    try:
        port = int((DATA / "port.txt").read_text())
        with urlopen(f"http://127.0.0.1:{port}/api/status", timeout=3) as r:
            if json.load(r).get("busy"):
                raise Stop("Програма саме робить ролик. Дочекайся, поки він буде готовий, і запусти збирання ще раз.")
        urlopen(Request(f"http://127.0.0.1:{port}/api/quit", data=b"{}", method="POST"), timeout=4).read()
        say("   Закриваю відкриту програму…")
        for _ in range(40):
            time.sleep(0.5)
            try:
                urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1).read()
            except Exception:
                break
        time.sleep(2)
    except Stop:
        raise
    except Exception:
        pass


def move_dir(a, b):
    for i in range(20):
        try:
            return os.replace(a, b)
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.5)


def build():
    t0 = time.time()
    say("==== Автомонтаж: збираю окрему програму ====")
    say(f"Звідки: {HERE}\nКуди:   {TARGET}\n")
    if TARGET.resolve() == HERE.resolve():
        raise Stop("Це вже готова програма. Збирати її треба зі старої папки (там, де є venv).")
    say("1/6  Перевіряю, чи все на місці")
    need = ("app.py", "core.py", "server.py", "desktop.py", "engine.py", "worker.py", "ui/index.html", "ui/studio.css", "ui/studio.js", "ui/batch.css", "ui/batch.js", "fonts", "host/host.cs")
    miss = [n for n in need if not (HERE / n).exists()]
    if miss:
        raise Stop("Бракує файлів: " + ", ".join(miss) + ". Розпакуй архів оновлення в папку програми повністю, із заміною файлів.")
    import importlib.util as iu
    if iu.find_spec("PIL") is None:
        say("   Доставляю бібліотеку Pillow…")
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pillow"], creationflags=NO_WINDOW)
    miss = [n for n in ("numpy", "torch", "demucs", "faster_whisper") if iu.find_spec(n) is None]
    if miss:
        raise Stop("Не встановлено бібліотеки: " + ", ".join(miss) + ". Запусти install.bat, а потім збирання ще раз.")
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    new, old = TARGET.with_name(TARGET.name + ".new"), TARGET.with_name(TARGET.name + ".old")
    for d in (new, old):
        shutil.rmtree(d, ignore_errors=True)
    rt = runtime_files(new / "runtime")
    app = walk(HERE, new, lambda r: r.split("/")[-1] in APP_SKIP or r.split("/")[-1] == "__pycache__",
               lambda r: r in APP_SKIP or r.startswith("Оновлення") or r.lower().endswith((".zip", ".log")) or r in HOST_FILES)
    want = (sum(s for *_, s in rt) + sum(s for *_, s in app)) / 2 ** 30 + 0.8
    free = shutil.disk_usage(TARGET.parent).free / 2 ** 30
    say(f"   Потрібно місця: {want:.1f} ГБ, вільно: {free:.1f} ГБ")
    if free < want + 0.5:
        raise Stop(f"На диску замало місця: потрібно ще приблизно {want + 0.5 - free:.1f} ГБ.")
    try:
        say("2/6  Копіюю власний Python і бібліотеки (найдовша частина)")
        copy_list(rt, "Python і бібліотеки")
        write_pth(new / "runtime")
        say("3/6  Копіюю програму і FFmpeg")
        copy_list(app, "Програма")
        ff = copy_ffmpeg(new / "bin")
        say("   FFmpeg: " + ("всередині програми" if ff else "лишається той, що встановлений у Windows"))
        say("4/6  Збираю Avtomontazh.exe")
        compile_host(new, new / "Avtomontazh.exe")
        (new / "installed.txt").write_text(f"Автомонтаж {APP_NAME}\nЗібрано {time.strftime('%d.%m.%Y %H:%M')} з {HERE}\n", encoding="utf-8")
        say("5/6  Перевіряю зібрану програму (шаблони, відео, розпізнавання)")
        lost = check_libs(new)
        if lost:
            raise Stop("У зібраній програмі не працюють бібліотеки:\n" + "\n".join(f"  {m}: {e}" for m, e in lost))
        say("   Бібліотеки: усе на місці")
        res = check_build(new)
        for i in res["test"]:
            say(f"   {'✓' if i['ok'] else '✗'} {i['name']}: {i['msg']}")
        bad = [i["name"] for i in res["test"] if not i["ok"] and i["name"] not in ("Моделі", "Місце і пам'ять")]
        if bad:
            raise Stop("Перевірка не пройшла: " + ", ".join(bad))
        say("6/6  Ставлю на місце, створюю ярлики")
        stop_running()
        if TARGET.exists():
            move_dir(TARGET, old)
        try:
            move_dir(new, TARGET)
        except OSError:
            if old.exists() and not TARGET.exists():
                move_dir(old, TARGET)
            raise
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)
        raise
    shutil.rmtree(old, ignore_errors=True)
    if not shortcuts(TARGET):
        say(f"   Ярлик не створився — запускай {TARGET / 'Avtomontazh.exe'}")
    try:
        register(TARGET)
    except Exception as e:
        say(f"   Запис у «Програми та засоби» не створився: {e}")
    say(f"\n==== Готово за {(time.time() - t0) / 60:.1f} хв. Програма займає {size_mb(TARGET) / 1024:.1f} ГБ ====")
    say("Ярлик Avtomontazh — на робочому столі та в меню «Пуск». Відкриваю програму…")
    launch(TARGET)


def launch(d):
    if not os.environ.get("AVT_NO_WINDOW"):
        subprocess.Popen([str(d / "Avtomontazh.exe")], cwd=str(d), close_fds=True)


def here():
    say("==== Збираю Avtomontazh.exe у цій папці ====")
    stop_running()
    swap_host(HERE)
    if not shortcuts(HERE, menu=False):
        say("Ярлик на робочому столі не оновився — запускай Avtomontazh.exe з цієї папки.")
    say(f"Готово: {HERE / 'Avtomontazh.exe'}")
    launch(HERE)


if __name__ == "__main__":
    try:
        LOG.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        here() if "--here" in sys.argv else build()
    except Stop as e:
        say(f"\n[!] {e}\n\nСтара програма працює, як і раніше. Подробиці: {LOG}")
        sys.exit(1)
    except Exception:
        import traceback
        say("\n[!] Несподівана помилка:\n" + traceback.format_exc() + f"\nСтара програма працює, як і раніше. Надішли мені скриншот цього вікна або файл {LOG}")
        sys.exit(1)
