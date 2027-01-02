# -*- coding: utf-8 -*-
"""Автомонтаж — Фонова черга роликів, пакетний режим, нічний режим."""
from core import *
from library import *
from production import *

MODULE_VERSION = "123"


# ============================================================ черга роликів ==
QUEUE = {"items": [], "lock": threading.Lock(), "running": None}
QUEUE_FILE = E.DATA_DIR / "queue.json"
_QSAVE = {"last": "", "lock": threading.Lock(), "closed": False, "restart": False}


def queue_save(restart=False, closing=False):
    """Черга живе на диску: закриття програми, оновлення чи збій її не втрачають. Готові ролики не зберігаються.
    closing — програма закривається сама (не збій): перерваний ролик не вважається «проблемним»."""
    with _QSAVE["lock"]:
        if _QSAVE["closed"]:                             # уже закриваємось: обірваний ролик не має записатись як «помилка»
            return
        _QSAVE["closed"], _QSAVE["restart"] = closing, _QSAVE["restart"] or restart
        with QUEUE["lock"]:
            items = [dict(i) for i in QUEUE["items"] if i["status"] in ("waiting", "running", "error")]
        for i in items:
            if closing and i["status"] == "running":
                i["tries"] = max(0, i.get("tries", 0) - 1)
                try:                                     # уже намальовані шматки знадобляться
                    i["req"] = {**i["req"], "seg_id": json.loads(LAST_JOB.read_text(encoding="utf-8"))["req"]["seg_id"]}
                except (OSError, ValueError, KeyError):
                    pass
        d = {"items": items, "paused": bool(QUEUE.get("paused")), "start_at": QUEUE.get("start_at") or 0,
             "shutdown": bool(QUEUE.get("shutdown")), "restart": _QSAVE["restart"]}
        s = json.dumps(d, ensure_ascii=False)
        if s == _QSAVE["last"]:
            return
        try:
            if items or QUEUE_FILE.exists():
                tmp = QUEUE_FILE.with_suffix(".tmp")
                tmp.write_text(s, encoding="utf-8")
                safe_replace(tmp, QUEUE_FILE)
            _QSAVE["last"] = s
        except OSError as e:
            log(f"Не вдалось зберегти чергу: {e}")


def queue_seg_ids():
    """Папки з уже намальованими шматками роликів, які ще в черзі, — при запуску їх не прибираємо."""
    try:
        return {i["req"].get("seg_id") for i in json.loads(QUEUE_FILE.read_text(encoding="utf-8"))["items"]} - {None}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def queue_load():
    """Після запуску: те, що чекало, чекає далі; ролик, на якому програма закрилась, — знову перший (з готовими шматками).
    Повертає, скільки роликів робитиметься."""
    try:
        d = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        items = [i for i in d.get("items") or [] if i.get("req", {}).get("song") and i.get("id")]
    except (OSError, ValueError, AttributeError):
        return 0
    was = [i for i in items if i["status"] == "running"]
    for i in was:
        i["status"] = "waiting"
        if RESUME and RESUME.get("req", {}).get("song") == i["req"]["song"]:       # пам'ятаємо вже намальовані шматки
            i["req"] = {**i["req"], "seg_id": RESUME["req"].get("seg_id")}
            RESUME.clear()                               # окремо «продовжити ролик?» уже не питаємо
        if i.get("tries", 0) >= 2:
            i["status"], i["error"] = "error", "Програма двічі закрилась на цьому ролику. Спробуй іншу якість або шаблон."
    items = was + [i for i in items if i not in was]
    st = float(d.get("start_at") or 0)
    if st and st < time.time():                           # нічний час минув, поки програма була закрита, — наступної ночі
        st = night_time(time.strftime("%H:%M", time.localtime(st)))
    with QUEUE["lock"]:
        QUEUE["items"] = items + QUEUE["items"]
    QUEUE["paused"], QUEUE["start_at"] = bool(d.get("paused")), st
    QUEUE["shutdown"] = bool(d.get("shutdown") and d.get("restart"))   # вимикати комп'ютер — лише якщо це той самий захід
    n = sum(1 for i in items if i["status"] == "waiting")
    if n:
        QUEUE["restored"] = {"n": n, "id": int(time.time()), "paused": QUEUE["paused"], "update": bool(d.get("restart"))}
        log(f"Черга відновлена: чекає роликів — {n}.")
    return n


