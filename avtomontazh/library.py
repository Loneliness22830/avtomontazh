# -*- coding: utf-8 -*-
"""Автомонтаж — Бібліотека пісень: папки, обкладинки, тексти, шаблони-приклади."""
from core import *

MODULE_VERSION = "123"


# ============================================================ бібліотека пісень з папки
LIB_CACHE = E.DATA_DIR / "library.json"
SONG_DATA = E.DATA_DIR / "songs"
COVERS = E.DATA_DIR / "covers"
LIB = {}            # id -> інформація про пісню з папки


def songs_dir():
    d = load_settings().get("songs_dir")
    if d and Path(d).is_dir():
        return Path(d)
    for cand in (Path.home() / "Music", Path.home() / "Музика"):
        if cand.is_dir():
            return cand
    return Path.home()


def song_id(path):
    import hashlib
    return hashlib.md5(str(path).lower().encode("utf-8")).hexdigest()[:12]


SONG_LOCK = threading.RLock()


def _read_song(sid):
    """Дані пісні з диска. Файл зайнятий — чекаємо; пошкоджений — беремо з резервної копії, а сам файл відкладаємо, не затираючи."""
    f = SONG_DATA / f"{sid}.json"
    try:
        d = json.loads(read_patiently(f))
        if isinstance(d, dict):
            return d
    except FileNotFoundError:
        return {}
    except ValueError:
        pass
    d = {}
    import zipfile
    for b in sorted((E.DATA_DIR / "backups").glob("*.zip"), reverse=True):
        try:
            with zipfile.ZipFile(b) as z:
                d = json.loads(z.read(f"songs/{sid}.json").decode("utf-8"))
            break
        except (KeyError, ValueError, OSError, zipfile.BadZipFile):
            d = {}
    safe_replace(f, f.with_suffix(".broken"))
    if d:
        write_safely(f, json.dumps(d, ensure_ascii=False, indent=1))
    log(f"Файл з текстом пісні {sid} пошкоджений — " + ("взято з резервної копії." if d else "резервної копії немає, його відкладено поруч (.broken)."))
    return d


def song_data(sid):
    with SONG_LOCK:
        try:
            return _read_song(sid)
        except Exception:
            return {}


def save_song_data(sid, **kw):
    """Під замком і атомарно: черга й вікно можуть зберігати дані однієї пісні одночасно (текст не загубиться)."""
    with SONG_LOCK:
        d = _read_song(sid)                             # не прочиталось — краще помилка, ніж порожній запис поверх тексту
        d.update(kw)
        SONG_DATA.mkdir(parents=True, exist_ok=True)
        f = SONG_DATA / f"{sid}.json"
        tmp = f.with_name(f"{sid}.tmp.json")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        safe_replace(tmp, f)
        return d


