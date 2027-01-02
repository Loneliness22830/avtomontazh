# -*- coding: utf-8 -*-
"""
Автомонтаж — оновлення з інтернету.

Як це працює: у відкритій папці проєкту на GitHub лежить latest.json — номер останньої версії, що в ній нового
і список файлів з контрольними сумами (SHA-256). Програма зчитує його при запуску й раз на 6 годин. Якщо вийшла
новіша версія — пропонує її. Завантажуються лише ті файли, що змінились; кожен звіряється з контрольною сумою,
і тільки коли всі на місці, вони замінюють старі (стара версія зберігається — її можна повернути).
Нічого про користувача, його пісні чи ролики нікуди не надсилається.
"""
from concurrent.futures import ThreadPoolExecutor

from core import *
from extras import *
from rqueue import QUEUE, queue_save

MODULE_VERSION = "121"

REPO = "Loneliness22830/avtomontazh"
# звідки брати файли: GitHub, а якщо він недоступний — його дзеркало. Вміст однаково звіряється з контрольними сумами
SOURCES = [f"https://raw.githubusercontent.com/{REPO}/{{ref}}/{{path}}", f"https://cdn.jsdelivr.net/gh/{REPO}@{{ref}}/{{path}}"]
if os.environ.get("AVT_UPDATE_URL"):                   # для перевірки на своєму комп'ютері
    SOURCES = [os.environ["AVT_UPDATE_URL"]]
LIBS = 1                                               # набір бібліотек; якщо новій версії треба новіший — потрібен інсталятор
EVERY = 6 * 3600
UPD_FILE = E.DATA_DIR / "updates.json"
UPD_DIR = E.DATA_DIR / "оновлення"
MAX_FILE = 60 * 2 ** 20

_LK = threading.RLock()
# стан завантаження: "" — нічого, load — завантажується, wait — чекає, поки доробиться ролик, put — ставиться, done, error
UPJ = {"state": "", "done": 0, "total": 0, "msg": "", "version": "", "cancel": False}
UPS = {"checking": False, "error": "", "d": None}


class UpdateError(Exception):
    """Помилка зі зрозумілим текстом — його показуємо як є."""


def ver_key(v):
    """«75», «75.1» → порівнюване число."""
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4]) or (0,)


def _load():
    if UPS["d"] is None:
        try:
            UPS["d"] = json.loads(UPD_FILE.read_text(encoding="utf-8"))
        except Exception:
            UPS["d"] = {}
    return UPS["d"]


def _save(**kw):
    with _LK:
        d = _load()
        d.update(kw)
        try:
            tmp = UPD_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            safe_replace(tmp, UPD_FILE)
        except OSError as e:
            log(f"Не вдалось зберегти стан оновлень: {e}")


# ============================================================ мережа ==
_CTX = [None]


def _ctx(again=False):
    """Сертифікати Windows; якщо їм чогось бракує — набір, що йде з програмою (certifi)."""
    import ssl
    if again:
        try:
            import certifi
            _CTX[0] = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            pass
    if _CTX[0] is None:
        _CTX[0] = ssl.create_default_context()
    return _CTX[0]


def _get(url, limit, on=None, timeout=15, accept=""):
    """Завантажує в пам'ять. on(байтів) — для відсотків і скасування."""
    from urllib.error import URLError
    import ssl
    req = Request(url, headers={"User-Agent": f"Avtomontazh/{APP_VERSION}", "Cache-Control": "no-cache", **({"Accept": accept} if accept else {})})
    for again in (False, True):
        try:
            r = urlopen(req, timeout=timeout, context=_ctx(again) if url.startswith("https") else None)
            break
        except URLError as e:
            if again or not isinstance(e.reason, ssl.SSLCertVerificationError):
                raise
    with r:
        want = int(r.headers.get("Content-Length") or 0)
        out, n = [], 0
        while True:
            b = r.read1(65536)
            if not b:
                break
            n += len(b)
            if n > limit:
                raise UpdateError("Файл завантажився пошкодженим. Програма працює як раніше — спробуй ще раз.")
            out.append(b)
            if on:
                on(len(b))
        if want and n != want and not r.headers.get("Content-Encoding"):
            raise UpdateError("Зв'язок обірвався посеред завантаження. Програма працює як раніше — спробуй ще раз.")
    return b"".join(out)