def queue_restore(wait):
    """У фоні: даємо програмі відкритись і продовжуємо чергу."""
    if queue_load():
        def go():
            time.sleep(wait)
            ensure_queue_runner()
        threading.Thread(target=go, daemon=True).start()


def _queue_items(base, tpls, song):
    """Підготувати записи без запису в живу чергу; весь пакет додається разом."""
    items = []
    presets=load_settings().get("presets") or {}
    for t in tpls:
        r = json.loads(json.dumps(base))
        if isinstance(t,str) and t.startswith("m:"):
            name=t[2:]
            if name not in presets:raise ValueError("Особистий шаблон більше недоступний")
            look={**LY.LYRIC_DEFAULTS,**presets[name]}
            if r.get("format"):look["format"]=r["format"]
            r["lyric"]=look
        elif t:
            if t not in LY.TEMPLATES:
                raise ValueError("Шаблон більше недоступний")
            look = {**(r.get("lyric") or {}), **LY.TEMPLATES[t]["look"], "template": t}
            for k in ("logo_text", "logo_speed", "size", "format", "sticker", "progress"):
                if k in (r.get("lyric") or {}):
                    look[k] = r["lyric"][k]
            r["lyric"] = look
        items.append({"id": uuid.uuid4().hex[:8], "req": r, "status": "waiting", "error": "", "video": "",
                      "title": Path(song["name"]).stem, "template": t[2:] if isinstance(t,str) and t.startswith("m:") else LY.TEMPLATES.get((r.get("lyric") or {}).get("template") or "star", {}).get("name", ""),
                      "range": r.get("range"), "batch_auto": bool(r.get("batch_auto")), "added": time.time()})
    return items


def _append_queue(items):
    if not items:
        raise ValueError("Спочатку вибери пісні й шаблони")
    with QUEUE["lock"]:
        QUEUE["items"].extend(items)
    queue_save()
    ensure_queue_runner()
    return {"ok": True, "added": len(items)}


def queue_add(req):
    """Додає один ролик або кілька шаблонів до фонової черги."""
    base = req["req"]
    song = LIB.get(base.get("song"))
    if not song:
        raise ValueError("Пісню не знайдено — онови список пісень")
    return _append_queue(_queue_items(base, req.get("templates") or [None], song))


def batch_library():
    """Тільки доступні пісні, для яких немає основних готових роликів."""
    result = scan_library()
    songs = [s for s in result["songs"] if not s.get("bad")]
    completed = completed_song_ids((s["id"] for s in songs), (s["id"] for s in songs if s.get("videos")))
    return {**result, "songs": [s for s in songs if s["id"] not in completed],
            "completed_hidden": len(completed)}


