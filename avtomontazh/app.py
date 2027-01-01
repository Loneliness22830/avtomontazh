# -*- coding: utf-8 -*-
"""
Автомонтаж — запуск програми.
Піднімає маленький локальний сервер (тільки на цьому комп'ютері) і відкриває вікно програми
через вбудований у Windows Edge (режим окремого вікна, без вкладок).

Код розкладено по файлах:
  core.py        — спільна основа: журнал, налаштування, стан роботи, процес розпізнавання
  library.py     — бібліотека пісень
  production.py  — створення і редагування ролика
  extras.py      — кошик, еталони, самоперевірка, оновлення з архіву та інше додаткове
  rqueue.py      — фонова черга роликів
  server.py      — запити від вікна програми
  updates.py     — оновлення з інтернету
  desktop.py     — вікно, значок у треї, запуск і закриття
  remote.py, qr.py — пульт для телефона в домашній мережі
  engine.py, lyric.py, falign.py, worker.py — розпізнавання і малювання відео
"""
import os
import sys
from pathlib import Path

# Журнал програма веде сама (запускач більше не перенаправляє вивід через cmd у файли, які друга копія
# не могла відкрити, поки перша працює у треї). Файл відкривається на дописування і не блокується.
if os.environ.get("AVT_LOG_FILE"):
    try:
        _lf = open(os.environ["AVT_LOG_FILE"], "a", encoding="utf-8", buffering=1, errors="replace")
        sys.stdout = sys.stderr = _lf
        try:                                         # і те, що пишуть бібліотеки напряму, — теж у журнал
            os.dup2(_lf.fileno(), 1)
            os.dup2(_lf.fileno(), 2)
        except OSError:
            pass
    except Exception:
        pass

MODULE_VERSION = "120"
APP_NAME = "1.2.2"                                   # версія для людини (така сама, як у core.py)
PARTS = ("core", "library", "production", "extras", "rqueue", "server", "desktop", "remote", "qr", "updates")


def _undo_update(err):
    """Щойно поставлене оновлення не запустилось — повертаємо попередню версію і запускаємо її.
    Тут немає жодного звернення до інших файлів програми: зламаним може бути будь-який з них."""
    import json
    import shutil
    import subprocess
    d = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Avtomontazh"
    prev, flag, app = d / "попередня версія", d / "after_update.txt", Path(__file__).resolve().parent
    if not flag.exists() or not (prev / "version.txt").exists() or os.environ.get("AVT_UNDONE"):
        return False
    try:
        flag.unlink()                                    # друга спроба вже не повинна сюди потрапити
        for f in prev.rglob("*"):
            rel = f.relative_to(prev)
            if f.is_file() and str(rel) not in ("version.txt", "new_files.txt"):
                (app / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, app / rel)
        if (prev / "new_files.txt").exists():
            for rel in (prev / "new_files.txt").read_text(encoding="utf-8").splitlines():
                if rel.strip():
                    (app / rel.strip()).unlink(missing_ok=True)
        old = (prev / "version.txt").read_text(encoding="utf-8").strip()
        try:
            u = json.loads((d / "updates.json").read_text(encoding="utf-8"))
        except Exception:
            u = {}
        u["failed"] = {"version": APP_NAME, "back": old, "error": err[-1500:]}
        u["skip"] = MODULE_VERSION                       # цю версію більше не пропонуємо, наступну — так
        (d / "updates.json").write_text(json.dumps(u, ensure_ascii=False, indent=1), encoding="utf-8")
        shutil.rmtree(prev, ignore_errors=True)
        print(f"Версія {APP_NAME} не запустилась — повернуто версію {old}.\n{err}", file=sys.stderr, flush=True)
        try:                                             # звільняємо позначку «програма вже запущена»
            import ctypes
            m = getattr(sys.modules.get("desktop"), "_MUTEX", [None])[0]
            if m:
                ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(m))
        except Exception:
            pass
    except Exception as e:
        print(f"Не вдалось повернути попередню версію: {e}", file=sys.stderr, flush=True)
        return False
    code = subprocess.run([sys.executable, *(["-X", "utf8"] if os.name == "nt" else []), str(app / "app.py"), *sys.argv[1:]],
                          env={**os.environ, "AVT_UNDONE": "1"}, creationflags=0x08000000 if os.name == "nt" else 0).returncode
    os._exit(code)


def _fail(err):
    """Програма не запустилась — пишемо причину у файл і показуємо вікно з помилкою."""
    _undo_update(err)
    d = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Avtomontazh"
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / "start_error.txt").write_text(err, encoding="utf-8")
    except Exception:
        pass
    try:
        print("Програма не запустилась:\n" + err, file=sys.stderr, flush=True)
    except Exception:
        pass
    if os.name == "nt" and not os.environ.get("AVT_LOG_FILE"):     # з exe вікно з помилкою покаже сам запускач
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, "Програма не запустилась.\n\n" + err[-1200:] +
                                         "\n\nТекст помилки також у %LOCALAPPDATA%\\Avtomontazh\\start_error.txt",
                                         "Автомонтаж", 0x10)
    sys.exit(1)


if __name__ == "__main__":
    missing = [p + ".py" for p in PARTS if not (Path(__file__).with_name(p + ".py")).exists()]
    if missing:
        _fail("Бракує файлів програми: " + ", ".join(missing) + ".\nРозпакуй останній архів оновлення повністю в папку програми.")
    try:
        import importlib
        mods = [importlib.import_module(p) for p in PARTS]
        import core
        for m in mods:                               # усі частини програми мають бути з одного архіву
            if str(getattr(m, "MODULE_VERSION", "")) != MODULE_VERSION:
                core.FILE_WARNINGS.append(f"Файл {m.__name__}.py не тієї версії — заміни його на файл з останнього архіву.")
        from desktop import main
    except Exception:
        import traceback
        _fail(traceback.format_exc())
    try:
        main()
    except Exception:
        import traceback
        err = traceback.format_exc()
        try:
            import core
            core.log("Програма не запустилась:\n" + err)
        except Exception:
            pass
        _fail(err)
