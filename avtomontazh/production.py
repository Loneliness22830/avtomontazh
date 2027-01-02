# -*- coding: utf-8 -*-
"""Автомонтаж — Створення ролика: розпізнавання, монтаж, варіанти звуку, проєкти, редагування, готові ролики."""
from core import *
from core import _save_settings
from library import *

MODULE_VERSION = "123"


def run_lyric(req):
    try:
        sid = req["song"]
        s = LIB.get(sid)
        if not s:
            raise ValueError("Пісню не знайдено — онови список пісень")
        full = bool(req.get("full"))                      # повне відео на всю пісню
        if not s.get("duration"):
            s["duration"] = E.media_duration(s["path"])
        a, b = [0, s["duration"]] if full else req.get("range") or [0, min(30.0, s["duration"])]
        a, b = max(0.0, float(a)), min(s["duration"], float(b))
        if b - a < 2:
            raise ValueError("Шматок пісні закороткий — вибери хоча б 2 секунди")
        lyrics = (req.get("lyrics") or "").strip()
        if not lyrics and lyrics_wanted(song_data(sid)):  # «одним кліком» чи з телефона: пісню не відкривали, тексту ще немає
            try:
                import extras
                set_job(stage="prepare", progress=0.0, message="Шукаю текст пісні…")
                lyrics = (extras.lyrics_auto(sid).get("lyrics") or "").strip()
            except Exception as e:
                log(f"Текст пісні не знайдено: {e}")
        if req.get("batch_auto") and not full:
            set_job(stage="prepare", progress=0.0, message="Вибираю найкращий фрагмент пісні…")
            a, b = E.best_range(s["path"], min(float(req["batch_auto"]), s["duration"]), lyrics, s["duration"],
                                lead=float(load_settings().get("lead_in", 1.0)))
            a, b = max(0.0, float(a)), min(s["duration"], float(b))
            if b-a < 2:
                raise ValueError("Не вдалося вибрати фрагмент — задай час вручну")
            req = {**req, "range": [a,b], "batch_auto": None}
        if full:                                          # вибраний для коротких роликів шматок і його текст не чіпаємо
            save_song_data(sid, lyrics_full=lyrics)
        else:
            # ролик із черги: поки він чекав, текст чи шматок могли змінити — новіше не затираємо
            old = song_data(sid) if req.get("_queued") else {}
            keep = {**({} if (old.get("lyrics") or "").strip() else {"lyrics": lyrics}), **({} if old.get("range") else {"range": [a, b]})}
            if keep:
                save_song_data(sid, **keep)
        p = E.new_project()
        cov = COVERS / f"{sid}.jpg"
        p["cover"] = str(cov) if cov.exists() else ""
        p["full"] = full
        p.update(kind="lyric", song=s["path"], song_name=s["name"], song_start=a, song_duration=b - a, clips=[],
                 lyrics=lyrics, format=req.get("format") or lyric_look().get("format", "vertical"),
                 language=req.get("language", ""), quality=req.get("quality", "fast"),
                 eight_d=bool(req.get("eight_d")), eight_d_preset=req.get("eight_d_preset", "soft"),
                 mp3=bool(req.get("mp3")), volume=max(0.2, min(3.0, float(req.get("volume", 1.0) or 1.0))),
                 speed_variants=[v for v in (req.get("speed_variants") or []) if v in E.SPEED_VARIANTS],
                 minus=bool(req.get("minus")), draft=bool(req.get("draft")), loop=bool(req.get("loop")),
                 align=bool(req.get("align")), ignore_edits=bool(req.get("ignore_edits")),
                 extra_formats=[f for f in (req.get("extra_formats") or []) if f in LY.LYRIC_FORMATS],
                 vq=E.vq_clean(req.get("vq") or load_settings().get("vq")))
        lt = load_settings().get("loud", "-14")
        p["loud_i"] = "off" if lt == "off" else float(lt)
        p["seg_id"] = req.get("seg_id") or uuid.uuid4().hex[:12]
        remember_job({**req, "seg_id": p["seg_id"]}, s["name"])
        p["lyric"] = {**lyric_look(), **(req.get("lyric") or {})}
        t_start = time.time()
        set_job(duration=b - a)
        p["style"] = default_style()
        p["style"].update(req.get("style") or {})
        set_job(batch_i=0, batch_n=1)
        pid = make_one(p, output_path(p))
        it = item_payload(pid)
        vids = song_data(sid).get("videos", [])
        vids.insert(0, {"path": p["output"], "thumb": "", "date": time.strftime("%d.%m %H:%M"),
                        "duration": p["song_duration"], "range": [a, b]})
        try:
            th = Path(p["output"]).with_suffix(".jpg")
            E.thumbnail(p["output"], th, 300)
            vids[0]["thumb"] = str(th)
        except Exception:
            pass
        save_song_data(sid, videos=vids[:50])
        if req.get("schedule_date"):                      # пакет на тиждень: ролик одразу в розклад
            schedule_add({"path": p["output"], "title": Path(p["output"]).stem, "date": req["schedule_date"],
                          "platform": req.get("schedule_platform", "")})
        add_stats(True, time.time() - t_start, b - a, p.get("_render_s", 0) if not p.get("draft") else 0,
                  name=s["name"], recog_s=p.get("_recog_s", 0),
                  tpl=LY.TEMPLATES.get(p["lyric"].get("template") or "star", {}).get("name", ""))
        forget_job()
        set_job(busy=False, stage="done", progress=1.0,
                result={"mode": "single", "items": [it], "folder": str(OUT_DIR), "song": sid})
    except Cancelled:
        forget_job()
        set_job(busy=False, stage="cancelled")
    except Exception as e:
        forget_job()
        if JOB.get("cancel"):
            set_job(busy=False, stage="cancelled")
            return
        log(traceback.format_exc())
        add_stats(False, name=(LIB.get(req.get("song")) or {}).get("name", ""), error=str(e)[:200])
        set_job(busy=False, stage="error", error=friendly_error(e))


# ============================================================ відновлення після збою ==
LAST_JOB = E.DATA_DIR / "last_job.json"
RESUME = {}