def extract_cover(path, sid):
    """Обкладинка з файлу пісні (якщо вбудована). Повертає шлях або None."""
    COVERS.mkdir(parents=True, exist_ok=True)
    out = COVERS / f"{sid}.jpg"
    if out.exists():
        return out
    r = subprocess.run([E.FFPROBE, "-v", "error", "-select_streams", "v", "-show_entries", "stream=index",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, creationflags=E.NO_WINDOW)
    if not r.stdout.strip():
        return None
    subprocess.run([E.FFMPEG, "-y", "-v", "error", "-i", str(path), "-an", "-frames:v", "1",
                    "-vf", "scale=96:96:force_original_aspect_ratio=increase,crop=96:96", str(out)],
                   capture_output=True, creationflags=E.NO_WINDOW)
    return out if out.exists() else None


def project_file(out):
    """Файл проєкту ролика (поруч із відео) — щоб редагувати його і після перезапуску."""
    out = Path(out)
    return out.with_name(out.stem + ".avt.json")


def made_videos(sid):
    return [{**v, "editable": project_file(v["path"]).exists()}
            for v in song_data(sid).get("videos", []) if Path(v.get("path", "")).exists()]


SCAN = {"busy": False, "pending": 0, "done": 0, "lock": threading.Lock(), "cache": None, "queue": []}
SONG_EXT = set(E.AUDIO_EXT) | {".wma", ".aif", ".aiff", ".m4b", ".mp2", ".mka", ".webm"}


def _lib_cache():
    if SCAN["cache"] is None:
        try:
            SCAN["cache"] = json.loads(LIB_CACHE.read_text(encoding="utf-8"))
        except Exception:
            SCAN["cache"] = {}
    return SCAN["cache"]


def probe_song(f, sid):
    """Один ffprobe замість двох: тривалість і чи є вбудована обкладинка; ffmpeg — лише коли обкладинка є."""
    r = subprocess.run([E.FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                        "-of", "json", str(f)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=E.NO_WINDOW, timeout=20)
    try:
        j = json.loads(r.stdout or "{}")
    except ValueError:
        j = {}
    try:
        dur = round(float((j.get("format") or {}).get("duration") or 0), 2)
    except ValueError:
        dur = 0.0
    has_pic = any(st.get("codec_type") == "video" for st in j.get("streams") or [])
    cover = False
    if has_pic:
        COVERS.mkdir(parents=True, exist_ok=True)
        out = COVERS / f"{sid}.jpg"
        if not out.exists():
            subprocess.run([E.FFMPEG, "-y", "-v", "error", "-i", str(f), "-an", "-frames:v", "1",
                            "-vf", "scale=96:96:force_original_aspect_ratio=increase,crop=96:96", str(out)],
                           capture_output=True, creationflags=E.NO_WINDOW, timeout=30)
        cover = out.exists()
    return dur, cover


def _probe_worker():
    """У фоні: тривалість і обкладинка для нових пісень (щоб список з'являвся одразу).
    Кілька пісень читаються одночасно (на 200 пісень — у кілька разів швидше, ніж по одній)."""
    from concurrent.futures import ThreadPoolExecutor
    workers = max(2, min(4, (os.cpu_count() or 2)))
    with ThreadPoolExecutor(workers) as ex:
        while True:
            with SCAN["lock"]:
                batch = SCAN["queue"][:workers * 2]
                del SCAN["queue"][:workers * 2]
                if not batch:                    # під тим самим замком — нова пісня не загубиться
                    SCAN["busy"] = False
                    try:
                        LIB_CACHE.write_text(json.dumps(SCAN["cache"] or {}, ensure_ascii=False), encoding="utf-8")
                    except OSError:
                        pass
                    return
            list(ex.map(_probe_one, batch))


_RETRY = {}


def _probe_one(item):
    key, f = item
    if True:                                     # (відступ збережено з попередньої версії)
        info = {"id": song_id(f), "duration": 0.0, "cover": False, "probed": True}
        try:
            info["duration"], info["cover"] = probe_song(f, info["id"])
        except Exception as e:                       # диск спав чи файл ще копіювався: не запам'ятовуємо назавжди, спробуємо при наступному огляді
            log(f"Не вдалось прочитати {f.name}: {e}")
            _RETRY[key] = _RETRY.get(key, 0) + 1
            if _RETRY[key] < 3:
                return
        with SCAN["lock"]:
            _lib_cache()[key] = info
            SCAN["done"] += 1
            if SCAN["done"] % 20 == 0:
                try:
                    LIB_CACHE.write_text(json.dumps(SCAN["cache"], ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass


def probe_duration(f):
    """Швидко: лише ffprobe (без повного читання файлу), з обмеженням часу."""
    r = subprocess.run([E.FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=E.NO_WINDOW, timeout=20)
    try:
        return round(float(r.stdout.strip().splitlines()[0]), 2)
    except (ValueError, IndexError):
        return 0.0


def list_song_files(root):
    """Усі аудіофайли в папці та підпапках. Недоступні підпапки просто пропускаються."""
    files = []
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if os.path.splitext(name)[1].lower() in SONG_EXT:
                files.append(Path(dirpath) / name)
                if len(files) >= 5000:
                    return files
    return files


def extra_dirs():
    return [d for d in (load_settings().get("songs_dirs_extra") or []) if Path(d).is_dir()]


SHORT_S = 10.0
DONE_DAYS = 7                                              # скільки днів пісня лежить у «Готовому», перш ніж зникнути зі списку


def done_days():
    try:
        return max(0, min(365, int(load_settings().get("done_days", DONE_DAYS))))
    except (TypeError, ValueError):
        return DONE_DAYS


def songs_done(ids, on):
    """Пісні, які для роликів більше не потрібні, — у «Готове» (або назад). Самі файли, тексти й ролики не чіпаються."""
    n = 0
    for sid in ids:
        if sid in LIB:
            save_song_data(sid, done=time.time() if on else 0)
            n += 1
    return n


def scan_library():
    root = songs_dir()
    roots = [root] + [Path(d) for d in extra_dirs() if Path(d) != root]
    files, owner = [], {}
    for r in roots:
        for f in list_song_files(r):
            if f not in owner:
                files.append(f)
                owner[f] = r
    cache = _lib_cache()
    found, todo, short, live = [], [], 0, set()
    done, gone, keep_days = [], [], done_days()
    all_ = bool(load_settings().get("show_short"))
    for f in files:
        try:
            st = f.stat()
        except OSError:
            continue
        key = f"{f}|{st.st_size}|{int(st.st_mtime)}"
        info = cache.get(key)
        if not info:
            todo.append((key, f))
            info = {"id": song_id(f), "duration": 0.0, "cover": False}
        sid = info["id"]
        r0 = owner.get(f, root)
        try:
            rel = f.parent.relative_to(r0) if f.parent != r0 else Path("")
        except ValueError:
            rel = Path("")
        if r0 != root:                                  # пісні з додаткових папок — під назвою папки
            rel = Path(r0.name) / rel
        name = f.stem
        artist, title = "", name
        if " - " in name:
            artist, title = [x.strip() for x in name.split(" - ", 1)]
        data = song_data(sid)
        if data.get("swap") and f"{artist} - {title}".lower() == str(data["swap"]).lower():
            artist, title = title, artist                 # файл названо «Пісня - Виконавець»: це з'ясувалось, коли знайшовся текст
        LIB[sid] = {"id": sid, "path": str(f), "name": f.name, "duration": info["duration"], "title": title, "artist": artist}
        FILES[sid] = {"id": sid, "path": str(f), "kind": "song", "name": f.name, "duration": info["duration"]}
        # звуки з ігор, сповіщення, семпли — це не пісні: ховаємо все, що коротше 10 с (якщо з ним ще нічого не робили)
        if info.get("probed") and 0 < info["duration"] < SHORT_S and not (data.get("lyrics") or "").strip() and not data.get("fav") \
                and not data.get("videos"):
            short += 1
            if not all_:
                continue
        item = {"id": sid, "title": title, "artist": artist, "file": f.name, "folder": str(rel) if str(rel) != "." else "",
                      "duration": info["duration"], "added": st.st_mtime,
                      "cover": f"/media/{register_cover(sid)}" if info.get("cover") and (COVERS / f"{sid}.jpg").exists() else "",
                      "has_lyrics": bool((data.get("lyrics") or "").strip()),
                      "range": data.get("range"), "videos": len(made_videos(sid)),
                      "bad": bool(info.get("probed") and not info["duration"]),
                      "fav": bool(data.get("fav")), "opened": data.get("opened", 0),
                      "tags": data.get("tags") or [],
                      "lyr": E.clean_lyrics_text(data.get("lyrics") or "")[:600].lower()}     # пошук пісні за рядком
        try:
            t_done = float(data.get("done") or 0)
        except (TypeError, ValueError):
            t_done = 0
        if not t_done:
            live.add(sid)
            found.append(item)
            continue
        left = keep_days - (time.time() - t_done) / 86400 if keep_days else None
        item.update(done=t_done, left=None if left is None else max(0, round(left, 2)))
        (done if left is None or left > 0 else gone).append(item)
    SCAN["live"] = live
    with SCAN["lock"]:
        known = {k for k, _ in SCAN["queue"]}
        new = [(k, f) for k, f in todo if k not in known]
        if new:
            SCAN["queue"].extend(new)
            if not SCAN["busy"]:
                SCAN["busy"], SCAN["done"] = True, 0
                threading.Thread(target=_probe_worker, daemon=True).start()
        pending = len(SCAN["queue"]) + (1 if SCAN["busy"] and todo else 0)
    found.sort(key=lambda s: (s["folder"].lower(), s["title"].lower()))
    if not files:
        log(f"У папці {root} не знайдено аудіофайлів ({', '.join(sorted(SONG_EXT))}).")
    return {"dir": str(root), "songs": found, "scanning": bool(todo), "pending": len(todo),
            "short": short, "show_short": all_, "done": sorted(done, key=lambda s: -s["done"]), "gone": sorted(gone, key=lambda s: -s["done"]), "done_days": keep_days, "exts": sorted(SONG_EXT)}


def live_songs():
    """Пісні, які зараз справді є в папках (LIB пам'ятає і ті, що були там раніше, — для вже зроблених роликів)."""
    live = SCAN.get("live")
    return {k: v for k, v in list(LIB.items()) if live is None or k in live}


def register_cover(sid):
    cid = "cv" + sid
    FILES[cid] = {"id": cid, "path": str(COVERS / f"{sid}.jpg"), "kind": "cover"}
    return cid


def lyrics_wanted(d):
    """Чи шукати текст самому: тексту немає, людина його не прибирала, і нещодавній пошук не був марним."""
    return bool(load_settings().get("lyrics_auto", True)) and not (d.get("lyrics") or "").strip() and not d.get("lyrics_off") \
        and time.time() - float(d.get("lyrics_none") or 0) > 5 * 86400


def song_details(sid):
    s = LIB.get(sid)
    if not s:
        raise ValueError("Пісню не знайдено — онови список")
    try:
        d = save_song_data(sid, opened=time.time())      # «Недавні» — нагорі списку
    except OSError as e:
        log(f"Дані пісні зайняті іншою програмою: {e}")
        d = song_data(sid)
    try:
        if not s.get("duration"):                   # ще не дочитана у фоні — дізнаємось зараз
            s["duration"] = E.media_duration(s["path"])
        if not s["duration"]:
            raise ValueError
        peaks, _ = E.waveform_peaks(s["path"], 600)
    except Exception:
        raise ValueError(f"Не вдалось прочитати «{s['name']}» — файл пошкоджений або це не пісня. Спробуй інший файл.")
    FILES[sid] = {"id": sid, "path": s["path"], "kind": "song", "name": s["name"], "duration": s["duration"]}
    vids = []
    for v in made_videos(sid):
        vids.append({**v, "video": f"/media/{register_file(v['path'], 'result')}",
                     "thumb": f"/media/{register_file(v['thumb'], 'thumb')}" if v.get("thumb") and Path(v["thumb"]).exists() else ""})
    return {"id": sid, "lyrics_full": d.get("lyrics_full", ""), "lyrics": d.get("lyrics", ""), "lyrics_src": d.get("lyrics_src") or None,
            "lyrics_want": lyrics_wanted(d), "range": d.get("range"), "peaks": [round(x, 3) for x in peaks],
            "duration": s["duration"], "audio": f"/media/{sid}", "videos": vids}


def pick_folder():
    """Вікно Windows «Вибрати папку». Повертає шлях або None (скасовано)."""
    if HOST["on"]:
        path = host_ask("folder", title="Папка з піснями", start=str(songs_dir()))
        if path:
            log(f"Вибрано папку з піснями: {path}")
        return path if path and Path(path).is_dir() else None
    if os.name != "nt":
        return None
    out = Path(tempfile.gettempdir()) / f"avt_pick_{os.getpid()}.txt"
    try:
        out.unlink()
    except OSError:
        pass
    start = str(songs_dir()).replace("'", "''")
    dst = str(out).replace("'", "''")
    # шлях записується у файл UTF-8 — так кирилиця в назві папки не псується
    ps = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.FolderBrowserDialog; "
          "$d.Description = 'Папка з піснями'; $d.ShowNewFolderButton = $false; "
          f"$d.SelectedPath = '{start}'; "
          f"if ($d.ShowDialog() -eq 'OK') {{ [IO.File]::WriteAllText('{dst}', $d.SelectedPath, (New-Object Text.UTF8Encoding $false)) }}")
    ps1 = Path(tempfile.gettempdir()) / f"avt_pick_{os.getpid()}.ps1"
    ps1.write_text(ps, encoding="utf-8-sig")
    subprocess.run(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
                   capture_output=True, creationflags=E.NO_WINDOW, timeout=900)
    try:
        path = out.read_text(encoding="utf-8").strip()
        out.unlink()
    except OSError:
        return None
    log(f"Вибрано папку з піснями: {path}")
    return path if path and Path(path).is_dir() else None


def lyric_look():
    return {**LY.LYRIC_DEFAULTS, **(load_settings().get("lyric") or {})}



def _look_fields(raw):
    if not isinstance(raw,dict):
        raise ValueError("Некоректне оформлення")
    return {k:v for k,v in raw.items() if k in LY.LYRIC_DEFAULTS or k=="format"}


def edit_lyric_look(req):
    """Save global defaults and, only in explicit template editing mode,
    the named personal template in the same atomic settings transaction."""
    from core import _save_settings
    with SETTINGS_LOCK:
        st=load_settings()
        old=st.get("lyric") or {}
        look={} if req.get("reset") else _look_fields(req.get("look") or {})
        if not req.get("reset"):
            t=look.get("template")
            if t and t in LY.TEMPLATES and t!=old.get("template","star"):
                look={**LY.TEMPLATES[t]["look"],**{k:v for k,v in look.items() if k!="theme"}}
                keep=("logo_text","logo_speed","format","size","logo_img","logo_pos","logo_op","logo_size","grade","bg_media","bg_dim","bg_list","bg_every","bg_trans","particles","text_auto")
                look={**{k:v for k,v in old.items() if k in keep},**look,"template":t}
            else:look={**old,**look}
        st["lyric"]=look
        result={**LY.LYRIC_DEFAULTS,**look}
        name=req.get("preset_edit")
        if name:
            pres=dict(st.get("presets") or {})
            if name not in pres:raise ValueError("Цей шаблон вже видалено")
            pres[name]=_look_fields(result)
            st["presets"]=pres
        _save_settings(st)
        return {"ok":True,"look":result,"edited":name or ""}


def manage_presets(req):
    """Personal templates only; the factory catalogue remains usable by
    old projects. Listing is read-only; changes are serialized with defaults."""
    from core import _save_settings
    with SETTINGS_LOCK:
        st=load_settings();pres=dict(st.get("presets") or {})
        dirty=False;created=""
        if req.get("save"):
            name=str(req["save"]).strip()[:40]
            if not name:raise ValueError("Вкажи назву шаблону")
            if req.get("create") and name in pres:raise ValueError("Шаблон з такою назвою вже існує")
            look=_look_fields(req["look"]) if "look" in req else {**LY.LYRIC_DEFAULTS,**(st.get("lyric") or {})}
            if look.get("template") and look["template"] not in LY.TEMPLATES:raise ValueError("Невідомий базовий шаблон")
            pres[name]=_look_fields(look);dirty=True;created=name
        elif req.get("delete"):
            if req["delete"] in pres:pres.pop(req["delete"]);dirty=True
        elif req.get("rename"):
            old=req["rename"];new=str(req.get("to") or "").strip()[:40]
            if not new or old not in pres:raise ValueError("Вкажи нову назву")
            if new in pres and new!=old:raise ValueError(f"Набір «{new}» уже є")
            pres={(new if k==old else k):v for k,v in pres.items()};dirty=True;created=new
        elif req.get("duplicate"):
            old=req["duplicate"]
            if old not in pres:raise ValueError("Такого шаблону немає")
            base=old[:29]+" (копія)";new=base;n=2
            while new in pres:new=f"{base} {n}";n+=1
            pres[new]=json.loads(json.dumps(pres[old]));dirty=True;created=new
        elif req.get("apply"):
            name=req["apply"]
            if name not in pres:raise ValueError("Такого шаблону немає")
            st["lyric"]=dict(pres[name]);dirty=True
        if dirty:
            st["presets"]=pres;_save_settings(st)
        return {"ok":True,"presets":sorted(pres),"look":{**LY.LYRIC_DEFAULTS,**(st.get("lyric") or {})},"looks":pres,"name":created}


PREVIEW_LOCK = threading.Lock()
_DRAW_SHA = None


def _draw_sha():
    """Відбиток коду малювання (без номера версії): приклади шаблонів переробляються, лише коли змінилось саме малювання."""
    global _DRAW_SHA
    if not _DRAW_SHA:
        h = hashlib.sha1()
        for n in ("lyric.py", "styles.py", "laptop.py"):
            try:
                h.update(re.sub(r'MODULE_VERSION = "\d+"', "", (E.APP_DIR / n).read_text(encoding="utf-8")).encode())
            except OSError:
                h.update(APP_VERSION.encode())
        _DRAW_SHA = h.hexdigest()
    return _DRAW_SHA


PREVIEW_DEMO = [("Ти мій світ", 0.5), ("і моя весна", 2.1), ("baby trust me now", 3.7), ("кохання назавжди", 5.6)]


def template_preview(req):
    """Коротке відео-приклад шаблону (8 с, без звуку). Робиться один раз і зберігається."""
    t = req.get("template")
    if t not in LY.TEMPLATES:
        return {"error": "Немає такого шаблону"}
    look = {**LY.LYRIC_DEFAULTS, **LY.TEMPLATES[t]["look"], "template": t,
            "logo_text": (lyric_look().get("logo_text") or "MusicL.F.")}
    key = hashlib.sha1(json.dumps([look, LY.SEG_VER, _draw_sha()], sort_keys=True).encode()).hexdigest()[:10]
    out = E.DATA_DIR / "previews" / f"{t}_{key}.mp4"
    with PREVIEW_LOCK:
        if not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            phrases = []
            for text, t0 in PREVIEW_DEMO:
                ws, tt = [], t0
                for w in text.split():
                    ws.append({"text": w, "s": round(tt, 2), "e": round(tt + 0.32, 2)})
                    tt += 0.42
                phrases.append({"start": ws[0]["s"], "end": ws[-1]["e"] + 0.4, "words": ws})
            p = {"kind": "lyric", "song": "", "song_start": 0, "song_duration": 8.0, "lyric": look,
                 "format": "_preview", "phrases": phrases, "style": {}, "volume": 1.0, "cover": ""}
            wd = tempfile.mkdtemp(prefix="avt_prev_")
            tmp = out.with_name(out.stem + ".part.mp4")
            LY.render_lyric(p, tmp, wd, encoder="x264", cache_dir=Path(wd) / "c")
            os.replace(tmp, out)
            shutil.rmtree(wd, ignore_errors=True)
            for old in out.parent.glob(f"{t}_*.mp4"):      # приклади попередніх версій більше не потрібні
                if old != out:
                    try:
                        old.unlink()
                    except OSError:
                        pass
    return {"url": f"/media/{register_file(out, 'preview')}"}