def _from(ref, path, limit, check=None, on=None, tries=2):
    """Файл проєкту: спершу з GitHub, потім із дзеркала. check(вміст) — перевірка, що це саме той файл."""
    from urllib.parse import quote
    err = None
    for k in range(tries):
        for src in SOURCES:
            got = [0]

            def step(n):
                got[0] += n
                if on:
                    on(n)
            try:
                data = _get(src.format(ref=ref, path=quote(path)), limit, step)
                if check:
                    check(data)
                return data
            except UpdateCancelled:
                raise
            except Exception as e:
                err = e
                if on and got[0]:
                    on(-got[0])                        # ця спроба не вдалась — відсотки назад
        if k + 1 < tries:
            time.sleep(1.5)
    raise err or UpdateError("Немає звідки завантажити оновлення.")


class UpdateCancelled(Exception):
    pass


def _net_text(e):
    from urllib.error import HTTPError
    if isinstance(e, HTTPError):
        return "Сервер оновлень відповів помилкою %d — спробуй пізніше." % e.code
    if isinstance(e, UpdateError):
        return str(e)
    if isinstance(e, OSError):
        return "Немає зв'язку із сервером оновлень. Перевір інтернет і спробуй ще раз."
    return "Не вдалось перевірити оновлення: " + str(e)[:160]


# ============================================================ перевірка ==
def _name(x):
    """Назва версії для людини («1.0.0»); у старих записах її немає — тоді це сам номер збірки."""
    n = str(x.get("name") or "")
    return n if re.fullmatch(r"\d+(\.\d+){0,3}", n) else str(x.get("version", ""))[:12]


def _clean(m):
    """latest.json: беремо лише те, що очікуємо, і в очікуваному вигляді."""
    if m.get("app") != "avtomontazh" or not re.fullmatch(r"\d+(\.\d+){0,2}", str(m.get("version", ""))):
        raise UpdateError("Список оновлень має незрозумілий вигляд — спробуй пізніше.")
    if not re.fullmatch(r"[0-9a-f]{40}", str(m.get("commit", ""))):
        raise UpdateError("У списку оновлень бракує адреси файлів — спробуй пізніше.")
    files = {}
    for rel, f in (m.get("files") or {}).items():
        if not upd_path_ok(rel) or not re.fullmatch(r"[0-9a-f]{64}", str(f.get("sha256", ""))) or not 0 <= int(f["size"]) <= MAX_FILE:
            raise UpdateError(f"У списку оновлень дивний файл «{str(rel)[:60]}» — оновлення не ставлю.")
        files[rel] = {"sha256": f["sha256"], "size": int(f["size"])}
    if "app.py" not in files:
        raise UpdateError("Список файлів оновлення неповний — спробуй пізніше.")
    hist = []
    for h in (m.get("history") or [])[:30]:
        hist.append({"version": str(h.get("version", ""))[:12], "name": _name(h), "date": str(h.get("date", ""))[:10],
                     "news": [[str(a)[:120], str(b)[:600]] for a, b in (h.get("news") or [])[:12]]})
    s = m.get("setup") or {}
    setup = None
    if re.fullmatch(r"[0-9a-f]{40}", str(s.get("commit", ""))) and re.fullmatch(r"[0-9a-f]{64}", str(s.get("sha256", ""))) \
            and re.fullmatch(r"[\w./-]+\.exe", str(s.get("path", ""))) and ".." not in s["path"]:
        setup = {"commit": s["commit"], "path": s["path"], "sha256": s["sha256"], "size": int(s.get("size") or 0)}
    return {"version": str(m["version"]), "name": _name(m), "date": str(m.get("date", ""))[:10], "commit": m["commit"], "libs": int(m.get("libs") or 1),
            "files": files, "remove": [r for r in (m.get("remove") or []) if upd_path_ok(r)][:200], "history": hist, "setup": setup}


def changed_files(m):
    """Які файли справді відрізняються від тих, що вже стоять."""
    out = {}
    for rel, f in m["files"].items():
        cur = E.APP_DIR / rel
        try:
            same = cur.stat().st_size == f["size"] and hashlib.sha256(cur.read_bytes()).hexdigest() == f["sha256"]
        except OSError:
            same = False
        if not same:
            out[rel] = f
    return out


def _head():
    """Найсвіжіший стан проєкту. Файл за назвою гілки GitHub тримає в кеші до 5 хвилин (а дзеркало — до 12 годин), тож щойно
    викладену версію не було видно; за точним номером стану завжди віддається те, що треба. Не вийшло — питаємо по-старому."""
    if os.environ.get("AVT_UPDATE_URL"):
        return ""
    try:
        h = _get(f"https://api.github.com/repos/{REPO}/commits/main", 4096, timeout=8, accept="application/vnd.github.sha").decode("ascii").strip()
        return h if re.fullmatch(r"[0-9a-f]{40}", h) else ""
    except Exception:
        return ""