def remember_job(req, name):
    """Що зараз робиться — якщо програма впаде чи комп'ютер вимкнеться, при запуску можна продовжити."""
    try:
        LAST_JOB.write_text(json.dumps({"req": req, "name": name, "time": time.time()}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def forget_job():
    LAST_JOB.unlink(missing_ok=True)


def load_resume():
    try:
        d = json.loads(LAST_JOB.read_text(encoding="utf-8"))
        if d.get("req", {}).get("song") and time.time() - d.get("time", 0) < 7 * 86400:
            RESUME.update(d)
            return d["req"].get("seg_id")
    except (OSError, ValueError):
        pass
    forget_job()
    return None


# ============================================================ місце на диску ==
def dir_size(p):
    total = 0
    for f in Path(p).rglob("*") if Path(p).exists() else []:
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total


def storage_info():
    parts = {"cache": E.CACHE_DIR, "segs": E.DATA_DIR / "segs", "previews": E.DATA_DIR / "previews"}
    info = {k: dir_size(v) for k, v in parts.items()}
    info["videos"] = dir_size(OUT_DIR)
    return info


def storage_clean(old_days=None):
    """Чистить кеш розпізнавання/голосу, шматки відео і приклади шаблонів. Готові ролики не чіпає."""
    freed, now = 0, time.time()
    for d in (E.CACHE_DIR, E.DATA_DIR / "segs", E.DATA_DIR / "previews"):
        if not d.exists():
            continue
        for f in d.rglob("*"):
            try:
                if f.is_file() and (old_days is None or now - f.stat().st_mtime > old_days * 86400):
                    freed += f.stat().st_size
                    f.unlink()
            except OSError:
                pass
    return freed


def cache_limit(limit_gb=None):
    """Кеш не більший за ліміт (за замовчуванням 8 ГБ): найстаріші файли видаляються першими. Ролики не чіпає."""
    lim = float(limit_gb if limit_gb is not None else (load_settings().get("cache_limit_gb") or 8)) * 2 ** 30
    files = []
    for d in (E.CACHE_DIR, E.DATA_DIR / "segs", E.DATA_DIR / "previews"):
        if d.exists():
            for f in d.rglob("*"):
                try:
                    if f.is_file():
                        st = f.stat()
                        files.append((st.st_mtime, st.st_size, f))
                except OSError:
                    pass
    total = sum(x[1] for x in files)
    freed = 0
    for _, size, f in sorted(files):
        if total - freed <= lim:
            break
        try:
            f.unlink()
            freed += size
        except OSError:
            pass
    if freed:
        log(f"Кеш перевищив ліміт — звільнено {freed / 2 ** 20:.0f} МБ (найстаріше).")
    return freed


_LP_CACHE, _LP_LOCK, _LP_NEW = {}, threading.Lock(), [0]


def lyric_preview(req):
    """Кадр-приклад оформлення. Готові кадри пам'ятаються: повернутись до вже баченого шаблону — миттєво.
    live — показ на сторінці пісні: якщо людина вже вибрала наступне, старий кадр навіть не починаємо малювати."""
    live = bool(req.pop("live", False))
    _LP_NEW[0] += live
    my, cov = _LP_NEW[0], COVERS / f"{req.get('song')}.jpg"
    key = hashlib.sha1(json.dumps([req, lyric_look(), default_style(), cov.stat().st_mtime if req.get("song") and cov.exists() else 0],
                                  sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
    hit = _LP_CACHE.get(key)
    if hit and Path(hit).exists():
        _LP_CACHE[key] = _LP_CACHE.pop(key)                 # щойно потрібний — у кінець черги на видалення
        return f"/media/{register_file(hit, 'frame')}"
    if live:
        with _LP_LOCK:
            if my != _LP_NEW[0]:
                return ""
            out = _lyric_preview(req)
    else:
        out = _lyric_preview(req)
    _LP_CACHE[key] = str(out)
    while len(_LP_CACHE) > 80:
        old = _LP_CACHE.pop(next(iter(_LP_CACHE)))
        shutil.rmtree(Path(old).parent, ignore_errors=True)
    return f"/media/{register_file(out, 'frame')}"


def _lyric_preview(req):
    sid = req.get("song")
    s = LIB.get(sid)
    lines = E.clean_lyrics_text(req.get("lyrics") or "").splitlines()[:4] or \
            ["Тут буде", "текст твоєї пісні"]
    p = E.new_project()
    p.update(kind="lyric", song=s["path"] if s else "", song_start=0, song_duration=12.0,
             format=req.get("format") or "vertical", clips=[])
    p["lyric"] = {**lyric_look(), **(req.get("look") or {}), "intro": False, "flicker": False}
    p["style"] = {**default_style(), **(req.get("style") or {})}
    phrases, t = [], 0.3
    for i, ln in enumerate(lines[:3]):
        ws = ln.split()[:int(p["lyric"].get("max_words", 4))]
        step = 0.25
        phrases.append({"start": t, "end": t + 2.5, "words": [{"text": w, "s": t + k * step, "e": t + k * step + 0.2}
                                                               for k, w in enumerate(ws)]})
        t += 3.0
    p["phrases"] = phrases
    cov = COVERS / f"{sid}.jpg" if sid else None
    p["cover"] = str(cov) if cov and cov.exists() else ""
    if not s:                                        # без пісні — тиша потрібної довжини
        p["song"] = ""
    wd = tempfile.mkdtemp(prefix="avt_lp_")
    out = Path(wd) / "preview.jpg"
    k = int(req.get("phrase", 1)) % max(1, len(phrases))
    p["song_duration"] = 12.0
    if p["song"]:
        p["song_start"] = 0
    LY.render_lyric_frame({**p, "song": "", "small": True}, phrases[k]["start"] + 1.6, out, wd)
    for f in Path(wd).iterdir():                          # лишаємо тільки кадр: шрифти й заготовки поруч — зайві мегабайти
        if f != out:
            shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink(missing_ok=True)
    return out


_META = {}


def _proj_meta(pf):
    """Шаблон і формат ролика з його файлу проєкту (кешується за часом зміни) — для фільтрів у «Готових роликах»."""
    try:
        m = pf.stat().st_mtime
    except OSError:
        return "", "", ""
    c = _META.get(str(pf))
    if c and c[0] == m:
        return c[1], c[2], c[3]
    tpl = fmt = song = ""
    try:
        j = json.loads(pf.read_text(encoding="utf-8"))
        tpl = ((j.get("lyric") or {}).get("template") or "") if j.get("kind") == "lyric" else "video"
        fmt = j.get("format") or ""
        song = j.get("song") or ""
    except Exception:
        pass
    _META[str(pf)] = (m, tpl, fmt, song)
    return tpl, fmt, song


_OUT_CACHE = {"t": 0.0, "v": None}


def list_outputs():
    """Те саме, що _list_outputs, але повторний запит протягом 2 с не обходить папку заново (кілька частин вікна питають одночасно)."""
    now = time.time()
    if _OUT_CACHE["v"] is not None and now - _OUT_CACHE["t"] < 2.0:
        return _OUT_CACHE["v"]
    v = _list_outputs()
    _OUT_CACHE.update(t=time.time(), v=v)
    return v


def outputs_changed():
    _OUT_CACHE["v"] = None


def is_main_video(f):
    """Окремий ролик, а не допоміжний файл іншого ролика (8D-версія, інший формат, попередня версія…)."""
    f = Path(f)
    return not ("(8D)" in f.stem or f.name.endswith((".new.mp4", ".prev.mp4", ".swap.mp4")) or "(slowed" in f.stem or "(sped up)" in f.stem
                or re.search(r"\((9x16|4x5|1x1|16x9|4x3)\)$", f.stem))


_TH = {"todo": [], "bad": set(), "busy": False, "lock": threading.Lock()}


def _thumb_later(f, th, st):
    """Мініатюри для роликів, у яких їх немає, — по одній у фоні. Файл, який не читається, вдруге не пробуємо, поки не зміниться."""
    key = (str(f), st.st_size, st.st_mtime_ns)
    with _TH["lock"]:
        if key in _TH["bad"] or any(x[0] == key for x in _TH["todo"]):
            return
        _TH["todo"].append((key, f, th))
        if _TH["busy"]:
            return
        _TH["busy"] = True

    def work():
        while True:
            with _TH["lock"]:
                if not _TH["todo"]:
                    _TH["busy"] = False
                    return
                key, f, th = _TH["todo"][0]
            try:
                E.thumbnail(f, th, 300)
            except Exception:
                pass
            with _TH["lock"]:
                _TH["todo"].pop(0)
                if not th.exists():
                    _TH["bad"].add(key)
            outputs_changed()
    threading.Thread(target=work, daemon=True).start()


def ready_video_paths():
    """Спільний перелік основних роликів для всіх вкладок готових відео."""
    if OUT_DIR.is_dir():
        for f in OUT_DIR.rglob("*.mp4"):
            if (f.is_file() and is_main_video(f) and f.parent.name not in ("На завантаження", "Підсумки року")
                    and TRASH_NAME not in f.parts):
                yield f


def completed_song_ids(ids, recorded_ids=None):
    """Зв'язок за точним шляхом пісні/проєктом або збереженим записом.
    Не залежить від статусу публікації, назви ролика або ліміту списку в UI.
    Кошик, видалені файли й допоміжні копії не вважаються готовими."""
    ids = set(ids)
    if not ids:
        return set()
    def key(path):
        return os.path.normcase(str(Path(path).resolve()))
    ready, done = set(), set()
    for f in ready_video_paths():
        ready.add(key(f))
        _, _, source = _proj_meta(project_file(f))
        if isinstance(source, str) and source:
            sid = song_id(Path(source))
            if sid in ids:
                done.add(sid)
    for sid in (ids if recorded_ids is None else ids.intersection(recorded_ids)) - done:
        if any(key(v["path"]) in ready for v in made_videos(sid) if v.get("path")):
            done.add(sid)
    return done


def _list_outputs():
    """Усі готові ролики в папці виводу (для розділу «Готові ролики»)."""
    out = []
    settings = load_settings()
    pubs = settings.get("published") or {}
    notes = settings.get("video_notes") or {}
    review = settings.get("video_review") or {}
    for f in ready_video_paths():
        try:
            st = f.stat()
        except OSError:
            continue
        th = f.with_suffix(".jpg")
        if not th.exists():                           # мініатюру зробить окремий потік: список не має її чекати
            _thumb_later(f, th, st)
            th = None
        pf = project_file(f)
        tpl, fmt, source_song = _proj_meta(pf)
        out.append({"title": f.stem, "path": str(f), "folder": str(f.parent), "time": st.st_mtime,
                    "published": pubs.get(str(f), ""), "note": notes.get(str(f), ""),
                    "review_state": "pub" if pubs.get(str(f)) else "start" if review.get(str(f.resolve())) else "unpub",
                    "size": st.st_size, "video": f"/media/{register_file(f, 'result')}",
                    "thumb": f"/media/{register_file(th, 'thumb')}" if th else "",
                    "has8d": E.eight_d_path(f).exists(), "editable": pf.exists(), "template": tpl, "format": fmt,
                    "song_id": song_id(Path(source_song)) if isinstance(source_song,str) and source_song else "",
                    "song_name": Path(source_song).stem if isinstance(source_song,str) and source_song else ""})
    out.sort(key=lambda x: -x["time"])
    return out[:300]


def output_review_state(path):
    """Стан лише наявного основного відео у вихідній папці."""
    f = Path(path).resolve()
    if not f.is_file() or f.suffix.lower() != ".mp4" or OUT_DIR.resolve() not in f.parents or TRASH_NAME in f.parts or not is_main_video(f):
        raise ValueError("Ролик не знайдено в папці готових відео")
    st = load_settings()
    key = str(f)
    return "pub" if (st.get("published") or {}).get(key) else "start" if (st.get("video_review") or {}).get(key) else "unpub"



def finish_output_song(path):
    """Finish the *exact* song used by an unpublished video. Do not guess
    by the video title and never move or delete any files."""
    f=Path(path).resolve()
    if output_review_state(f)!="unpub" or f.parent.name in ("На завантаження","Підсумки року"):
        raise ValueError("Ролик має бути у вкладці «Не викладено»")
    _,_,source=_proj_meta(project_file(f))
    if not isinstance(source,str) or not source:
        raise ValueError("Не знайдено джерело пісні у проєкті")
    sid=song_id(Path(source))
    lib=scan_library()
    row=next((x for x in lib["songs"] if x["id"]==sid),None)
    already=next((x for x in lib["done"]+lib["gone"] if x["id"]==sid),None)
    if already:
        return {"ok":True,"n":0,"already":True,"song_id":sid,**lib}
    if not row:
        raise ValueError("Пісні з цього проєкту зараз немає в бібліотеці")
    if songs_done([sid],True)!=1:
        raise ValueError("Пісня вже недоступна")
    outputs_changed()
    return {"ok":True,"n":1,"song_id":sid,**scan_library()}


def mark_new_output(path):
    """Тільки новий успішний ролик потрапляє в Початок; старі не чіпаємо."""
    key = str(Path(path).resolve())
    with SETTINGS_LOCK:
        st = load_settings()
        pending = dict(st.get("video_review") or {})
        pending[key] = time.time()
        st["video_review"] = pending
        _save_settings(st)
    outputs_changed()


def review_output(path):
    """Явне підтвердження перегляду: Початок → Не викладено,
    без публікації, копіювання, перейменування або видалення файлів."""
    state = output_review_state(path)
    if state != "start":
        return {"ok": True, "review_state": state, "changed": False}
    key = str(Path(path).resolve())
    with SETTINGS_LOCK:
        st = load_settings()
        pending = dict(st.get("video_review") or {})
        changed = key in pending
        pending.pop(key, None)
        st["video_review"] = pending
        _save_settings(st)
    outputs_changed()
    return {"ok": True, "review_state": output_review_state(path), "changed": changed}


def set_output_status(paths, state):
    """Перенесення між вкладками — лише локальні позначки, файли не чіпаємо."""
    if state not in ("start", "unpub", "pub"):
        raise ValueError("Невідома вкладка готових роликів")
    if not isinstance(paths, list) or not paths or len(paths) > 300:
        raise ValueError("Вибери від 1 до 300 роликів")
    # Перевіряємо весь список до запису. Сторонні файли, копії й кошик відхиляємо.
    chosen = {}
    for raw in paths:
        if not isinstance(raw, str) or not raw:
            raise ValueError("Некоректний шлях до ролика")
        f = Path(raw).resolve()
        if (not f.is_file() or f.suffix.lower() != ".mp4" or OUT_DIR.resolve() not in f.parents
                or TRASH_NAME in f.parts or f.parent.name in ("На завантаження", "Підсумки року")
                or not is_main_video(f)):
            raise ValueError("Ролик уже недоступний у готових відео")
        chosen[str(f)] = raw
    with SETTINGS_LOCK:
        st = load_settings()
        pubs = dict(st.get("published") or {})
        pending = dict(st.get("video_review") or {})
        changed = 0
        for key, raw in chosen.items():
            published = pubs.get(key) or pubs.get(raw)
            old = "pub" if published else "start" if pending.get(key) else "unpub"
            if old != state:
                changed += 1
            if raw != key:
                pubs.pop(raw, None)
            if state == "pub":
                pubs[key] = published or time.strftime("%Y-%m-%d")
                pending.pop(key, None)
            else:
                pubs.pop(key, None)
                if state == "start":
                    pending.setdefault(key, time.time())
                else:
                    pending.pop(key, None)
        st["published"], st["video_review"] = pubs, pending
        _save_settings(st)
    outputs_changed()
    return {"ok": True, "n": len(chosen), "changed": changed, "review_state": state}


def set_published(paths, on=True):
    """Н67: позначка «Опубліковано» (дата) для роликів."""
    outputs_changed()
    with SETTINGS_LOCK:
        st = load_settings()
        pubs = dict(st.get("published") or {})
        pending = dict(st.get("video_review") or {})
        for pth in paths:
            if on:
                pubs[str(pth)] = time.strftime("%Y-%m-%d")
                pending.pop(str(Path(pth).resolve()), None)
            else:
                pubs.pop(str(pth), None)
        # прибираємо записи про файли, яких уже немає
        pubs = {k: v for k, v in pubs.items() if Path(k).exists()}
        st["published"] = pubs
        st["video_review"] = pending
        _save_settings(st)
    outputs_changed()
    return {"ok": True, "n": len(paths)}


def set_note(path, note):
    """Н75: коротка нотатка до готового ролика."""
    outputs_changed()
    note = str(note or "").strip()[:200]
    with SETTINGS_LOCK:
        st = load_settings()
        notes = dict(st.get("video_notes") or {})
        if note:
            notes[str(path)] = note
        else:
            notes.pop(str(path), None)
        st["video_notes"] = {k: v for k, v in notes.items() if Path(k).exists()}
        _save_settings(st)
    return {"ok": True, "note": note}


def outputs_csv():
    """Н76: усі готові ролики в таблицю (відкривається в Excel чи Google Таблицях)."""
    import csv
    rows = list_outputs()
    dst = OUT_DIR / f"Список роликів {time.strftime('%Y-%m-%d')}.csv"
    with open(dst, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Назва", "Дата", "Час", "Розмір, МБ", "8D", "Викладено", "Нотатка", "Файл"])
        for o in rows:
            w.writerow([o["title"], time.strftime("%d.%m.%Y", time.localtime(o["time"])), time.strftime("%H:%M", time.localtime(o["time"])),
                        f"{o['size'] / 1048576:.1f}".replace(".", ","), "так" if o.get("has8d") else "", o.get("published") or "",
                        o.get("note") or "", o["path"]])
    return {"ok": True, "path": str(dst), "n": len(rows)}


def build_project(video_ids, song_id, song_start, req, lyrics="", song_end=None):
    vids = [FILES[v] for v in video_ids if v in FILES]
    song = FILES.get(song_id)
    if not vids or not song:
        raise ValueError("Потрібні відео і пісня")
    clips = [{"path": v["path"], "duration": v["duration"], "src_start": 0.0,
              "transition": "fade", "trans_dur": 0.4, "focus": 0.5} for v in vids]
    start = max(0.0, min(float(song_start or 0), song["duration"] - 1))
    if song_end:                                    # шматок вибрано вручну: відео підганяємо під нього
        length = max(1.0, min(float(song_end), song["duration"]) - start)
        E.fit_clips(clips, length)
    else:                                           # шматок = довжина відео
        length = min(E.video_total(clips), song["duration"] - start)
    p = E.new_project()
    p.update(song=song["path"], song_name=song.get("name", ""), song_start=start,
             song_duration=length, clips=clips, lyrics=lyrics,
             format=req.get("format", "vertical"), language=req.get("language", ""),
             quality=req.get("quality", "fast"), eight_d=bool(req.get("eight_d")),
             eight_d_preset=req.get("eight_d_preset", "soft"), mp3=bool(req.get("mp3")),
             volume=max(0.2, min(3.0, float(req.get("volume", 1.0) or 1.0))),
             vq=E.vq_clean(req.get("vq") or load_settings().get("vq")))
    p["style"] = default_style()
    p["style"].update(req.get("style") or {})
    return p


VARIANT_KEEP = ("logo_text", "logo_speed", "format", "size", "logo_img", "logo_pos", "logo_op", "logo_size", "bg_media",
                "bg_dim", "bg_list", "bg_every", "bg_trans", "grade", "particles", "audio_eq", "echo_tail", "vboost", "desc_tpl")


def run_variant(req):
    """Н94: той самий ролик (ті самі слова й правки часу) — ще раз в іншому шаблоні, окремим файлом."""
    try:
        src = PROJECTS.get(req.get("pid"))
        t = req.get("template")
        if not src or t not in LY.TEMPLATES:
            raise ValueError("Ролик чи шаблон недоступний")
        p = json.loads(json.dumps({k: v for k, v in src.items() if not k.startswith("_") and k not in ("prev", "pid", "ver_max") + VER_KEYS}))
        for k in [k for k in p if k.startswith("out") and k != "output"] + ["output8d", "mp3_main", "mp3_8d", "thumb"]:
            p.pop(k, None)
        old = p.get("lyric") or {}
        p["lyric"] = {**{k: v for k, v in old.items() if k in VARIANT_KEEP}, **LY.TEMPLATES[t]["look"], "template": t}
        for k in VARIANT_KEEP:
            if k in old:
                p["lyric"][k] = old[k]
        set_job(batch_i=0, batch_n=1, message=f"Роблю версію в шаблоні «{LY.TEMPLATES[t]['name']}»…")
        t_start = time.time()
        pid = make_one(p, output_path(p), recognized=True)
        add_stats(True, time.time() - t_start, p.get("song_duration", 0), p.get("_render_s", 0),
                  name=Path(p.get("song_name") or p["song"]).stem, tpl=LY.TEMPLATES[t]["name"])
        set_job(busy=False, stage="done", progress=1.0,
                result={"mode": "single", "items": [item_payload(pid)], "folder": str(OUT_DIR)})
    except Cancelled:
        set_job(busy=False, stage="cancelled")
    except Exception as e:
        if JOB.get("cancel"):
            set_job(busy=False, stage="cancelled")
            return
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


def prev_video(pid):
    """Н100: адреса попередньої версії — для порівняння поруч."""
    p = PROJECTS.get(pid)
    if not p or not p.get("output") or not _prev_path(p["output"]).exists():
        raise ValueError("Попередньої версії немає — вона з'являється після «Зберегти відео»")
    f = _prev_path(p["output"])
    return {"ok": True, "prev": f"/media/{register_file(f, 'result')}?v={int(f.stat().st_mtime)}",
            "cur": f"/media/{register_file(p['output'], 'result')}?v={int(Path(p['output']).stat().st_mtime)}"}


def set_cover(req):
    """Н101: обкладинка з вибраного моменту ролика."""
    p = PROJECTS.get(req.get("pid"))
    if not p or not Path(p.get("output", "")).exists():
        raise ValueError("Цей ролик уже недоступний")
    t = max(0.0, min(float(p.get("song_duration") or 1) - 0.05, float(req.get("t") or 0)))
    out = Path(p["output"])
    dst = out.with_name(out.stem + " — обкладинка.jpg")
    if p.get("kind") == "lyric":
        wd = tempfile.mkdtemp(prefix="avt_cov_")
        try:
            LY.render_lyric_frame(p, t, dst, wd)
        finally:
            shutil.rmtree(wd, ignore_errors=True)
    else:
        run_ff([E.FFMPEG, "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(out), "-frames:v", "1", "-q:v", "2", str(dst)], "зробити обкладинку")
    p["out_cover"] = str(dst)
    p["cover_t"] = round(t, 2)
    save_project(p)
    return {"ok": True, "path": str(dst), "url": f"/media/{register_file(dst, 'result')}?v={int(time.time())}", "item": item_payload(p["pid"])}


def _write_png(path, w, h, px):
    """RGBA-картинка без сторонніх бібліотек: px(x, y) → (r, g, b, a)."""
    import zlib, struct
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw.extend(px(x, y))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def _rr_inside(x, y, w, h, r):
    """Чи точка (x, y) усередині прямокутника w×h із заокругленням r (з м'яким краєм 0..1)."""
    cx = min(max(x, r), w - r)
    cy = min(max(y, r), h - r)
    d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
    return max(0.0, min(1.0, r - d + 0.5))


def phone_assets(sw, sh):
    """Маска екрана (заокруглені кути) і корпус телефона — малюються один раз і кешуються."""
    d = E.DATA_DIR / "phone"
    d.mkdir(parents=True, exist_ok=True)
    mask, body = d / f"mask_{sw}x{sh}.png", d / f"body_{sw}x{sh}.png"
    r = int(min(sw, sh) * 0.09)
    b = max(10, int(min(sw, sh) * 0.035))
    if not mask.exists():
        _write_png(mask, sw, sh, lambda x, y: (255, 255, 255, int(255 * _rr_inside(x + 0.5, y + 0.5, sw, sh, r))))
    if not body.exists():
        W_, H_ = sw + 2 * b, sh + 2 * b
        nw, nh = int(sw * 0.28), int(b * 1.6)          # «чубчик» камери вгорі

        def px(x, y):
            outer = _rr_inside(x + 0.5, y + 0.5, W_, H_, r + b)
            inner = _rr_inside(x + 0.5 - b, y + 0.5 - b, sw, sh, r) if b <= x < b + sw and b <= y < b + sh else 0.0
            notch = 1.0 if (abs(x - W_ / 2) < nw / 2 and b <= y < b + nh) else 0.0
            a = max(outer * (1 - inner), notch * outer)
            edge = outer * (1 - _rr_inside(x + 0.5 - 2, y + 0.5 - 2, W_ - 4, H_ - 4, r + b - 2))   # тонкий світлий кант
            c = int(18 + 70 * edge)
            return (c, c, c + 4, int(255 * a))
        _write_png(body, W_, H_, px)
    return mask, body, b


def make_phone(req):
    """Н104: ролик у рамці телефона на розмитому фоні (16:9) — для YouTube, реклами, презентацій."""
    p = PROJECTS.get(req.get("pid"))
    if not p or not Path(p.get("output", "")).exists():
        raise ValueError("Цей ролик уже недоступний")
    out = Path(p["output"])
    dst = out.with_name(out.stem + " — у телефоні.mp4")
    fresh = not dst.exists()
    vw, vh = E.video_size(str(out))
    W_, H_ = 1920, 1080
    sh = 900 if vh >= vw else int(min(900, 1500 * vh / vw)) // 2 * 2
    sw = int(sh * vw / vh) // 2 * 2
    mask, body, b = phone_assets(sw, sh)
    x, y = (W_ - sw) // 2, (H_ - sh) // 2
    fc = (f"[0:v]scale={W_}:{H_}:force_original_aspect_ratio=increase,crop={W_}:{H_},boxblur=30:3,eq=brightness=-0.18:saturation=1.2[bg];"
          f"[0:v]scale={sw}:{sh},format=rgba[sc];[1:v]format=gray,scale={sw}:{sh}[m];[sc][m]alphamerge[scr];"
          f"[bg][scr]overlay={x}:{y}[a];[2:v]format=rgba[bd];[a][bd]overlay={x - b}:{y - b},format=yuv420p[v]")
    tmp = dst.with_name(dst.stem + ".new.mp4")
    run_ff([E.FFMPEG, "-y", "-v", "error", "-i", str(out), "-loop", "1", "-i", str(mask), "-loop", "1", "-i", str(body),
            "-filter_complex", fc, "-map", "[v]", "-map", "0:a?", "-shortest", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-c:a", "copy", "-movflags", "+faststart", str(tmp)], "зробити ролик у телефоні")
    os.replace(tmp, dst)
    p["out_phone"] = str(dst)
    save_project(p)
    if fresh:
        mark_new_output(dst)
    return {"ok": True, "path": str(dst), "item": item_payload(p["pid"])}


def make_gif(req):
    """Н96: коротке GIF-прев'ю (3 с з приспіву) поруч із роликом — для сторіз, чатів, реклами."""
    p = PROJECTS.get(req.get("pid"))
    if not p or not Path(p.get("output", "")).exists():
        raise ValueError("Цей ролик уже недоступний")
    out = Path(p["output"])
    dst = out.with_name(out.stem + " — прев'ю.gif")
    dur = float(p.get("song_duration") or 3)
    ln = min(3.0, dur)
    t0 = max(0.0, min(dur - ln, cover_time(p) - 1.6))
    w = int(req.get("width") or 360)
    pal = out.with_name(out.stem + ".pal.png")
    try:
        run_ff([E.FFMPEG, "-y", "-v", "error", "-ss", f"{t0:.2f}", "-t", f"{ln:.2f}", "-i", str(out), "-vf",
                f"fps=12,scale={w}:-2:flags=lanczos,palettegen=stats_mode=diff", str(pal)], "зробити палітру GIF")
        run_ff([E.FFMPEG, "-y", "-v", "error", "-ss", f"{t0:.2f}", "-t", f"{ln:.2f}", "-i", str(out), "-i", str(pal),
                "-lavfi", f"fps=12,scale={w}:-2:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=4",
                "-loop", "0", str(dst)], "зробити GIF")
    finally:
        pal.unlink(missing_ok=True)
    p["out_gif"] = str(dst)
    save_project(p)
    return {"ok": True, "path": str(dst), "size": dst.stat().st_size, "item": item_payload(p["pid"])}


def output_path(p, folder=None, prefix=""):
    """Кожен ролик — у власній папці: там відео, 8D-відео і MP3.
    Один ролик: Avtomontazh/<пісня дата>/<пісня>.mp4; пачка: Пачка …/01 <пісня>/<пісня>.mp4"""
    base = Path(folder or OUT_DIR)
    song = Path(p.get("song_name") or p["song"]).stem
    artist, title = (song.split(" - ", 1) if " - " in song else ("", song))
    pat = (load_settings().get("name_pattern") or "{song}").strip() or "{song}"
    tpl_name = LY.TEMPLATES.get((p.get("lyric") or {}).get("template") or "", {}).get("name", "") if p.get("kind") == "lyric" else ""
    try:
        line = chorus_line(p) if "{line}" in pat else ""
        raw = pat.format(song=song, artist=artist.strip(), title=title.strip(), template=tpl_name, line=line[:40],
                         date=time.strftime("%Y-%m-%d"), time=time.strftime("%H-%M"))
    except (KeyError, IndexError, ValueError):
        raw = song
    stem = re.sub(r"[^\w\- ()]+", "", raw).strip(" -")[:60] or "video"
    if p.get("full"):
        stem = stem[:48].rstrip(" -") + " (вся пісня)"
    fpat = (load_settings().get("folder_pattern") or "").strip()
    if fpat and not prefix:                               # свій шаблон назви папки ролика
        try:
            fraw = fpat.format(song=song, artist=artist.strip(), title=title.strip(), template=tpl_name,
                               date=time.strftime("%Y-%m-%d"), time=time.strftime("%H-%M"))
            fstem = re.sub(r"[^\w\- ()]+", "", fraw).strip(" -")[:60]
        except (KeyError, IndexError, ValueError):
            fstem = ""
    else:
        fstem = ""
    name = f"{prefix}{stem}" if prefix else (fstem or f"{stem} {time.strftime('%Y-%m-%d %H-%M')}")
    d, n = base / name, 2
    while d.exists() and any(d.iterdir()):
        d = base / f"{name} ({n})"
        n += 1
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{stem}.mp4"


QSV_BAD = [os.name != "nt" or bool(os.environ.get("AVT_NO_QSV"))]


def probe_quality(path):
    """Що насправді вийшло у файлі: розмір кадру, к/с, бітрейт — щоб показати поруч із вибраною якістю."""
    try:
        r = subprocess.run([E.FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,avg_frame_rate,codec_name,profile:format=duration,bit_rate,size",
                            "-of", "json", str(path)], capture_output=True, text=True, timeout=30, creationflags=E.NO_WINDOW)
        j = json.loads(r.stdout or "{}"); v = (j.get("streams") or [{}])[0]; f = j.get("format") or {}
        num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
        fps = float(num) / float(den or 1) if float(den or 1) else 0
        return {"w": v.get("width"), "h": v.get("height"), "fps": round(fps, 2), "codec": v.get("codec_name"),
                "mbps": round(float(f.get("bit_rate") or 0) / 1e6, 1), "mb": round(float(f.get("size") or 0) / 1e6, 1)}
    except Exception:
        return {}


def render(p, out):
    r = _render(p, out)
    q = probe_quality(out)
    if q:
        p["vq_real"] = q
        W, H = (LY.LYRIC_FORMATS.get(p.get("format", "vertical"), LY.LYRIC_FORMATS["vertical"])[:2]
                if p.get("kind") == "lyric" else E.frame_size(p))
        if p.get("draft"):
            W, H = W // 4 * 2, H // 4 * 2
        else:
            W, H = E.vq_scale(p, W, H)
        want = E.vq_of(p)
        if (q.get("w"), q.get("h")) != (W, H) or abs((q.get("fps") or 0) - want["fps"]) > 0.5:
            log(f"Увага: якість ролика не збігається з вибраною — {q.get('w')}×{q.get('h')} {q.get('fps')} к/с замість {W}×{H} {want['fps']} к/с")
    return r


def _render(p, out):
    for enc in (["x264"] if QSV_BAD[0] or not E.vq_allows_qsv(p) else ["qsv", "x264"]):
        try:
            return render_once(p, out, enc)
        except Cancelled:
            raise
        except RuntimeError:
            if enc != "qsv":
                raise
            QSV_BAD[0] = True                     # апаратний кодувальник не спрацював — далі без нього
            log("Quick Sync недоступний, кодую звичайним способом:\n" + traceback.format_exc()[-800:])


def render_once(p, out, encoder):
    ease_for_render()
    set_job(stage="render", progress=0.0, message="Монтую відео…")
    wd = tempfile.mkdtemp(prefix="avt_")
    if p.get("kind") == "lyric":
        set_job(message="Малюю відео за текстом…")
        group = LY.ProcGroup()
        RENDER_PROC[0] = group
        try:
            r = LY.render_lyric(p, out, wd, encoder=encoder, on_progress=lambda v: set_job(progress=v), group=group,
                                cache_dir=E.DATA_DIR / "segs" / p.setdefault("seg_id", uuid.uuid4().hex[:12]))
            log(f"Відео: перемальовано шматків {r['redrawn']} з {r['segments']}.")
        except RuntimeError:
            if JOB.get("cancel"):
                raise Cancelled()
            raise
        finally:
            RENDER_PROC[0] = None
        if JOB.get("cancel"):
            raise Cancelled()
        shutil.rmtree(wd, ignore_errors=True)
        return
    cmd, total = E.build_render_cmd(p, out, wd, preview=False, encoder=encoder, hwaccel=(encoder == "qsv"))
    proc = subprocess.Popen(cmd, cwd=wd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, creationflags=E.NO_WINDOW)
    RENDER_PROC[0] = proc
    for line in proc.stdout:
        v = E.parse_progress(line.strip(), total)
        if v is not None:
            set_job(progress=v)
    err = proc.stderr.read()
    RENDER_PROC[0] = None
    if JOB.get("cancel"):
        raise Cancelled()
    if proc.wait() != 0:
        raise RuntimeError("FFmpeg не зміг змонтувати відео:\n" + err[-1500:])
    shutil.rmtree(wd, ignore_errors=True)


VER_KEYS = ("ver_id", "ver_n", "ver_t", "ver_note", "ver_name", "ver_star")
PREV_KEYS = ("phrases", "style", "lyric", "volume", "eight_d", "eight_d_preset", "mp3", "loop", "draft", "vq", "vq_real") + VER_KEYS


def _prev_path(f):
    f = Path(f)
    return f.with_name(f.stem + ".prev" + f.suffix)


def _keep_copy(src, dst):
    src, dst = Path(src), Path(dst)
    dst.unlink(missing_ok=True)
    try:
        os.link(src, dst)                     # без копіювання: стара версія лишається, коли нову підмінять
    except OSError:
        shutil.copy2(src, dst)


def keep_prev(p, snap):
    """Н82: перед «Зберегти відео» відкладаємо поточний ролик і правки, щоб можна було повернутись."""
    try:
        _keep_copy(p["output"], _prev_path(p["output"]))
        o8 = p.get("output8d")
        if o8 and Path(o8).exists():
            _keep_copy(o8, _prev_path(o8))
        p["prev"] = snap
    except Exception as e:
        p.pop("prev", None)
        log(f"Попередню версію не збережено: {e}")


def undo_rerender(pid):
    """Н82: повертає ролик і правки, як було до останнього «Зберегти відео». Повторне натискання — знову нова версія."""
    p = PROJECTS.get(pid)
    if not p:
        raise ValueError("Цей ролик уже недоступний для редагування")
    snap = p.get("prev")
    out = Path(p["output"])
    if not snap or not _prev_path(out).exists():
        raise ValueError("Попередньої версії немає — вона з'являється після «Зберегти відео»")
    ver_ensure(p)
    cur = json.loads(json.dumps({k: p.get(k) for k in PREV_KEYS}))
    ver_archive(p, cur)                           # те, що було щойно, теж лишається в історії
    for f in [out] + ([Path(p["output8d"])] if p.get("output8d") and _prev_path(p["output8d"]).exists() else []):
        sw = f.with_name(f.stem + ".swap" + f.suffix)
        os.replace(f, sw)
        os.replace(_prev_path(f), f)
        os.replace(sw, _prev_path(f))
    for k in PREV_KEYS:
        if snap.get(k) is None:
            p.pop(k, None)
        else:
            p[k] = snap[k]
    p["prev"] = cur
    outputs_changed()
    make_thumb(p)
    save_project(p)
    export_extras(p)
    return item_payload(pid)


def patiently(fn, wait=2.5):
    """Windows не дає чіпати файл, поки його хтось читає (перегляд, антивірус). Це мить — пробуємо ще трохи."""
    end = time.time() + wait
    while True:
        try:
            return fn()
        except PermissionError:
            if time.time() > end:
                raise
            time.sleep(0.15)


def replace_file(tmp, out):
    """Підміняє файл; якщо він відкритий у плеєрі — зберігає поруч з часом у назві."""
    outputs_changed()
    out = Path(out)
    try:
        patiently(lambda: os.replace(tmp, out))
    except OSError:
        out = out.with_name(out.stem + time.strftime(" %H-%M-%S") + out.suffix)
        os.replace(tmp, out)
    return out


def run_ff(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=E.NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"Не вдалось {what}:\n" + r.stderr[-800:])


def make_8d(p):
    """8D-версія відео (якщо увімкнено) і окремі MP3 (якщо увімкнено)."""
    out = Path(p["output"])
    p.pop("output8d", None)
    if p.get("eight_d"):
        set_job(stage="render", message="Роблю 8D-версію звуку…")
        out8 = E.eight_d_path(out)
        tmp = out8.with_name(out8.stem + ".new.mp4")
        run_ff(E.build_8d_cmd(out, tmp, p.get("eight_d_preset", "soft"), ab=E.audio_bitrate(p)), "зробити 8D-версію")
        p["output8d"] = str(replace_file(tmp, out8))
    p.pop("mp3_main", None)
    p.pop("mp3_8d", None)
    if p.get("mp3"):
        set_job(stage="render", message="Зберігаю звук окремо (MP3)…")
        for src_key, dst_key in (("output", "mp3_main"), ("output8d", "mp3_8d")):
            if p.get(src_key):
                src = Path(p[src_key])
                tmp = src.with_name(src.stem + ".new.mp3")
                run_ff(E.build_mp3_cmd(src, tmp), "зберегти MP3")
                p[dst_key] = str(replace_file(tmp, src.with_suffix(".mp3")))


def cover_time(p):
    """Момент для обкладинки: кінець фрази з рядком приспіву (тоді на екрані видно весь рядок)."""
    phs = [ph for ph in (p.get("phrases") or []) if ph.get("words")]
    if not phs:
        return min(1.0, float(p.get("song_duration") or 2) / 3)
    ch = set(chorus_line(p).lower().split())
    def score(ph):
        ws = [str(w.get("text", "")).strip().lower().strip(",.!?") for w in ph["words"]]
        return (sum(1 for w in ws if w in ch), len(ws))
    best = max(phs, key=score)
    end = float(best.get("end") or best["words"][-1].get("e") or best["start"])
    return max(0.1, min(float(p.get("song_duration") or end) - 0.1, end - 0.12))


def make_cover(p):
    """Н65: обкладинка для публікації (повний розмір) поруч із роликом — кадр, де на екрані рядок приспіву."""
    p.pop("out_cover", None)
    if load_settings().get("make_cover", True) is False or not p.get("output") or not Path(p["output"]).exists():
        return
    out = Path(p["output"])
    dst = out.with_name(out.stem + " — обкладинка.jpg")
    t = float(p["cover_t"]) if p.get("cover_t") is not None else cover_time(p)       # Н101: свій кадр, якщо вибрано
    t = min(t, float(p.get("song_duration") or t + 1) - 0.05)
    try:
        if p.get("kind") == "lyric":                  # чистий кадр без стиснення відео
            wd = tempfile.mkdtemp(prefix="avt_cov_")
            try:
                LY.render_lyric_frame(p, t, dst, wd)
            finally:
                shutil.rmtree(wd, ignore_errors=True)
        else:
            E.run([E.FFMPEG, "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(out), "-frames:v", "1", "-q:v", "2", str(dst)])
        p["out_cover"] = str(dst)
    except Exception as e:
        log(f"Обкладинка не вийшла: {e}")


def make_thumb(p):
    try:
        th = Path(tempfile.mkdtemp(prefix="avt_th_")) / "thumb.jpg"
        E.thumbnail(p["output"], th, 300)
        p["thumb"] = f"/media/{register_file(th, 'thumb')}"
    except Exception:
        p["thumb"] = ""


def recognize_into(p, visible=lambda: True):
    """Розпізнає пісню (у процесі-працівнику) і ділить слова на фрази.
    visible() == False — розпізнавання йде у фоні (пачка), прогрес не показуємо."""
    p["_t_recog0"] = time.time()
    quality = p.get("quality", "fast")
    ram = E.free_ram_gb()
    if quality == "accurate" and ram is not None and ram < 3:     # мало пам'яті — легша модель, щоб не зависло
        quality = "balanced"
        log(f"Вільної пам'яті {ram:.1f} ГБ — розпізнаю якістю «Збалансовано» замість «Точно».")
    if visible():
        set_job(stage="prepare", progress=0.0, message="Готую розпізнавання…")
    WORKER.prepare(quality)

    def on_event(ev):
        if not visible():
            return
        if ev["type"] == "stage":
            st = {"download": "prepare", "load": "prepare", "cut": "recognize"}.get(ev["stage"], ev["stage"])
            set_job(stage=st, progress=0.0, message=ev.get("message", ""))
        elif ev["type"] == "progress":
            kw = {"progress": ev.get("v", 0)}
            if ev.get("message"):
                kw["message"] = ev["message"]
            set_job(**kw)
    res = WORKER.call({"cmd": "recognize", "song": p["song"], "start": p["song_start"],
                       "duration": p["song_duration"], "quality": quality,
                       "language": p["language"], "lyrics": p["lyrics"], "need_music": bool(p.get("minus")),
                       "align": bool(p.get("align"))}, on_event)
    if JOB.get("cancel"):
        raise Cancelled()
    p["vocals_wav"], p["music_wav"] = res.get("vocals") or "", res.get("music") or ""
    p["align_note"] = res.get("align_note") or ""
    aligned = p["align_note"].startswith("текст прикладено")
    if p["align_note"]:
        log("Точне вирівнювання: " + p["align_note"])
    p["words"] = res["words"]
    p["env"] = res.get("env") or []
    # вставлено текст цілої пісні, а ролик — зі шматка: беремо лише ту частину, яку там співають
    part = E.crop_lyrics(p["lyrics"], p["words"], float(p.get("song_start") or 0), float(p["song_duration"]))
    p["_recog_s"] = round(time.time() - p.pop("_t_recog0", time.time()), 1)
    if p.get("kind") == "lyric":                   # ліричне відео: фрази по рядках пісні, до N слів
        mw = int((p.get("lyric") or {}).get("max_words", LY.LYRIC_DEFAULTS["max_words"]))
        p["phrases"] = E.words_to_phrases(p["words"], p["song_duration"], mw, 26, part, env=p["env"], refine=not aligned, lead=learn_state()["lead"],
                                         song_start=float(p.get("song_start") or 0))
        n = E.apply_lrc(p["phrases"], part, float(p.get("song_start") or 0), float(p["song_duration"]))
        if n:
            log(f"За часом рядків з LRC виправлено фраз: {n}.")
        apply_learn(p)
        return
    W, H = E.frame_size(p)
    st = E.phrase_style(p["style"], {})
    p["phrases"] = E.words_to_phrases(p["words"], p["song_duration"], int(st["max_words"]),
                                      int(E.max_line_chars(st, W, H) * 1.5), part, env=p["env"])


def copy_to_upload(p):
    """Готовий ролик ще й у папку «На завантаження» — щоб усі нові ролики були в одному місці."""
    if not load_settings().get("upload_dir_on"):
        return
    try:
        d = OUT_DIR / "На завантаження"
        d.mkdir(parents=True, exist_ok=True)
        src = Path(p["output"])
        dst = d / src.name
        n = 2
        while dst.exists():
            dst = d / f"{src.stem} ({n}){src.suffix}"
            n += 1
        try:
            os.link(src, dst)                             # без зайвого місця на диску
        except OSError:
            shutil.copyfile(src, dst)
    except Exception as e:
        log(f"Не вдалось скопіювати в «На завантаження»: {e}")


def make_variants(p):
    """slowed + reverb / sped up — окремими відео поруч."""
    for key in ("slowed", "spedup"):
        p.pop("out_" + key, None)
    for key in p.get("speed_variants") or []:
        if key not in E.SPEED_VARIANTS:
            continue
        set_job(stage="render", message=f"Роблю версію «{E.SPEED_VARIANTS[key]['name']}»…")
        out = Path(p["output"])
        dst = out.with_name(f"{out.stem} ({E.SPEED_VARIANTS[key]['name']}).mp4")
        tmp = dst.with_name(dst.stem + ".new.mp4")
        what = "зробити версію " + E.SPEED_VARIANTS[key]["name"]
        try:
            run_ff(E.build_speed_copy(out, tmp, key, ab=E.audio_bitrate(p)), what)
            if abs(E.media_duration(tmp) - E.media_duration(out) / E.SPEED_VARIANTS[key]["k"]) > 0.4:
                raise RuntimeError("тривалість не збіглась")
        except Exception as e:
            if JOB.get("cancel"):
                raise
            log(f"Швидкий спосіб не спрацював ({str(e)[:120]}) — перекодовую.")
            run_ff(E.build_speed_cmd(out, tmp, key, E.video_enc_args(p, "x264", "animation"), ab=E.audio_bitrate(p)), what)
        p["out_" + key] = str(replace_file(tmp, dst))


FMT_SUFFIX = {"vertical": "9x16", "portrait": "4x5", "square": "1x1", "wide": "16x9", "classic": "4x3"}


def make_formats(p):
    """Ще формати з того самого проєкту (1:1, 16:9…) — без нового розпізнавання, окремими файлами поруч."""
    for k in list(p):
        if k.startswith("out_fmt_"):
            p.pop(k)
    if p.get("kind") != "lyric":
        return
    for fmt in p.get("extra_formats") or []:
        if fmt == p.get("format") or fmt not in LY.LYRIC_FORMATS:
            continue
        set_job(stage="render", progress=0.0, message=f"Роблю формат {LY.LYRIC_FORMATS[fmt][2]}…")
        out = Path(p["output"])
        dst = out.with_name(f"{out.stem} ({FMT_SUFFIX.get(fmt, fmt)}).mp4")
        q = {**p, "format": fmt, "seg_id": f"{p.setdefault('seg_id', uuid.uuid4().hex[:12])}-{fmt}"}
        tmp = dst.with_name(dst.stem + ".new.mp4")
        render(q, tmp)
        p["out_fmt_" + fmt] = str(replace_file(tmp, dst))


def make_minus(p):
    """Мінусовка шматка (без голосу) — mp3 поруч з роликом. Голос уже відділено при розпізнаванні."""
    p.pop("out_minus", None)
    if not p.get("minus"):
        return
    src = p.get("music_wav")
    if not src or not Path(src).exists():
        log("Мінусовку не зроблено: немає відділеної музики (розпізнай пісню ще раз).")
        return
    set_job(stage="render", message="Роблю мінусовку…")
    out = Path(p["output"])
    dst = out.with_name(f"{out.stem} (мінус).mp3")
    tmp = dst.with_name(dst.stem + ".new.mp3")
    total = float(p["song_duration"])
    run_ff([E.FFMPEG, "-y", "-v", "error", "-i", str(src), "-t", f"{total:.3f}", "-filter_complex", f"[0:a]{E.audio_chain(p, total)}[a]", "-map", "[a]",
            "-c:a", "libmp3lame", "-b:a", "256k", str(tmp)], "зробити мінусовку")
    p["out_minus"] = str(replace_file(tmp, dst))


# ============================================================ розклад публікацій ==
def schedule_list():
    items = [x for x in (load_settings().get("schedule") or []) if Path(x.get("path", "")).exists() or x.get("done")]
    return sorted(items, key=lambda x: (x.get("date", ""), x.get("title", "")))


def schedule_add(it):
    with SETTINGS_LOCK:
        cur = [x for x in (load_settings().get("schedule") or []) if x.get("path") != it["path"]]
        cur.append({"path": str(it["path"]), "title": str(it.get("title") or Path(it["path"]).stem)[:80],
                    "date": str(it["date"])[:10], "platform": str(it.get("platform") or "")[:20], "done": False})
        set_setting("schedule", cur[-300:])


def schedule_set(path, **kw):
    with SETTINGS_LOCK:
        cur = load_settings().get("schedule") or []
        for x in cur:
            if x.get("path") == path:
                x.update(kw)
        set_setting("schedule", [x for x in cur if not kw.get("_remove") or x.get("path") != path])


def edits_key(p):
    import hashlib as _h
    return f"{float(p.get('song_start') or 0):.2f}-{float(p['song_duration']):.2f}|" + \
        _h.md5(E.clean_lyrics_text(p.get("lyrics") or "").encode("utf-8")).hexdigest()[:8]


def remember_edits(p):
    """Виправлений вручну час слів запам'ятовується для цієї пісні, шматка і тексту."""
    if p.get("kind") != "lyric" or not p.get("song"):
        return
    try:
        sid = song_id(Path(p["song"]))
        ed = song_data(sid).get("edits") or {}
        ed[edits_key(p)] = {"phrases": p["phrases"], "time": time.time(), **({"auto": p["auto0"]} if p.get("auto0") else {})}
        if len(ed) > 8:                                   # тримаємо останні 8 шматків пісні
            ed = dict(sorted(ed.items(), key=lambda kv: -kv[1].get("time", 0))[:8])
        save_song_data(sid, edits=ed)
    except Exception as e:
        log(f"Не вдалось запам'ятати виправлення: {e}")


def merge_edits(saved, auto, fresh):
    """Твої правки поверх нового розпізнавання. saved — фрази, як їх залишено; auto — де слова тоді поставила програма;
    fresh — фрази нового розпізнавання. Слова, які ти пересунула чи пересунув, лишаються на місці, решта бере новий час.
    Поділ на фрази, текст, кольори й усе інше — зі збережених правок."""
    import difflib
    out = json.loads(json.dumps(saved))
    S, A, F = _flat_words(out), [tuple(x) for x in auto], _flat_words(fresh)
    refs = [(ph, i, w) for ph in out for i, w in enumerate(ph.get("words", [])) if str(w.get("text", "")).strip()]

    def pairs(X):
        sm = difflib.SequenceMatcher(None, [x[0] for x in S], [x[0] for x in X], autojunk=False)
        return {b.a + k: X[b.b + k][1] for b in sm.get_matching_blocks() for k in range(b.size)}
    a, f = pairs(A), pairs(F)
    moved, shift = 0, {}
    for n, (_, t) in enumerate(S):
        if n in a and abs(t - a[n]) > 0.035:
            moved += 1
        elif n in a and n in f:
            shift[n] = f[n] - t
    t_prev = 0.0
    for n, (ph, i, w) in enumerate(refs):
        d = shift.get(n, 0.0)
        if d:
            for k in ("s", "e", "show", "hide"):
                if w.get(k) is not None:
                    w[k] = round(float(w[k]) + d, 3)
        if float(w.get("s", 0)) < t_prev:                  # порядок слів важливіший
            w["s"] = round(t_prev, 3)
        w["e"] = round(max(float(w.get("e", 0)), float(w["s"]) + 0.05), 3)
        t_prev = float(w["s"]) + 0.03
        if i == 0:
            ph["start"] = round(float(ph["start"]) + d, 3)
        if w is ph["words"][-1]:
            ph["end"] = round(float(ph["end"]) + d, 3)
    for k, ph in enumerate(out):                           # краї фраз: не раніше слів і не поверх наступної фрази
        if ph.get("words"):
            ph["start"] = min(float(ph["start"]), float(ph["words"][0]["s"]))
            ph["end"] = max(float(ph["end"]), float(ph["words"][-1]["s"]) + 0.12)
        if k and float(out[k - 1]["end"]) > float(ph["start"]):
            out[k - 1]["end"] = round(max(float(out[k - 1]["start"]) + 0.1, float(ph["start"])), 3)
    return out, moved, len(shift)


def use_saved_edits(p):
    """Той самий шматок і текст уже виправляли вручну — беремо твої виправлення замість нового розпізнавання."""
    if p.get("kind") != "lyric" or p.get("ignore_edits"):
        return False
    try:
        got = (song_data(song_id(Path(p["song"]))).get("edits") or {}).get(edits_key(p))
    except Exception:
        got = None
    if got and got.get("phrases"):
        p["auto0"] = _flat_words(p.get("phrases") or [])   # де слова поставила б програма зараз
        if got.get("auto") and p.get("phrases"):
            p["phrases"], moved, fresh = merge_edits(got["phrases"], got["auto"], p["phrases"])
            p["used_edits"] = moved or "text"
            log(f"Взято твої правки: пересунутих слів {moved}, решта {fresh} — з нового розпізнавання.")
            return True
        p["phrases"] = json.loads(json.dumps(got["phrases"]))
        p["used_edits"] = True
        log("Використано твої попередні виправлення часу слів для цього шматка.")
        return True
    return False


def make_one(p, out, recognized=False):
    if not recognized:
        recognize_into(p)
        if use_saved_edits(p):
            p.pop("auto_shown", None)              # це вже твої правки — вчитися нема на чому
    p["output"] = str(out)
    t_r = time.time()
    render(p, out)
    p["_render_s"] = time.time() - t_r
    make_8d(p)
    make_variants(p)
    make_minus(p)
    make_formats(p)
    make_thumb(p)
    make_cover(p)
    copy_to_upload(p)
    pid = uuid.uuid4().hex[:8]
    p["pid"] = pid
    PROJECTS[pid] = p
    save_project(p)
    export_extras(p)
    mark_new_output(p["output"])
    qc_async(p)
    return pid


def _ts(t, sep=","):
    t = max(0.0, t)
    h, m = int(t // 3600), int(t % 3600 // 60)
    return f"{h:02d}:{m:02d}:{int(t % 60):02d}{sep}{int(round((t % 1) * 1000)) % 1000:03d}"


def lyric_lines(p):
    lines = E.clean_lyrics_text(p.get("lyrics") or "").splitlines()
    if not lines:
        lines = [" ".join(w["text"] for w in x["words"]) for x in p.get("phrases", []) if x.get("words")]
    return [re.sub(r"\s+", " ", re.sub(r"\(.*?\)", "", ln)).strip(" ,.") for ln in lines if ln]


def chorus_line(p):
    """Рядок, який повторюється найчастіше (зазвичай — з приспіву); якщо повторів немає — найдовший з перших."""
    from collections import Counter
    lines = [ln for ln in lyric_lines(p) if 2 <= len(ln.split()) <= 9]
    if not lines:
        return ""
    cnt = Counter(ln.lower() for ln in lines)
    best, n = cnt.most_common(1)[0]
    if n > 1:
        return next(ln for ln in lines if ln.lower() == best)
    return max(lines[:4], key=len)


CAPTION_SIGNATURES = ("MusicL.F.", "00y.01h")


def caption_variants(p):
    """До чотирьох підписів з тексту пісні та два фірмові підписи."""
    lines = [ln for ln in lyric_lines(p) if 3 <= len(ln.split()) <= 10]
    out = []
    if lines:
        ch = chorus_line(p)
        if ch:
            out.append(f"{ch} 🎧")
        first = lines[0]
        if first != ch:
            out.append(f"«{first}…» — далі в ролику")
        longest = max(lines, key=len)
        if longest not in (ch, first):
            out.append(f"{longest} 💭")
        name = Path(p.get("song_name") or p.get("song") or "").stem
        out.append(f"Хто теж слухає це на повторі? 🔁 {name}".strip())
    # Фірмові підписи завжди доступні, навіть якщо тексту немає.
    return list(dict.fromkeys([*list(dict.fromkeys(out))[:4], *CAPTION_SIGNATURES]))


def export_extras(p):
    """Поруч із відео: субтитри SRT і LRC (текст із часом) та опис з хештегами для соцмереж."""
    try:
        out = Path(p["output"])
        ph = [x for x in p.get("phrases", []) if x.get("words")]
        srt, lrc = [], []
        for i, x in enumerate(ph, 1):
            text = " ".join(str(w["text"]).strip() for w in x["words"] if str(w["text"]).strip())
            srt.append(f"{i}\n{_ts(x['start'])} --> {_ts(x['end'])}\n{text}\n")
            m, sec = divmod(max(0.0, x["start"]), 60)
            lrc.append(f"[{int(m):02d}:{sec:05.2f}]{text}")
        out.with_suffix(".srt").write_text("\n".join(srt), encoding="utf-8")
        out.with_suffix(".lrc").write_text("\n".join(lrc) + "\n", encoding="utf-8")
        name = Path(p.get("song_name") or p.get("song") or out.stem).stem
        artist, title = (name.split(" - ", 1) + [""])[:2] if " - " in name else ("", name)
        first = next((" ".join(w["text"] for w in x["words"]) for x in ph), "")
        tag = lambda s: "#" + "".join(ch for ch in s.title() if ch.isalnum())
        txt = E.clean_lyrics_text(p.get("lyrics") or "") or first
        cyr = sum(1 for ch in txt.lower() if "а" <= ch <= "я" or ch in "іїєґ")
        lat = sum(1 for ch in txt.lower() if "a" <= ch <= "z")
        if cyr >= lat:                                    # хештеги мовою пісні
            gen = ["#текстпісні", "#українськамузика", "#музика", "#пісні", "#рекомендації", "#lyrics", "#fyp"]
        else:
            gen = ["#lyrics", "#songlyrics", "#music", "#lyricvideo", "#fyp", "#foryou", "#viral"]
        tags = [t for t in [tag(artist) if artist else "", tag(title), *gen] if len(t) > 1]
        sign = (p.get("lyric") or {}).get("logo_text") or ""
        hashtags = " ".join(dict.fromkeys(tags))
        line = chorus_line(p)
        tpl = ((p.get("lyric") or {}).get("desc_tpl") or "").strip()
        if tpl:                                          # свій шаблон опису (у наборі оформлення — окремий для кожного акаунта)
            try:
                desc = tpl.format(title=title.strip(), artist=artist.strip(), line=line or first, first=first,
                                  hashtags=hashtags, sign=sign) + "\n"
            except (KeyError, IndexError, ValueError):
                desc = tpl + "\n"
        else:
            desc = (f"{first}…\n\n🎵 {artist + ' — ' if artist else ''}{title}\n"
                    + (f"{sign}\n" if sign else "") + "\n" + hashtags + "\n")
        caps = caption_variants(p)
        if caps:                                         # готові короткі підписи — вибери один
            desc += "\n— Варіанти підпису —\n" + "\n".join(f"{i}. {c}" for i, c in enumerate(caps, 1)) + "\n"
        out.with_name(out.stem + " — опис.txt").write_text(desc, encoding="utf-8")
    except Exception as e:
        log(f"Не вдалось зберегти субтитри/опис: {e}")


def snap_to_voice(req):
    """Підганяє слова однієї фрази (або всіх) до звуку голосу, який програма почула при розпізнаванні."""
    p = PROJECTS[req["pid"]]
    env = p.get("env") or []
    if not env:
        raise ValueError("Для цього ролика немає даних про голос — створи його заново новою версією.")
    phrases = req["phrases"]
    idx = req.get("index")
    targets = range(len(phrases)) if idx is None else [int(idx)]
    out = [dict(x, words=[dict(w) for w in x["words"]]) for x in phrases]
    for i in targets:
        ph = out[i]
        ws = [w for w in ph["words"] if str(w.get("text", "")).strip()]
        if not ws:
            continue
        fixed = E.order_words(E.refine_timings([{"text": w["text"], "s": w["s"], "e": w["e"]} for w in ws], env))
        if len(fixed) != len(ws):
            continue
        for w, f in zip(ws, fixed):
            w["s"], w["e"] = f["s"], f["e"]
            w.pop("show", None)
            w.pop("hide", None)
        nxt = out[i + 1]["start"] if i + 1 < len(out) else p["song_duration"]
        ph["start"] = ws[0]["s"]
        ph["end"] = round(min(nxt, ws[-1]["e"] + 0.25), 3)
    return {"phrases": out}


def save_project(p):
    """Проєкт ліричного ролика зберігається поруч із відео — його можна редагувати і після перезапуску."""
    if p.get("kind") != "lyric" or not p.get("output"):
        return
    try:
        data = {k: v for k, v in p.items() if not k.startswith("_")}
        data["saved_version"] = APP_VERSION
        write_safely(project_file(p["output"]), json.dumps(data, ensure_ascii=False))
        if p.get("edited"):
            remember_edits(p)
    except Exception as e:
        log(f"Не вдалось зберегти проєкт: {e}")


def open_project(path):
    """Відкриває збережений проєкт за шляхом до відео. Повертає pid."""
    for pid, p in PROJECTS.items():
        if Path(p.get("output", "")) == Path(path):
            return pid
    pf = project_file(path)
    if not pf.exists():
        raise ValueError("NO_PROJECT: Файл проєкту цього ролика не знайдено. Можна відновити його з пісні («Відновити для редагування»).")
    try:
        p = json.loads(read_patiently(pf))
        p["phrases"], p["song_duration"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("NO_PROJECT: Файл проєкту цього ролика пошкоджений. Можна відновити його з пісні («Відновити для редагування»).")
    if not Path(p.get("song", "")).exists():
        raise ValueError("Пісню для цього ролика не знайдено (її перемістили чи видалили) — редагувати не вийде.")
    p["output"] = str(path)
    pid = p.get("pid") or uuid.uuid4().hex[:8]
    p["pid"] = pid
    PROJECTS[pid] = p
    return pid


def find_video_record(path):
    """Пісня і шматок, з яких зроблено ролик (зі списку роликів пісні)."""
    path = str(Path(path))
    if not LIB:
        scan_library()
    for sid in LIB:
        for v in song_data(sid).get("videos", []):
            if str(Path(v.get("path", ""))) == path:
                return sid, v
    return None, None


def run_rebuild(req):
    """Відновлення проєкту для ролика без файлу .avt.json: розпізнавання з кешу (швидко) + текст пісні."""
    try:
        path = req["path"]
        sid, v = find_video_record(path)
        if not sid:
            raise ValueError("Не знайшла, з якої пісні цей ролик — відновити не вийде.")
        s, d = LIB[sid], song_data(sid)
        a, b = [float(x) for x in (v.get("range") or d.get("range") or [0, v.get("duration", 30)])]
        p = E.new_project()
        cov = COVERS / f"{sid}.jpg"
        p.update(kind="lyric", song=s["path"], song_name=s["name"], song_start=a, song_duration=b - a, clips=[],
                 lyrics=d.get("lyrics", ""), format=lyric_look().get("format", "vertical"), language="", quality="fast",
                 cover=str(cov) if cov.exists() else "", lyric=lyric_look(), style=default_style(),
                 vq=E.vq_clean(load_settings().get("vq")))
        recognize_into(p)
        use_saved_edits(p)
        p["output"] = str(path)
        p["pid"] = uuid.uuid4().hex[:8]
        p["seg_id"] = uuid.uuid4().hex[:12]
        PROJECTS[p["pid"]] = p
        save_project(p)
        set_job(busy=False, stage="done", progress=1.0,
                result={"mode": "single", "items": [item_payload(p["pid"])], "folder": str(Path(path).parent), "song": sid,
                        "note": "Проєкт відновлено: оформлення — поточне з «Пісень». Натисни «Зберегти відео», щоб перемалювати."})
    except Cancelled:
        set_job(busy=False, stage="cancelled")
    except Exception as e:
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


def item_payload(pid):
    p = PROJECTS[pid]
    v = int(time.time())
    out = Path(p["output"])
    item = {"pid": pid, "title": Path(p.get("song_name") or p["song"]).stem, "path": str(out),
            "video": f"/media/{register_file(out, 'result')}?v={v}", "thumb": p.get("thumb", ""),
            "phrases": p["phrases"], "style": p["style"], "duration": p["song_duration"],
            "song_start": p["song_start"], "clips": len(p["clips"]), "folder": str(out.parent),
            "kind": p.get("kind", "montage"), "lyric": p.get("lyric"),
            "env": [int(round(v)) for v in (p.get("env") or [])][::2],
            "audio": {"volume": p.get("volume", 1.0), "eight_d": bool(p.get("eight_d")),
                      "eight_d_preset": p.get("eight_d_preset", "soft"), "mp3": bool(p.get("mp3")),
                      "speed_variants": p.get("speed_variants") or [], "minus": bool(p.get("minus")), "loop": bool(p.get("loop")),
                      "extra_formats": p.get("extra_formats") or []},
            "qc": p.get("qc"), "ver_n": p.get("ver_n") or 1, "ver_count": ver_count(p), "learn_bias": p.get("learn_bias", 0.0), "draft": bool(p.get("draft")), "vq": E.vq_of(p), "vq_label": E.vq_label(p), "vq_real": p.get("vq_real") or {}, "marks": p.get("marks") or [], "align_note": p.get("align_note") or "",
            "used_edits": bool(p.get("used_edits")), "has_prev": bool(p.get("prev")) and _prev_path(out).exists()}
    files = [("Відео", p.get("output")), ("Відео 8D", p.get("output8d")),
             ("Лише звук (MP3)", p.get("mp3_main")), ("Лише звук 8D (MP3)", p.get("mp3_8d")),
             ("Відео slowed + reverb", p.get("out_slowed")), ("Відео sped up", p.get("out_spedup")),
             ("Мінусовка (MP3)", p.get("out_minus")), ("Прозоре відео з текстом (MOV)", p.get("out_overlay")),
             ("Обкладинка (JPG)", p.get("out_cover")), ("Прев'ю GIF", p.get("out_gif")), ("У рамці телефона (16:9)", p.get("out_phone"))]
    files += [(f"Відео {LY.LYRIC_FORMATS[k[8:]][2]}", p.get(k)) for k in sorted(p) if k.startswith("out_fmt_") and k[8:] in LY.LYRIC_FORMATS]
    item["files"] = [{"label": l, "path": f, "name": Path(f).name} for l, f in files if f and Path(f).exists()]
    if p.get("output8d") and Path(p["output8d"]).exists():
        item["video8d"] = f"/media/{register_file(p['output8d'], 'result')}?v={v}"
        item["path8d"] = p["output8d"]
    return item


def run_make(req):
    try:
        p = build_project(req["videos"], req["song"], req.get("song_start", 0), req, req.get("lyrics", ""),
                          req.get("song_end"))
        set_job(batch_i=0, batch_n=1)
        pid = make_one(p, output_path(p))
        set_job(busy=False, stage="done", progress=1.0,
                result={"mode": "single", "items": [item_payload(pid)], "folder": str(OUT_DIR)})
    except Cancelled:
        set_job(busy=False, stage="cancelled")
    except Exception as e:
        if JOB.get("cancel"):
            set_job(busy=False, stage="cancelled")
            return
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


def run_batch(req):
    try:
        videos = [{"id": v, "duration": FILES[v]["duration"]} for v in req["videos"] if v in FILES]
        songs = [{"id": s["id"], "duration": FILES[s["id"]]["duration"], "path": FILES[s["id"]]["path"],
                  "lyrics": s.get("lyrics", ""), "range": s.get("range")} for s in req["songs"] if s["id"] in FILES]
        if not videos or not songs:
            raise ValueError("Потрібні відео і хоча б одна пісня")
        set_job(stage="prepare", message="Планую ролики…")
        plan = E.plan_batch(videos, songs, req.get("per_song", 1), req.get("start_mode", "start"))
        lyrics = {s["id"]: s["lyrics"] for s in songs}
        folder = OUT_DIR / f"Пачка {time.strftime('%Y-%m-%d %H-%M')}"
        items = []
        # Розпізнавання наступних роликів іде у фоні, поки монтується поточний — так швидше.
        projects, rec_err = [], [None] * len(plan)
        for it in plan:
            try:
                projects.append(build_project(it["videos"], it["song"], it["start"], req,
                                              lyrics.get(it["song"], ""), it.get("end")))
            except Exception as e:
                projects.append(e)
        done = [threading.Event() for _ in plan]
        waiting = [-1]                                   # який ролик зараз чекає на розпізнавання

        def rec_loop():
            for k, p in enumerate(projects):
                if JOB.get("cancel"):
                    break
                if not isinstance(p, Exception):
                    try:
                        recognize_into(p, visible=lambda k=k: waiting[0] == k)
                    except Exception as e:
                        rec_err[k] = e
                done[k].set()
            for d in done:
                d.set()
        threading.Thread(target=rec_loop, daemon=True).start()

        for k, it in enumerate(plan):
            if JOB.get("cancel"):
                break
            set_job(batch_i=k, batch_n=len(plan), batch_items=list(items))
            try:
                p = projects[k]
                if isinstance(p, Exception):
                    raise p
                if not done[k].is_set():
                    waiting[0] = k
                    set_job(stage="recognize", progress=0.0, message="Розпізнаю слова…")
                    done[k].wait()
                waiting[0] = -1
                if JOB.get("cancel"):
                    raise Cancelled()
                if rec_err[k]:
                    raise rec_err[k]
                pid = make_one(p, output_path(p, folder, f"{k + 1:02d} "), recognized=True)
                items.append(item_payload(pid))
            except Cancelled:
                break
            except Exception as e:
                if JOB.get("cancel"):
                    break
                log(traceback.format_exc())
                items.append({"error": friendly_error(e), "title": f"Ролик {k + 1}"})
        if JOB.get("cancel") and not items:
            set_job(busy=False, stage="cancelled")
            return
        set_job(busy=False, stage="done", progress=1.0,
                result={"mode": "batch", "items": items, "folder": str(folder),
                        "cancelled": bool(JOB.get("cancel"))})
    except Exception as e:
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


def apply_edits(phrases):
    out = []
    for ph in phrases:
        ph = dict(ph)
        motion = E.phrase_motion(ph)
        if motion:
            ph["motion"] = motion
        else:
            ph.pop("motion", None)
        if "text" in ph:
            if ph["text"].strip() != E.phrase_text(ph):
                E.set_phrase_text(ph, ph["text"].strip())
            ph.pop("text")
        if ph.get("words"):
            out.append(ph)
    return sorted(out, key=lambda x: float(x.get("start") or 0))


def make_frame(req):
    src = PROJECTS[req["pid"]]
    p = dict(src)
    p["phrases"] = apply_edits(req.get("phrases", p["phrases"]))
    p["phrases"] = resplit_if(p, p["phrases"], {**(p.get("lyric") or {}), **(req.get("lyric") or {})})
    p["style"] = {**p["style"], **(req.get("style") or {})}
    if req.get("lyric") is not None:
        p["lyric"] = {**(p.get("lyric") or {}), **req["lyric"]}
    wd = tempfile.mkdtemp(prefix="avt_frame_")
    out = Path(wd) / "frame.jpg"
    if p.get("kind") == "lyric":
        LY.render_lyric_frame(p, float(req.get("t", 0)), out, wd)
    else:
        E.render_frame(p, float(req.get("t", 0)), out, wd)
    return f"/media/{register_file(out, 'frame')}"


_LIVE_LOCK = threading.Lock()


def make_scene(req):
    """Живий перегляд: опис кадру для редактора з ще не збереженими змінами. Нічого не монтує."""
    p = dict(PROJECTS[req["pid"]])
    if p.get("kind") != "lyric":
        raise ValueError("Живий перегляд працює лише для відео з текстом")
    before = apply_edits(req.get("phrases", p["phrases"]))
    p["phrases"] = resplit_if(p, before, {**(p.get("lyric") or {}), **(req.get("lyric") or {})})
    p["style"] = {**p["style"], **(req.get("style") or {})}
    if req.get("lyric") is not None:
        p["lyric"] = {**(p.get("lyric") or {}), **req["lyric"]}
    with _LIVE_LOCK:
        return LY.scene(p, Path(tempfile.gettempdir()) / f"avt_live_{os.getpid()}", lambda f: f"/media/{register_file(f, 'live')}")


def resplit_if(p, phrases, lyric):
    """У редакторі змінили «Слів у фразі» — ділимо рядки заново (раніше ця зміна на готовий ролик не діяла)."""
    a, b = (p.get("lyric") or {}).get("max_words"), lyric.get("max_words")
    return E.resplit(phrases, int(b)) if p.get("kind") == "lyric" and a and b and int(a) != int(b) else phrases


def run_rerender(req):
    snap, replaced = None, False
    try:
        p = PROJECTS[req["pid"]]
        ver_ensure(p)
        snap = json.loads(json.dumps({k: p.get(k) for k in PREV_KEYS}))     # Н82: як було до оновлення
        new_ph = apply_edits(req.get("phrases", p["phrases"]))
        new_style = {**p["style"], **(req.get("style") or {})}
        new_lyric = {**(p.get("lyric") or {}), **(req.get("lyric") or {})}
        if "auto_shown" in p:
            try:
                learn_from_edits(p, new_ph)
            except Exception as e:
                log(f"Навчання на правках: {e}")
        new_ph = resplit_if(p, new_ph, new_lyric)
        visual = (json.dumps(new_ph, sort_keys=True) != json.dumps(p["phrases"], sort_keys=True)
                  or new_style != p["style"] or new_lyric != (p.get("lyric") or {}))
        if "draft" in req and bool(req["draft"]) != bool(p.get("draft")):   # чернетка ↔ повна якість
            p["draft"] = bool(req["draft"])
            visual = True
        if "vq" in req and E.vq_clean(req["vq"]) != E.vq_clean(p.get("vq")):   # інша якість відео — перемалювати
            p["vq"] = E.vq_clean(req["vq"])
            visual = True
        p["lyric"] = new_lyric
        a = req.get("audio") or {}
        vol = max(0.2, min(3.0, float(a.get("volume", p.get("volume", 1.0)) or 1.0)))
        vol_changed = abs(vol - p.get("volume", 1.0)) > 0.001
        if "loop" in a and bool(a["loop"]) != bool(p.get("loop")):     # зациклення — лише звук
            p["loop"] = bool(a["loop"])
            vol_changed = True
        old_audio = (p.get("eight_d"), p.get("eight_d_preset"), p.get("mp3"))
        if json.dumps(new_ph, sort_keys=True) != json.dumps(p["phrases"], sort_keys=True):
            p["edited"] = True
        p.update(phrases=new_ph, style=new_style, volume=vol,
                 eight_d=bool(a.get("eight_d", p.get("eight_d"))),
                 eight_d_preset=a.get("eight_d_preset", p.get("eight_d_preset", "soft")),
                 mp3=bool(a.get("mp3", p.get("mp3"))))
        out = Path(p["output"])
        tmp = out.with_name(out.stem + ".new.mp4")
        if visual or vol_changed:
            ver_archive(p, snap)
            keep_prev(p, snap)
        if visual:
            render(p, tmp)
            p["output"] = str(replace_file(tmp, out))
        elif vol_changed:                            # змінилась лише гучність — картинку не чіпаємо
            set_job(stage="render", progress=0.3, message="Міняю гучність…")
            run_ff(E.build_audio_remux_cmd(p, out, tmp), "змінити гучність")
            p["output"] = str(replace_file(tmp, out))
        if visual or vol_changed:
            replaced = True
            if Path(p["output"]) != out:
                mark_new_output(p["output"])
            ver_new(p, ver_diff(snap, p))
        audio_changed = vol_changed or old_audio != (p.get("eight_d"), p.get("eight_d_preset"), p.get("mp3"))
        old_var = p.get("speed_variants")
        if "speed_variants" in a:
            p["speed_variants"] = a.get("speed_variants") or []
        if visual or audio_changed or old_var != p.get("speed_variants"):
            make_variants(p)
        old_fmt = p.get("extra_formats") or []
        if "extra_formats" in a:
            p["extra_formats"] = [f for f in (a.get("extra_formats") or []) if f in LY.LYRIC_FORMATS]
        if visual or audio_changed or old_fmt != (p.get("extra_formats") or []):
            make_formats(p)
        if visual:
            make_cover(p)
        if "minus" in a and bool(a["minus"]) != bool(p.get("minus")) or (p.get("minus") and audio_changed):
            p["minus"] = bool(a.get("minus", p.get("minus")))
            make_minus(p)
        if audio_changed:
            make_8d(p)
        elif visual and p.get("eight_d") and p.get("output8d") and Path(p["output8d"]).exists():
            # звук той самий — 8D-версії просто підставляємо нову картинку, звук не перераховуємо
            set_job(stage="render", message="Оновлюю 8D-версію…")
            o8 = Path(p["output8d"])
            t8 = o8.with_name(o8.stem + ".new.mp4")
            run_ff([E.FFMPEG, "-y", "-v", "error", "-i", p["output"], "-i", str(o8), "-map", "0:v:0", "-map", "1:a:0",
                    "-c", "copy", "-movflags", "+faststart", str(t8)], "оновити 8D-версію")
            p["output8d"] = str(replace_file(t8, o8))
        if visual:
            make_thumb(p)
        if visual or audio_changed:
            p["qc"] = {"state": "run"}
        save_project(p)
        export_extras(p)
        if visual or audio_changed:
            qc_async(p)
        set_job(busy=False, stage="done", progress=1.0,
                result={"mode": "item", "items": [item_payload(p["pid"])]})
    except Exception as e:
        if snap is not None and not replaced:         # відео не оновилось — правки ще не застосовані, інакше
            for k in PREV_KEYS:                       # повторне «Зберегти відео» вирішило б, що міняти нічого
                if snap.get(k) is None:
                    p.pop(k, None)
                else:
                    p[k] = snap[k]
        if JOB.get("cancel"):
            set_job(busy=False, stage="cancelled")
            return
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


def bg_info(paths):
    """Назва, вид і мініатюра кожного фону (фото з телефона — одразу правильно повернуте)."""
    d = E.DATA_DIR / "previews"
    d.mkdir(parents=True, exist_ok=True)

    def one(x):
        p = Path(str(x))
        it = {"path": str(p), "name": p.name, "ok": p.is_file(), "video": p.suffix.lower() in LY.VIDEO_EXT, "thumb": ""}
        if it["ok"]:
            st = p.stat()
            th = d / f"bg_{hashlib.sha1(f'{p}|{st.st_mtime}|{st.st_size}'.encode()).hexdigest()[:12]}.jpg"
            try:
                if not th.exists():
                    seek = ["-ss", "0.5"] if it["video"] and E.media_duration(p) > 1.5 else []
                    E.run([E.FFMPEG, "-y", "-v", "error", *seek, "-i", str(p), "-frames:v", "1", "-vf", "scale=220:220:force_original_aspect_ratio=increase",
                           "-q:v", "4", str(th)])
                it["thumb"] = f"/media/{register_file(th, 'thumb')}"
                if it["video"]:
                    it["dur"] = round(E.media_duration(p), 1)
            except Exception:
                it["ok"] = False                          # файл не читається — видно одразу, а не під час монтажу
        return it
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(one, paths[:40]))


def handle_upload(kind, name, stream, length):
    SESSION.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.\- ]+", "_", name)[-80:] or "file"
    fid = uuid.uuid4().hex[:12]
    path = SESSION / f"{fid}_{safe}"
    if kind == "bgmedia":                              # фото чи відео перетягнули у вікно — це фон ролика
        ext = Path(safe).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"):
            stream.read(length)
            raise ValueError(f"«{name}» — не фото і не відео")
        BG_DIR.mkdir(parents=True, exist_ok=True)
        tmp, left = BG_DIR / f".{fid}.part", length
        with open(tmp, "wb") as f:
            while left > 0:
                chunk = stream.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        import filecmp
        path, n = BG_DIR / Path(name).name, 2
        while path.exists():
            if filecmp.cmp(tmp, path, shallow=False):     # той самий файл додали ще раз — копій не плодимо
                tmp.unlink()
                return {"ok": True, "path": str(path), "name": path.name}
            path = BG_DIR / f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
        safe_replace(tmp, path)
        return {"ok": True, "path": str(path), "name": path.name}
    if kind == "libsong":                              # пісню перетягнули у вікно — кладемо в папку пісень
        if Path(safe).suffix.lower() not in SONG_EXT:
            stream.read(length)
            raise ValueError(f"«{name}» — не аудіофайл ({', '.join(sorted(SONG_EXT))})")
        d = songs_dir() / "Перетягнуті"
        d.mkdir(parents=True, exist_ok=True)
        path = d / Path(name).name
        n = 2
        while path.exists():
            path = d / f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
    left = length
    with open(path, "wb") as f:
        while left > 0:
            chunk = stream.read(min(1 << 20, left))
            if not chunk:
                break
            f.write(chunk)
            left -= len(chunk)
    dur = E.media_duration(path)
    if kind == "libsong":
        if dur <= 0:
            path.unlink(missing_ok=True)
            raise ValueError(f"Не вдалось прочитати «{name}» — файл пошкоджений?")
        return {"ok": True, "id": song_id(path), "name": path.name}
    if dur <= 0:
        path.unlink(missing_ok=True)
        raise ValueError(f"Не вдалось прочитати файл «{name}». Це точно {'відео' if kind == 'video' else 'аудіо'}?")
    info = {"id": fid, "path": str(path), "kind": kind, "name": name, "duration": dur}
    if kind == "video":
        w, h = E.video_size(path)
        thumb = path.with_suffix(".jpg")
        E.thumbnail(path, thumb)
        info.update(width=w, height=h, thumb=f"/media/{register_file(thumb, 'thumb')}", src=f"/media/{fid}")
    else:
        peaks, _ = E.waveform_peaks(path, 600)
        info.update(peaks=[round(x, 3) for x in peaks], audio=f"/media/{fid}")
    FILES[fid] = info
    return {k: v for k, v in info.items() if k != "path"}


def cleanup_session():
    shutil.rmtree(SESSION, ignore_errors=True)


# ============================================================ v70: друга думка ==
def _recheck_phrase(p, ph, quality):
    """Розпізнає одну фразу ще раз (як run_line, але без власної «роботи») → (слова, початок, кінець)."""
    a, b = float(ph["start"]), float(ph["end"])
    st = max(0.0, a - 0.6)
    en = min(float(p["song_duration"]), b + 0.6)
    text = " ".join(str(w.get("text", "")).strip() for w in ph["words"] if str(w.get("text", "")).strip())
    res = WORKER.call({"cmd": "recognize", "song": p["song"], "start": float(p["song_start"]) + st, "duration": en - st,
                       "quality": quality, "language": p.get("language", ""), "lyrics": text}, lambda ev: None)
    rec = [{"text": w["text"], "s": float(w["s"]) + st, "e": float(w["e"]) + st, "p": w.get("p", 1.0)} for w in res["words"]]
    rec = [w for w in rec if w["e"] > a - 0.4 and w["s"] < b + 0.4]
    target = E.parse_lyrics(text)
    if not rec or not target:
        return None
    al = E.align_lyrics(E.clean_words(rec, 30.0), target, log=log)
    if len(al) != len(target):                     # спів і текст не збіглись — друга думка нічого не дає
        return None
    words = [{"text": t["text"], "s": round(w["s"], 3), "e": round(w["e"], 3), "p": round(float(w.get("p", 1.0)), 2)}
             for t, w in zip(target, al)]
    return words, round(words[0]["s"], 3), round(max(words[-1]["e"] + 0.25, b if b > words[-1]["e"] else 0), 3)


def run_recheck(req):
    """«Друга думка»: фрази із сумнівними словами розпізнаються ще раз точнішою моделлю.
    Нова версія фрази береться лише тоді, коли програма в ній упевненіша, ніж була."""
    try:
        p = PROJECTS[req["pid"]]
        items = req.get("phrases") or []
        quality = "accurate"
        ram = E.free_ram_gb()
        if ram is not None and ram < 3:
            quality = "balanced"
        set_job(stage="prepare", progress=0.0, message="Готую точнішу модель…")
        WORKER.prepare(quality)
        out = []
        for n, it in enumerate(items):
            if JOB.get("cancel"):
                raise Cancelled()
            set_job(stage="recognize", progress=n / max(1, len(items)),
                    message=f"Друга думка: фраза {n + 1} з {len(items)}")
            old = [float(w.get("p", 1.0)) for w in it["words"]]
            try:
                r = _recheck_phrase(p, it, quality)
            except Exception as e:
                log(f"Друга думка, фраза {it.get('i')}: {e}")
                r = None
            if not r:
                out.append({"i": it["i"], "better": False})
                continue
            words, s, e = r
            new = [w["p"] for w in words]
            doubt_old = sum(1 for x in old if x < 0.5)
            doubt_new = sum(1 for x in new if x < 0.5)
            better = doubt_new < doubt_old or (doubt_new == doubt_old and sum(new) / len(new) > sum(old) / max(1, len(old)) + 0.05)
            for w in words:                         # у редакторі сумнів показується лише там, де він є
                if w["p"] >= 0.5:
                    w.pop("p")
            out.append({"i": it["i"], "better": bool(better), "words": words, "start": s, "end": e,
                        "doubt_old": doubt_old, "doubt_new": doubt_new})
        set_job(busy=False, stage="done", progress=1.0, result={"mode": "recheck", "items": out, "quality": quality})
    except Cancelled:
        set_job(busy=False, stage="cancelled")
    except Exception as e:
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


# ============================================================ v70: навчання на правках ==
def _flat_words(phrases):
    # перше слово з'являється не раніше за свою фразу — тож зсув початку фрази теж рахується
    return [(E.norm(str(w.get("text", ""))), max(float(w.get("s", 0)), float(ph.get("start", 0))) if not i else float(w.get("s", 0)))
            for ph in phrases for i, w in enumerate(ph.get("words", []))
            if str(w.get("text", "")).strip()]


def learn_state():
    s = load_settings()
    return {"on": s.get("learn_on", True), "bias": float(s.get("learn_bias", 0.0) or 0.0),
            "samples": len(s.get("learn_recent") or []), "projects": int(s.get("learn_projects", 0) or 0),
            "lead": float(s.get("learn_lead", 0.0) or 0.0) if s.get("learn_on", True) else 0.0}


def learn_lines(p, auto, moves):
    """Початки рядків: наскільки раніше чи пізніше справжнього вступу голосу людина їх ставить. Рахуються лише рядки,
    які вона пересунула сама; після п'яти таких — програма ставить нові рядки так само."""
    import statistics
    env, fixed = p.get("env") or [], []
    segs = E.vocal_segments(env)[0] if env else []
    for k, new_t in moves:
        old = auto[k][1]
        near = [a for a, _ in segs if abs(a - new_t) <= 0.3]
        if 0.05 <= abs(new_t - old) <= 0.8 and near:
            fixed.append(round(new_t - min(near, key=lambda a: abs(a - new_t)), 3))
    if not fixed:
        return
    with SETTINGS_LOCK:
        s = load_settings()
        rec = ((s.get("learn_lines") or []) + fixed)[-20:]
        s["learn_lines"] = rec
        if len(rec) >= 5:
            s["learn_lead"] = round(max(-0.2, min(0.15, statistics.median(rec))), 3)
            log(f"Навчання на правках: початок рядка {s['learn_lead']:+.2f} с від вступу голосу.")
        _save_settings(s)


def apply_learn(p):
    """Зсунути слова на звичну поправку людини (наприклад, вона завжди ставить слова на 0,08 с пізніше)."""
    st = learn_state()
    b = st["bias"] if st["on"] else 0.0
    p["learn_bias"] = 0.0
    if abs(b) >= 0.02 and p.get("phrases"):
        D = float(p["song_duration"])
        for ph in p["phrases"]:
            for w in ph.get("words", []):
                w["s"] = round(min(D, max(0.0, float(w["s"]) + b)), 3)
                w["e"] = round(min(D, max(w["s"] + 0.05, float(w["e"]) + b)), 3)
            ph["start"] = round(min(D, max(0.0, float(ph["start"]) + b)), 3)
            ph["end"] = round(min(D, max(ph["start"] + 0.3, float(ph["end"]) + b)), 3)
        p["learn_bias"] = round(b, 3)
        log(f"Слова зсунуто на {b:+.2f} с — так ти зазвичай їх правиш.")
    p["auto_shown"] = _flat_words(p.get("phrases") or [])
    p["auto0"] = list(p["auto_shown"])


def learn_from_edits(p, new_ph):
    """Порівнює, куди людина пересунула слова, з тим, де їх поставила програма. Рахується медіана по всіх словах
    (і незрушених теж) — тож випадкове виправлення кількох слів поправку не змінює, а звичка зсувати все — змінює."""
    import difflib
    import statistics
    auto = p.get("auto_shown")
    if not auto:
        return
    new = _flat_words(new_ph)
    sm = difflib.SequenceMatcher(None, [x[0] for x in auto], [x[0] for x in new], autojunk=False)
    d, firsts, moves, n = [], set(), [], 0
    for ph in new_ph:
        k = sum(1 for w in ph.get("words", []) if str(w.get("text", "")).strip())
        if k:
            firsts.add(n)
        n += k
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            dd = new[blk.b + k][1] - auto[blk.a + k][1]
            if blk.b + k in firsts:
                moves.append((blk.a + k, new[blk.b + k][1]))
            if abs(dd) <= 0.8:                       # великі зсуви — це виправлення помилки, а не звичка
                d.append(dd)
    if new != auto:
        learn_lines(p, auto, moves)
    if len(d) < 6:
        return
    med = statistics.median(d)
    with SETTINGS_LOCK:
        s = load_settings()
        rec = (s.get("learn_recent") or []) + [round(med, 3)]
        s["learn_projects"] = int(s.get("learn_projects", 0) or 0) + 1
        if len(rec) >= 3:
            m = statistics.median(rec[-5:])
            if abs(m) >= 0.03:
                s["learn_bias"] = round(max(-0.5, min(0.5, float(s.get("learn_bias", 0.0) or 0.0) + m)), 3)
                log(f"Навчання на правках: поправка тепер {s['learn_bias']:+.2f} с")
                rec = []
        s["learn_recent"] = rec[-10:]
        _save_settings(s)
    p["auto_shown"] = new                            # наступні правки цього ж ролика — відносно нового стану


# ============================================================ v70: перевірка готового ролика ==
def quality_check(p):
    """Після рендеру: чорні кадри, тиша, гучність, розмір кадру і тривалість. Результат — у p["qc"]."""
    out = p.get("output")
    p["qc"] = {"state": "run"}
    try:
        if p.get("kind") == "lyric":
            W, H, _ = LY.LYRIC_FORMATS.get(p.get("format", "vertical"), LY.LYRIC_FORMATS["vertical"])
            W, H = E.vq_scale(p, W, H)
        else:
            W, H = E.frame_size(p)
    except Exception:
        W = H = 0
    issues, good = [], []
    try:
        dur = E.media_duration(out)
        exp = float(p.get("song_duration") or 0)
        if exp and abs(dur - exp) > 0.6 and not p.get("loop"):
            issues.append({"k": "dur", "t": f"Ролик триває {dur:.1f} с, а шматок пісні — {exp:.1f} с"})
        else:
            good.append(f"тривалість {dur:.1f} с")
        # у ліричному ролику темний кадр із дрібним текстом — задум шаблону: чорним вважаємо лише зовсім порожній кадр
        lyr = p.get("kind") == "lyric"
        said = [{"text": w["text"]} for ph in p.get("phrases") or [] for w in ph.get("words") or []]
        if lyr and E.heard_badly(said, p.get("env") or [], float(p.get("song_duration") or 0)):
            issues.append({"k": "nowords", "t": "Слів майже немає, хоча голос звучить — натисни «Розпізнати ще раз» або зроби ролик заново" if said
                           else "У ролику немає слів — зроби його ще раз"})
        bad = E.crammed(p.get("phrases") or []) if lyr else None
        if bad is not None:
            issues.append({"k": "timing", "t": f"Слова стоять не під спів біля {bad:.1f} с — перевір їх у редакторі", "at": round(bad, 2)})
        r = subprocess.run([E.FFMPEG, "-hide_banner", "-nostats", "-i", str(out),
                            "-vf", f"scale=720:-2,blackdetect=d=0.4:pic_th={'0.99995' if lyr else '0.97'}:pix_th=0.08",
                            "-af", "ebur128=peak=true,silencedetect=n=-45dB:d=1.5", "-f", "null", "-"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=600)
        log_ = r.stderr
        m = re.search(r"Stream #0:0.*?Video:.*?(\d{2,5})x(\d{2,5})", log_)
        if m:
            vw, vh = int(m.group(1)), int(m.group(2))
            good.append(f"кадр {vw}×{vh}")
            if W and H and (vw, vh) != (W, H) and not p.get("draft"):
                issues.append({"k": "size", "t": f"Кадр {vw}×{vh}, а мав бути {W}×{H}"})
        if "Audio:" not in log_:
            issues.append({"k": "noaudio", "t": "У ролику немає звуку"})
        for bs, be in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log_):
            bs, be = float(bs), float(be)
            if lyr and not any(min(be, x["end"]) - max(bs, x["start"]) > 0.35 for x in p.get("phrases") or []
                               if any(w.get("text", "").strip() for w in x["words"])):
                continue                             # пауза між фразами на темному фоні
            if bs > 0.4 and be < dur - 1.2:          # затемнення на початку і в кінці — нормально
                issues.append({"k": "black", "t": f"Чорний екран {bs:.1f}–{be:.1f} с", "at": round(bs, 2)})
        for ss, sd in re.findall(r"silence_start: ([\d.]+)[\s\S]*?silence_duration: ([\d.]+)", log_):
            ss, sd = float(ss), float(sd)
            if ss > 0.5 and ss + sd < dur - 1.5:
                issues.append({"k": "silence", "t": f"Тиша {ss:.1f}–{ss + sd:.1f} с", "at": round(ss, 2)})
        li = re.findall(r"I:\s+(-?[\d.]+) LUFS", log_)
        tp = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", log_)
        if li:
            lufs = float(li[-1])
            p["qc_lufs"] = lufs
            target = loud_target(p)
            if lufs < -20:
                issues.append({"k": "quiet", "t": f"Тихо: {lufs:.0f} LUFS (у соцмережах звучатиме тихіше за інші)"})
            elif lufs > -8:
                issues.append({"k": "loud", "t": f"Дуже гучно: {lufs:.0f} LUFS — платформа приглушить"})
            else:
                good.append(f"гучність {lufs:.0f} LUFS" + (f" (ціль {target:g})" if target else ""))
        if tp and float(tp[-1]) > -0.3:
            issues.append({"k": "clip", "t": f"Звук місцями «перевантажений» (пік {float(tp[-1]):.1f} dBFS)"})
        uk = lambda t: re.sub(r"(\d)\.(\d)", r"\1,\2", t)
        for it in issues:
            it["t"] = uk(it["t"])
        p["qc"] = {"state": "done", "issues": issues[:8], "good": [uk(g) for g in good], "t": time.time()}
    except Exception as e:
        log(f"Перевірка ролика: {e}")
        p["qc"] = {"state": "fail", "issues": [], "good": [], "error": str(e)[:200]}
    try:
        save_project(p)
    except Exception:
        pass


def qc_async(p):
    threading.Thread(target=quality_check, args=(p,), daemon=True).start()


def loud_target(p):
    v = p.get("loud_i", -14)
    return None if v in (None, "off") else float(v)


# ============================================================ v70: фон, перетягнутий у вікно ==
BG_DIR = E.DATA_DIR / "Фони"


# ============================================================ v70: підсумок року ==
def _pil_font(size, bold=True):
    from PIL import ImageFont
    names = ["AvtSwiss-Black.otf", "AvtRound-Bold.ttf"] if bold else ["AvtSwiss-Regular.otf", "AvtNarrow-Regular.ttf"]
    for n in names:
        f = E.FONTS_DIR / n
        if f.exists():
            return ImageFont.truetype(str(f), size)
    for f in ("C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def _year_slide(path, top, big, sub, colors, emoji=""):
    from PIL import Image, ImageDraw
    W, H = 1080, 1920
    img = Image.new("RGB", (W, H))
    c1, c2 = [tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in colors]
    import numpy as np
    yy = np.linspace(0, 1, H)[:, None, None]
    xx = np.linspace(0, 1, W)[None, :, None]
    t = np.clip(0.65 * yy + 0.35 * xx, 0, 1)
    arr = (np.array(c1)[None, None, :] * (1 - t) + np.array(c2)[None, None, :] * t).astype("uint8")
    img = Image.fromarray(arr)
    d = ImageDraw.Draw(img)
    for r, a in ((520, 28), (380, 22)):              # м'які кола для глибини
        ov = Image.new("L", (W, H), 0)
        ImageDraw.Draw(ov).ellipse((W - r - 80, 140, W + r - 80, 140 + 2 * r), fill=a)
        img.paste((255, 255, 255), (0, 0), ov)
    d = ImageDraw.Draw(img)

    def center(txt, y, font, fill=(255, 255, 255)):
        lines, cur = [], ""
        for w in txt.split():
            t2 = (cur + " " + w).strip()
            if d.textlength(t2, font=font) > W - 160 and cur:
                lines.append(cur)
                cur = w
            else:
                cur = t2
        if cur:
            lines.append(cur)
        for ln in lines:
            d.text(((W - d.textlength(ln, font=font)) / 2, y), ln, font=font, fill=fill)
            y += int(font.size * 1.15)
        return y
    y = 560
    y = center(top, y, _pil_font(58, False), (255, 255, 255))
    y = center(big, y + 40, _pil_font(190 if len(big) <= 6 else 120 if len(big) <= 14 else 90))
    center(sub, y + 50, _pil_font(54, False), (255, 255, 255))
    d.text((80, H - 160), "Автомонтаж", font=_pil_font(40, False), fill=(255, 255, 255))
    img.save(path, quality=92)


def run_year_video(req):
    """Ролик-підсумок року: 7 слайдів зі статистикою під приспів улюбленої пісні."""
    try:
        st = req.get("stats") or {}
        year = int(req.get("year") or time.localtime().tm_year)
        set_job(stage="render", progress=0.05, message="Малюю слайди підсумку…")
        wd = Path(tempfile.mkdtemp(prefix="avt_year_"))
        pal = [("#7c5cff", "#ff4d9d"), ("#ff8a3c", "#ff3c7d"), ("#1fb6ff", "#7c5cff"), ("#16c79a", "#1f6fff"),
               ("#ff4d9d", "#ffb84d"), ("#5a3cff", "#1fd1ff"), ("#ff3c7d", "#7c5cff")]
        slides = [(f"Мій {year}", "в Автомонтажі", "підсумок року")]
        slides += [tuple(x) for x in (st.get("slides") or [])][:6]
        files = []
        for i, (a, b, c) in enumerate(slides):
            f = wd / f"s{i}.jpg"
            _year_slide(f, a, b, c, pal[i % len(pal)])
            files.append(f)
            set_job(progress=0.05 + 0.35 * (i + 1) / len(slides))
        per, fade = 2.6, 0.5
        total = per * len(files) - fade * (len(files) - 1)
        cmd = [E.FFMPEG, "-y", "-v", "error"]
        for f in files:
            cmd += ["-loop", "1", "-t", f"{per:.2f}", "-i", str(f)]
        song = None
        sid = req.get("song")
        if sid and LIB.get(sid):
            song = LIB[sid]
        if song:
            a0 = float(req.get("song_start") or 0)
            cmd += ["-ss", f"{a0:.2f}", "-t", f"{total + 0.5:.2f}", "-i", song["path"]]
        fl = []
        for i in range(len(files)):                  # повільне наближення кожного слайда
            fl.append(f"[{i}:v]scale=1188:2112,zoompan=z='min(zoom+0.0009,1.06)':d={int(per * 30)}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30,setsar=1,format=yuv420p[v{i}]")
        last = "v0"
        for i in range(1, len(files)):
            off = per * i - fade * i
            fl.append(f"[{last}][v{i}]xfade=transition=fade:duration={fade}:offset={off:.2f}[x{i}]")
            last = f"x{i}"
        if song:
            fl.append(f"[{len(files)}:a]afade=t=in:d=0.6,afade=t=out:st={total - 1.2:.2f}:d=1.2,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
        out_dir = OUT_DIR / "Підсумки року"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"Мій {year} в Автомонтажі.mp4"
        cmd += ["-filter_complex", ";".join(fl), "-map", f"[{last}]"]
        if song:
            cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                "-t", f"{total:.2f}", str(out)]
        set_job(progress=0.45, message="Збираю ролик-підсумок…")
        run_ff(cmd, "зібрати підсумок року")
        th = out.with_suffix(".jpg")
        try:
            E.thumbnail(out, th, 300)
        except Exception:
            pass
        shutil.rmtree(wd, ignore_errors=True)
        set_job(busy=False, stage="done", progress=1.0,
                result={"mode": "year", "path": str(out), "url": f"/media/{register_file(out, 'video')}"})
    except Exception as e:
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


# ============================================================ v71: історія версій ролика ==
VER_DIR = E.DATA_DIR / "versions"
VER_MAX = 10                                         # скільки версій без зірочки тримати на один ролик
VER_TOTAL_GB = 6                                     # і скільки всього місця може зайняти історія
VER_LOCK = threading.RLock()


def _ver_index(pid):
    try:
        return json.loads((VER_DIR / pid / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": []}


def _ver_save(pid, ix):
    d = VER_DIR / pid
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "index.tmp"
    tmp.write_text(json.dumps(ix, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, d / "index.json")


def ver_ensure(p):
    """Поточний стан ролика теж версія — з номером. У роликів, зроблених до v71, його ще немає."""
    if not p.get("ver_id"):
        ver_new(p, "перша версія" if not p.get("ver_max") else "")
        try:
            p["ver_t"] = Path(p["output"]).stat().st_mtime
        except OSError:
            pass


def ver_new(p, note):
    p["ver_max"] = int(p.get("ver_max") or 0) + 1
    p.update(ver_id=uuid.uuid4().hex[:10], ver_n=p["ver_max"], ver_t=time.time(), ver_note=note)
    p.pop("ver_name", None)
    p.pop("ver_star", None)


def ver_count(p):
    items = _ver_index(p["pid"])["items"] if p.get("pid") else []
    return len({x["id"] for x in items} | {p.get("ver_id")})


def ver_diff(old, p):
    """Що змінилось у новій версії — коротко, словами."""
    def words(ph):
        return [w for x in ph or [] for w in x.get("words", []) if str(w.get("text", "")).strip()]
    a, b, out = words(old.get("phrases")), words(p.get("phrases")), []
    ta, tb = [w["text"] for w in a], [w["text"] for w in b]
    if ta != tb:
        out.append("текст")
    elif any(abs(float(x["s"]) - float(y["s"])) > 0.005 or abs(float(x["e"]) - float(y["e"])) > 0.005 for x, y in zip(a, b)):
        out.append("час слів")
    elif old.get("phrases") != p.get("phrases"):
        out.append("фрази")
    la, lb = old.get("lyric") or {}, p.get("lyric") or {}
    if la.get("template") != lb.get("template"):
        out.append("шаблон «" + LY.TEMPLATES.get(lb.get("template"), {}).get("name", "?") + "»")
    elif la != lb:
        out.append("оформлення")
    if (old.get("style") or {}) != (p.get("style") or {}):
        out.append("стиль тексту")
    if bool(old.get("draft")) != bool(p.get("draft")):
        out.append("чернетка" if p.get("draft") else "повна якість")
    elif E.vq_clean(old.get("vq")) != E.vq_clean(p.get("vq")):
        out.append("якість відео")
    if abs(float(old.get("volume") or 1) - float(p.get("volume") or 1)) > 0.001:
        out.append("гучність")
    return ", ".join(out)


def ver_archive(p, snap):
    """Відкладає поточне відео разом із правками в історію. Помилка тут не повинна зірвати оновлення ролика."""
    if p.get("kind") != "lyric" or not p.get("pid") or not snap.get("ver_id"):
        return False
    try:
        with VER_LOCK:
            pid, vid, src = p["pid"], snap["ver_id"], Path(p["output"])
            ix = _ver_index(pid)
            ix["output"] = str(src)
            d = VER_DIR / pid
            f = d / f"{vid}.mp4"
            it = next((x for x in ix["items"] if x["id"] == vid), None)
            if not it or not f.exists():
                size = src.stat().st_size
                d.mkdir(parents=True, exist_ok=True)
                if shutil.disk_usage(str(d)).free < size + 2 * 2 ** 30:
                    log("Мало місця на диску — ця версія ролика в історію не потрапила.")
                    return False
                _keep_copy(src, f)
                try:
                    E.thumbnail(f, d / f"{vid}.jpg", 200)
                except Exception:
                    pass
                it = {"id": vid, "size": size}
                ix["items"] = [x for x in ix["items"] if x["id"] != vid] + [it]
            it.update(n=snap.get("ver_n"), t=snap.get("ver_t"), note=snap.get("ver_note") or "",
                      name=snap.get("ver_name") or "", star=bool(snap.get("ver_star")), snap=snap)
            _ver_save(pid, ix)
            ver_prune(pid)
        return True
    except Exception as e:
        log(f"Версію не збережено в історію: {e}")
        return False


def _ver_drop(pid, ix, ids):
    for vid in ids:
        for ext in (".mp4", ".jpg"):
            try:
                (VER_DIR / pid / (vid + ext)).unlink(missing_ok=True)
            except OSError:                          # файл ще відкритий у плеєрі — приберемо наступного разу
                pass
    ix["items"] = [x for x in ix["items"] if x["id"] not in ids]
    _ver_save(pid, ix)


def ver_prune(pid):
    ix = _ver_index(pid)
    plain = sorted((x for x in ix["items"] if not x.get("star")), key=lambda x: x.get("n") or 0)
    if len(plain) > VER_MAX:
        _ver_drop(pid, ix, {x["id"] for x in plain[:-VER_MAX]})
    total, old = 0, []
    for d in VER_DIR.iterdir():
        for x in _ver_index(d.name)["items"] if d.is_dir() else []:
            total += x.get("size") or 0
            if not x.get("star"):
                old.append((x.get("t") or 0, d.name, x["id"], x.get("size") or 0))
    last = max((x.get("t") or 0, x["id"]) for x in _ver_index(pid)["items"])[1] if _ver_index(pid)["items"] else ""
    for t, q, vid, size in sorted(old):
        if total <= VER_TOTAL_GB * 2 ** 30:
            break
        if vid != last:
            _ver_drop(q, _ver_index(q), {vid})
            total -= size


def ver_cleanup():
    """Історія роликів, яких давно немає (30 днів), не займає місця."""
    try:
        for d in VER_DIR.iterdir() if VER_DIR.is_dir() else []:
            f = d / "index.json"
            if d.is_dir() and (not f.exists() or (time.time() - f.stat().st_mtime > 30 * 86400
                                                  and not Path(_ver_index(d.name).get("output") or "-").exists())):
                shutil.rmtree(d, ignore_errors=True)
    except OSError as e:
        log(f"Історія версій: {e}")


def _ver_project(pid):
    p = PROJECTS.get(pid)
    if not p:
        raise ValueError("Цей ролик уже недоступний для редагування")
    return p


def ver_list(pid):
    p = _ver_project(pid)
    ver_ensure(p)
    out = [{"id": p["ver_id"], "n": p["ver_n"], "t": p.get("ver_t"), "note": p.get("ver_note") or "", "name": p.get("ver_name") or "",
            "star": bool(p.get("ver_star")), "cur": True, "size": Path(p["output"]).stat().st_size, "thumb": p.get("thumb", ""),
            "video": f"/media/{register_file(p['output'], 'result')}?v={int(time.time())}"}]
    for x in _ver_index(pid)["items"]:
        f = VER_DIR / pid / f"{x['id']}.mp4"
        if x["id"] == p["ver_id"] or not f.exists():
            continue
        th = f.with_suffix(".jpg")
        out.append({**{k: x.get(k) for k in ("id", "n", "t", "note", "name", "star", "size")}, "cur": False,
                    "thumb": f"/media/{register_file(th, 'thumb')}" if th.exists() else "",
                    "video": f"/media/{register_file(f, 'result')}"})
    out.sort(key=lambda x: -(x.get("n") or 0))
    return {"items": out, "max": VER_MAX}


def ver_edit(req):
    """Назва, зірочка або видалення однієї версії."""
    pid, vid = req.get("pid"), req.get("id")
    p = _ver_project(pid)
    with VER_LOCK:
        ix = _ver_index(pid)
        it = next((x for x in ix["items"] if x["id"] == vid), None)
        if req.get("delete"):
            if vid == p.get("ver_id"):
                raise ValueError("Це поточна версія — її не можна видалити з історії")
            if it:
                _ver_drop(pid, ix, {vid})
            return ver_list(pid)
        ch = {}
        if "name" in req:
            ch["name"] = str(req["name"] or "").strip()[:60]
        if "star" in req:
            ch["star"] = bool(req["star"])
        if vid == p.get("ver_id"):
            p.update({"ver_" + k: v for k, v in ch.items()})
            save_project(p)
        if it:
            it.update(ch)
            it["snap"].update({"ver_" + k: v for k, v in ch.items()})
            _ver_save(pid, ix)
    return ver_list(pid)


def run_ver_restore(req):
    """Повертає вибрану версію: відео — миттєво з історії, додаткові файли (8D, формати…) робляться під неї заново."""
    try:
        p = _ver_project(req.get("pid"))
        pid = p["pid"]
        it = next((x for x in _ver_index(pid)["items"] if x["id"] == req.get("id")), None)
        f = VER_DIR / pid / f"{req.get('id')}.mp4"
        if not it or not f.exists():
            raise ValueError("Цієї версії вже немає в історії")
        set_job(stage="render", progress=0.2, message=f"Повертаю версію {it.get('n')}…")
        ver_ensure(p)
        cur = json.loads(json.dumps({k: p.get(k) for k in PREV_KEYS}))
        out = Path(p["output"])
        tmp = out.with_name(out.stem + ".new.mp4")
        shutil.copy2(f, tmp)                         # спершу копія: історія могла б скоротитись, коли додамо поточну
        os.utime(tmp)
        if not ver_archive(p, cur):
            tmp.unlink(missing_ok=True)
            raise ValueError("Не вдалось зберегти поточну версію в історію (мало місця на диску?), тому нічого не змінено")
        keep_prev(p, cur)
        p["output"] = str(replace_file(tmp, out))
        for k in PREV_KEYS:
            if it["snap"].get(k) is None:
                p.pop(k, None)
            else:
                p[k] = it["snap"][k]
        if p.get("seg_id"):
            p["seg_id"] = uuid.uuid4().hex[:12]      # кеш сегментів — від іншої версії
        make_thumb(p)
        save_project(p)
        make_8d(p)
        make_variants(p)
        make_formats(p)
        make_cover(p)
        p["qc"] = {"state": "run"}
        save_project(p)
        export_extras(p)
        qc_async(p)
        set_job(busy=False, stage="done", progress=1.0, result={"mode": "item", "items": [item_payload(pid)]})
    except Exception as e:
        if JOB.get("cancel"):
            set_job(busy=False, stage="cancelled")
            return
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


def ver_space(clear=False):
    n = size = 0
    with VER_LOCK:
        for d in VER_DIR.iterdir() if VER_DIR.is_dir() else []:
            ix = _ver_index(d.name)
            if clear:
                _ver_drop(d.name, ix, {x["id"] for x in ix["items"] if not x.get("star")})
            for x in ix["items"]:
                n += 1
                size += x.get("size") or 0
    return {"n": n, "bytes": size}