def queue_batch_add(req):
    """Пакетна підготовка: власний режим і межі для кожної пісні,
    спільні параметри та один або кілька шаблонів. Автовибір аудіо
    виконується у фоні разом з роботою, не блокує натискання кнопки."""
    import math
    selections = req.get("songs") or []
    if not isinstance(selections, list) or not selections:
        raise ValueError("Вибери хоча б одну пісню")
    if not LIB:
        scan_library()
    base = dict(req.get("req") or {})
    base.pop("song", None)
    base.pop("lyrics", None)
    base.pop("range", None)
    base.pop("full", None)
    tpls = req.get("templates") or [None]
    presets=load_settings().get("presets") or {}
    if not isinstance(tpls,list) or any(t is not None and (not isinstance(t,str) or (t not in LY.TEMPLATES and not(t.startswith("m:") and t[2:] in presets))) for t in tpls):
        raise ValueError("Вибери доступний шаблон")
    tpls = list(dict.fromkeys(tpls))
    if len(selections) * len(tpls) > 500:
        raise ValueError("За один раз можна додати до 500 роликів")
    if base.get("format") and base["format"] not in LY.LYRIC_FORMATS:
        raise ValueError("Вибери доступний формат")
    available = live_songs()
    completed = completed_song_ids(choice.get("id") for choice in selections)
    items, seen = [], set()
    for choice in selections:
        sid = choice.get("id")
        if sid in seen:
            continue
        seen.add(sid)
        song = available.get(sid)
        if not song or not Path(song["path"]).is_file():
            raise ValueError("Одну з пісень не знайдено — онови список")
        if sid in completed:
            raise ValueError(f"«{song['name']}»: ролик уже готовий — список оновлено")
        D = float(song.get("duration") or E.media_duration(song["path"]))
        if not math.isfinite(D) or D < 2:
            raise ValueError(f"«{song['name']}»: пісня закоротка або не читається")
        song["duration"] = D
        d = song_data(sid)
        text = choice.get("lyrics")
        if text is None:
            text = (d.get("lyrics") or "").strip() or song_lyrics_file(song["path"]) or (d.get("lyrics_full") or "").strip()
        if not isinstance(text, str):
            raise ValueError("Текст пісні має бути рядком")
        mode = choice.get("mode", "auto")
        r = {**base, "song": sid, "lyrics": text}
        if mode == "manual":
            rng = choice.get("range")
            if not isinstance(rng, list) or len(rng) != 2:
                raise ValueError(f"«{song['name']}»: познач початок і кінець")
            a, b = map(float, rng)
            if not all(map(math.isfinite, (a,b))) or a < 0 or b > D + .05 or b-a < 2:
                raise ValueError(f"«{song['name']}»: перевір межі (від 2 с, у межах пісні)")
            r["range"] = [round(a, 2), round(min(b,D), 2)]
            r.pop("batch_auto", None)
        elif mode == "auto":
            length = float(choice.get("length") or req.get("length") or 30)
            if not math.isfinite(length) or length < 2:
                raise ValueError("Довжина автоматичного шматка — від 2 секунд")
            length = min(length, D)
            r["batch_auto"] = length
            r["range"] = [0, round(length, 2)]  # попередня оцінка тривалості
        else:
            raise ValueError("Невідомий режим вибору фрагмента")
        items.extend(_queue_items(r, tpls, song))
    ans = _append_queue(items)
    ans["songs"] = len(seen)
    return ans


def song_lyrics_file(path):
    """Текст пісні з файлу поруч (та сама назва, .txt або .lrc)."""
    for ext in (".txt", ".lrc"):
        f = Path(path).with_suffix(ext)
        if f.exists():
            t = f.read_text(encoding="utf-8-sig", errors="replace")
            if ext == ".lrc":
                t = "\n".join(re.sub(r"^(\[[^\]]*\])+", "", ln).strip() for ln in t.splitlines()
                              if not re.match(r"^\[(ar|ti|al|by|offset|length|re|ve):", ln.strip(), re.I))
            return t.strip()
    return ""


def queue_add_all(req):
    """Пакетний режим: кожна пісня, для якої є текст (збережений або файл .txt/.lrc поруч), — у чергу."""
    if not LIB:
        scan_library()
    base = req.get("req") or {}
    length = float(req.get("length") or 30)
    only = set(req.get("songs") or [])                 # «одним кліком» — лише ці пісні
    only_new = bool(req.get("only_new"))
    n, skipped = 0, 0
    available = live_songs()
    completed = completed_song_ids(available) if only_new else set()
    for sid, s in available.items():
        if only and sid not in only:
            continue
        d = song_data(sid)
        lyr = (d.get("lyrics") or "").strip() or song_lyrics_file(s["path"])
        if not lyr:
            skipped += 1
            continue
        if sid in completed:
            continue
        rng = d.get("range")
        if not rng:
            try:
                dur = s.get("duration") or E.media_duration(s["path"])
                rng = E.best_range(s["path"], min(length, dur), lyr, dur, lead=float(load_settings().get("lead_in", 1.0)))
            except Exception:
                skipped += 1
                continue
        r = {**base, "song": sid, "lyrics": lyr, "range": rng}
        queue_add({"req": r, "templates": req.get("templates") or [None]})
        n += 1
    return {"ok": True, "added": n, "skipped": skipped}