def check_updates(force=False):
    """Зчитує latest.json. Повертає True, якщо вийшла новіша версія."""
    with _LK:
        if UPS["checking"]:
            return False
        UPS["checking"] = True
    try:
        raw = _from(_head() or "main", "latest.json", 2 ** 20, lambda b: json.loads(b.decode("utf-8")), tries=2 if force else 1)
        m = _clean(json.loads(raw.decode("utf-8")))
        m["bytes"] = sum(f["size"] for f in changed_files(m).values()) if ver_key(m["version"]) > ver_key(APP_VERSION) else 0
        old = (_load().get("latest") or {}).get("version")
        _save(latest=m, last=time.time())
        UPS["error"] = ""
        new = ver_key(m["version"]) > ver_key(APP_VERSION)
        if new and old != m["version"]:
            log(f"Вийшла версія {_name(m)} (зараз {APP_NAME}).")
        return new
    except Exception as e:
        UPS["error"] = _net_text(e)
        if force:
            log(f"Перевірка оновлень: {type(e).__name__}: {e}")
        return False
    finally:
        UPS["checking"] = False


def update_watch():
    """Перевірка при запуску і далі раз на 6 годин (програма може днями висіти біля годинника)."""
    time.sleep(float(os.environ.get("AVT_UPDATE_DELAY") or 5))
    for d in UPD_DIR.iterdir() if UPD_DIR.is_dir() else ():       # завантажене для версій, які вже стоять, більше не потрібне
        if ver_key(d.name) <= ver_key(APP_VERSION):
            shutil.rmtree(d, ignore_errors=True)
    _register_version()
    first, told = True, ""
    while True:
        d = _load()
        if d.get("auto", True) and (first or time.time() - float(d.get("last") or 0) >= EVERY):
            if check_updates() and not first and not HOST["window"]:
                v = _load()["latest"]["version"]        # вікно закрите, програма біля годинника — підказка Windows
                if v != told and v != d.get("skip"):
                    told, TRAY["balloon"] = v, f"Вийшла версія {_name(_load()['latest'])}. Відкрий програму, щоб оновити."
            first = False
        time.sleep(300)


def _register_version():
    """«Встановлені програми» у Windows мають показувати справжню версію, а не ту, що поставив інсталятор."""
    f = E.APP_DIR / "installed.txt"
    try:
        t = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
        if t and t[0] != f"Автомонтаж {APP_NAME}":
            f.write_text("\n".join([f"Автомонтаж {APP_NAME}"] + t[1:]) + "\n", encoding="utf-8")
        if os.name == "nt":
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Avtomontazh", 0,
                                winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                if Path(winreg.QueryValueEx(k, "InstallLocation")[0]) == E.APP_DIR and winreg.QueryValueEx(k, "DisplayVersion")[0] != APP_NAME:
                    winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, APP_NAME)
    except OSError:
        pass


# ============================================================ стан для вікна ==
def work_left():
    """Чому зараз не можна перезапускатись. Черга не заважає: вона збережена й продовжиться після перезапуску."""
    return "робиться ролик" if JOB["busy"] or QUEUE["running"] else ""


def updates_state():
    d = _load()
    m = d.get("latest")
    new = bool(m) and ver_key(m["version"]) > ver_key(APP_VERSION)
    out = {"current": APP_NAME, "build": APP_VERSION, "auto": bool(d.get("auto", True)), "last": d.get("last") or 0, "checking": UPS["checking"],
           "problem": UPS["error"], "available": new, "job": {k: v for k, v in UPJ.items() if k != "cancel"}, "busy": work_left(),
           "can_rollback": (PREV_DIR / "version.txt").exists(), "failed": d.get("failed")}
    if new:
        out.update(version=m.get("name") or m["version"], date=m["date"], skipped=d.get("skip") == m["version"],
                   later=float(d.get("later") or 0) > time.time(), need_setup=m["libs"] > LIBS,
                   bytes=(m["setup"] or {}).get("size", 0) if m["libs"] > LIBS else m.get("bytes", 0),
                   news=[{**h, "version": h.get("name") or h["version"]} for h in m["history"] if ver_key(h["version"]) > ver_key(APP_VERSION)][:8])
    return out


def updates_action(r):
    a = r.get("action")
    if a == "check":
        check_updates(force=True)
        _save(later=0)
    elif a == "auto":
        _save(auto=bool(r.get("on")))
    elif a == "later":
        _save(later=time.time() + 20 * 3600)
    elif a == "skip":
        _save(skip=str((_load().get("latest") or {}).get("version") or ""))
    elif a == "seen_failed":
        _save(failed=None)
    elif a == "cancel":
        if UPJ["state"] in ("load", "wait"):
            UPJ["cancel"] = True
    elif a == "install":
        _start_install()
    else:
        raise ValueError("Невідома дія")
    return updates_state()