def queue_week(req):
    """Пакет на тиждень: N пісень з текстом (спершу ті, для яких ще немає роликів) → у чергу, кожен — на свій день розкладу."""
    import datetime as _dt
    if not LIB:
        scan_library()
    days = max(1, min(14, int(req.get("days") or 7)))
    length = float(req.get("length") or 30)
    start = _dt.date.fromisoformat(req.get("start") or (_dt.date.today() + _dt.timedelta(days=1)).isoformat())
    cands = []
    for sid, s in live_songs().items():
        d = song_data(sid)
        lyr = (d.get("lyrics") or "").strip() or song_lyrics_file(s["path"])
        if lyr:
            cands.append((len(made_videos(sid)), -float(s.get("mtime") or 0), sid, lyr))
    cands.sort()
    picked = cands[:days]
    if not picked:
        raise ValueError("Немає пісень з текстом — додай текст хоча б до однієї пісні")
    base = req.get("req") or {}
    pres = load_settings().get("presets") or {}
    order = [n for n in (req.get("presets") or sorted(pres)) if n in pres] if req.get("rotate") else []
    for i, (_, _, sid, lyr) in enumerate(picked):
        s = LIB[sid]
        d = song_data(sid)
        rng = d.get("range")
        if not rng:
            dur = s.get("duration") or E.media_duration(s["path"])
            rng = E.best_range(s["path"], min(length, dur), lyr, dur, lead=float(load_settings().get("lead_in", 1.0)))
        if order:                                       # кожен день — наступний збережений набір оформлення
            look = pres[order[i % len(order)]]
            base = {**base, "lyric": {**(base.get("lyric") or {}), **look}, "format": look.get("format") or base.get("format")}
        r = {**base, "song": sid, "lyrics": lyr, "range": rng,
             "schedule_date": (start + _dt.timedelta(days=i % days)).isoformat(), "schedule_platform": req.get("platform", "")}
        queue_add({"req": r, "templates": req.get("templates") or [None]})
    return {"ok": True, "added": len(picked), "from": start.isoformat()}


def night_time(hhmm):
    """«02:30» → найближчий такий момент (с від епохи) або 0."""
    m = re.match(r"^(\d{1,2}):(\d{2})$", str(hhmm).strip())
    if not m:
        return 0
    now = time.localtime()
    t = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, int(m[1]), int(m[2]), 0, 0, 0, -1))
    return t + 86400 if t < time.time() - 30 else t


def shutdown_pc():
    log("Черга готова — вимикаю комп'ютер (через 2 хв, скасувати: shutdown /a).")
    TRAY["balloon"] = "Черга готова. Комп'ютер вимкнеться за 2 хвилини (скасувати — у вікні програми)."
    if os.name == "nt" and not os.environ.get("AVT_NO_WINDOW"):
        subprocess.run(["shutdown", "/s", "/t", "120", "/c", "Автомонтаж: черга роликів готова"], creationflags=E.NO_WINDOW)
    QUEUE["shutdown_at"] = time.time() + 120


def ensure_queue_runner():
    with QUEUE["lock"]:
        if QUEUE.get("thread") and QUEUE["thread"].is_alive():
            return
        QUEUE["thread"] = threading.Thread(target=_queue_loop, daemon=True)
        QUEUE["thread"].start()


def _queue_loop():
    while True:
        if QUEUE.get("start_at") and time.time() < QUEUE["start_at"]:   # нічний режим: чекаємо свого часу
            time.sleep(2)
            continue
        QUEUE["start_at"] = 0
        if QUEUE.get("paused") or QUEUE.get("hold"):       # черга на паузі — поточний ролик не чіпаємо, нові не беремо
            time.sleep(1)
            continue
        with QUEUE["lock"]:
            nxt = next((i for i in QUEUE["items"] if i["status"] == "waiting"), None)
            if not nxt:
                QUEUE["thread"] = None                   # під тим самим замком: ролик, доданий цієї миті, запустить новий потік
                return
        if nxt["req"].get("song") not in LIB:              # щойно після запуску список пісень ще не прочитано
            scan_library()
        if not start_job("lyric", _queue_run, nxt):
            time.sleep(1.5)                              # зараз робиться інший ролик — чекаємо
            continue
        QUEUE["running"] = nxt["id"]
        with QUEUE["lock"]:
            nxt["status"], nxt["tries"] = "running", nxt.get("tries", 0) + 1
        queue_save()
        while True:
            time.sleep(0.5)
            with LOCK:
                if not JOB["busy"]:
                    break
        with LOCK:
            st, res, err = JOB.get("stage"), JOB.get("result"), JOB.get("error")
        with QUEUE["lock"]:
            if st == "done" and res:
                nxt["status"], nxt["video"] = "done", res["items"][0]["path"]
                result = res["items"][0]
                if result.get("song_start") is not None and result.get("duration") is not None:
                    nxt["range"] = [result["song_start"], round(result["song_start"] + result["duration"], 2)]
                    nxt["batch_auto"] = False
            elif st == "cancelled":
                nxt["status"] = "cancelled"
            else:
                nxt["status"], nxt["error"] = "error", (err or {}).get("message", "Помилка")
        QUEUE["running"] = None
        queue_save()
        if not any(i["status"] == "waiting" for i in QUEUE["items"]):
            n_ok = sum(1 for i in QUEUE["items"] if i["status"] == "done")
            TRAY["balloon"] = f"Черга готова: роликів {n_ok}."
            if QUEUE.get("shutdown"):
                QUEUE["shutdown"] = False
                queue_save()
                shutdown_pc()


def _queue_run(item):
    run_lyric({**item["req"], "_queued": True})


def queue_pause(on):
    QUEUE["paused"] = bool(on)
    queue_save()
    if not on:
        ensure_queue_runner()
    return queue_state()


def queue_move(item_id, index):
    """Перетягування в черзі: змінюється лише порядок тих, що ще чекають."""
    with QUEUE["lock"]:
        items = QUEUE["items"]
        it = next((i for i in items if i["id"] == item_id), None)
        if it and it["status"] == "waiting":
            wait = [i for i in items if i["status"] == "waiting" and i is not it]
            index = max(0, min(len(wait), int(index)))
            wait.insert(index, it)
            k = iter(wait)
            QUEUE["items"] = [next(k) if i["status"] == "waiting" else i for i in items]
    queue_save()
    return queue_state()


def _sec_per_video_sec():
    """Скільки секунд монтажу йде на 1 секунду ролика — з останніх вдалих роликів на цьому комп'ютері."""
    log_ = [r for r in (load_settings().get("stats_log") or []) if r.get("ok") and (r.get("dur") or 0) > 1][-20:]
    a, b = sum(r.get("sec", 0) for r in log_), sum(r.get("dur", 0) for r in log_)
    return a / b if b > 0 and a > 0 else 3.0


def queue_state():
    with QUEUE["lock"]:
        items = [{k: v for k, v in i.items() if k != "req"} for i in QUEUE["items"]]
    for it in items:
        if it["status"] == "done" and it["video"] and Path(it["video"]).exists():
            it["url"] = f"/media/{register_file(it['video'], 'result')}"
    with LOCK:
        prog = JOB.get("progress", 0) if QUEUE["running"] else 0
        msg = JOB.get("message", "") if QUEUE["running"] else ""
    k = _sec_per_video_sec()
    ln = lambda i: float((i.get("range") or [0, 30])[1]) - float((i.get("range") or [0, 30])[0])
    eta = sum(ln(i) for i in items if i["status"] == "waiting") * k
    run = next((i for i in items if i["status"] == "running"), None)
    if run:
        eta += ln(run) * k * (1 - (prog or 0))
    return {"items": items, "running": QUEUE["running"], "progress": prog, "message": msg,
            "paused": bool(QUEUE.get("paused")), "eta": round(eta),
            "shutdown": bool(QUEUE.get("shutdown")), "start_at": QUEUE.get("start_at") or 0,
            "start_at_text": time.strftime("%H:%M", time.localtime(QUEUE["start_at"])) if QUEUE.get("start_at") else "",
            "per": round(k, 2), "shutdown_at": QUEUE.get("shutdown_at") or 0, "restored": QUEUE.get("restored")}