# ============================================================ завантаження і встановлення ==
def _start_install():
    with _LK:
        if UPJ["state"] in ("load", "wait", "put"):
            return
        m = _load().get("latest")
        if not m or ver_key(m["version"]) <= ver_key(APP_VERSION):
            raise ValueError("Уже стоїть остання версія")
        UPJ.update(state="load", done=0, total=0, msg="", version=m["version"], cancel=False)
    threading.Thread(target=_install, args=(m,), daemon=True).start()


def _stop():
    if UPJ["cancel"]:
        raise UpdateCancelled()


def _fetch(ref, path, sha, size, dst):
    """Один файл: якщо вже завантажений минулого разу і цілий — не качаємо вдруге."""
    _stop()
    try:
        if hashlib.sha256(dst.read_bytes()).hexdigest() == sha:
            UPJ["done"] += size
            return
    except OSError:
        pass

    def step(n):
        _stop()
        UPJ["done"] += n

    def check(b):
        if hashlib.sha256(b).hexdigest() != sha:
            raise UpdateError(f"Файл {Path(path).name} завантажився пошкодженим. Оновлення не поставлено, програма працює як раніше — спробуй ще раз.")
    data = _from(ref, path, size + 1, check, step, tries=3)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    tmp.write_bytes(data)
    safe_replace(tmp, dst)


def _wait_work():
    QUEUE["hold"] = True                                   # нових роликів із черги не беремо, поки ставиться оновлення
    time.sleep(1.2)
    while work_left():
        UPJ["state"], UPJ["msg"] = "wait", work_left()
        for _ in range(6):
            _stop()
            time.sleep(0.5)
    _stop()


def _install(m):
    d = UPD_DIR / m["version"]
    try:
        if m["libs"] > LIBS:
            return _install_setup(m, d)
        todo = changed_files(m)
        UPJ["total"] = sum(f["size"] for f in todo.values())
        with ThreadPoolExecutor(4) as ex:
            for f in [ex.submit(_fetch, m["commit"], "avtomontazh/" + rel, i["sha256"], i["size"], d / rel) for rel, i in todo.items()]:
                f.result()
        _wait_work()
        UPJ["state"], UPJ["msg"] = "put", ""
        r = install_files({rel: (d / rel).read_bytes() for rel in todo}, m["remove"], f"Оновлення {_name(m)}")
        _save(later=0, failed=None)
        shutil.rmtree(UPD_DIR, ignore_errors=True)
        UPJ.update(state="done", msg=f"{r['count']}")
        log(f"Версію {_name(m)} поставлено, перезапускаюсь.")
        time.sleep(1.2)                                  # вікно встигає показати «Готово»
        queue_save(restart=True)
        restart_app()
    except UpdateCancelled:
        QUEUE["hold"] = False
        UPJ.update(state="", msg="")
        log("Оновлення скасовано.")
    except Exception as e:
        QUEUE["hold"] = False
        log(f"Оновлення до {_name(m)} не вдалось: {type(e).__name__}: {e}")
        UPJ.update(state="error", msg=str(e) if isinstance(e, (UpdateError, ValueError)) else _net_text(e) if not isinstance(e, PermissionError)
                   else f"Windows не дала замінити файл {Path(str(e.filename or '')).name}. Програма працює як раніше — закрий її повністю, відкрий і спробуй ще раз.")


def _install_setup(m, d):
    """Новій версії потрібні інші бібліотеки: завантажуємо інсталятор і передаємо справу йому (папку він пам'ятає)."""
    s = m["setup"]
    if not s:
        raise UpdateError("Для цієї версії потрібен новий інсталятор, але його ще не викладено — спробуй пізніше.")
    UPJ["total"] = s["size"]
    exe = d / "AvtomontazhSetup.exe"
    _fetch(s["commit"], s["path"], s["sha256"], s["size"], exe)
    _wait_work()
    UPJ.update(state="put", msg="setup")
    log("Запускаю новий інсталятор.")
    time.sleep(1.2)
    if os.name == "nt":
        try:                                             # поза «родиною» програми, інакше закриється разом з нею
            subprocess.Popen([str(exe)], cwd=str(d), creationflags=0x00000008 | 0x00000200 | 0x01000000)
        except OSError:
            os.startfile(str(exe))
    UPJ["state"] = "done"
    queue_save(restart=True)
    if not os.environ.get("AVT_NO_RESTART"):
        from desktop import quit_now
        threading.Thread(target=quit_now, daemon=True).start()
