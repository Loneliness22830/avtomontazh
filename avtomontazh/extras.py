# -*- coding: utf-8 -*-
"""Автомонтаж — Додаткове: кошик, пошук тексту, повторне розпізнавання рядка, еталони і точність, голос заздалегідь,
прев'ю, прозоре відео, самоперевірка, оновлення з архіву, резервні копії."""
from core import *
from library import *
from library import _draw_sha
from production import *
from core import _save_settings

MODULE_VERSION = "122"


# ============================================================ кошик ==


def trash_dir():
    return OUT_DIR / TRASH_NAME


def video_files(f):
    """Файли саме цього ролика в папці: song1.mp4, song1.srt, «song1 (8D).mp4»… Файли сусідніх роликів
    («song1 13-37-01.mp4», «song1 — у телефоні.mp4») сюди не входять, хоч і починаються так само."""
    stems = {x.stem for x in f.parent.glob("*.mp4") if is_main_video(x)} | {f.stem}
    out = []
    for x in f.parent.iterdir():
        if not x.is_file():
            continue
        own = [s for s in stems if x.name.startswith(s) and not x.name[len(s):len(s) + 1].isalnum()]
        if own and max(own, key=len) == f.stem:
            out.append(x)
    return out


def _move_all(files, dst):
    """Переносить усі файли або жодного: якщо якийсь зайнятий — повертає вже перенесені назад."""
    done = []
    try:
        for x in files:
            patiently(lambda: os.rename(x, dst / x.name))
            done.append(x)
    except OSError:
        for x in done:
            try:
                os.rename(dst / x.name, x)
            except OSError:
                pass
        raise ValueError("Ролик зараз відкритий в іншій програмі — закрий його і спробуй ще раз")


def trash_video(path):
    """Ролик іде в кошик на 7 днів. Якщо в папці є інші ролики — лише він зі своїми файлами, інакше вся його папка."""
    outputs_changed()
    f = Path(path).resolve()
    if not f.exists() or OUT_DIR.resolve() not in f.parents or TRASH_NAME in f.parts:
        raise ValueError("Цей файл не з папки роликів")
    alone = f.parent != OUT_DIR.resolve() and not any(
        x.is_dir() or (x.suffix.lower() == ".mp4" and x.name != f.name and is_main_video(x)) for x in f.parent.iterdir())
    src = f.parent if alone else f
    base = f"{time.strftime('%Y-%m-%d %H-%M-%S')}__{src.name if alone else f.stem}"
    dst = trash_dir() / base
    n = 2
    while dst.exists():                                # кілька роликів за одну секунду (вибрано кілька)
        dst = trash_dir() / f"{base} ({n})"
        n += 1
    dst.mkdir(parents=True)
    try:
        _move_all(list(src.iterdir()) if alone else video_files(f), dst)
    except ValueError:
        shutil.rmtree(dst, ignore_errors=True)
        raise
    if alone:
        try:
            src.rmdir()
        except OSError:                                # папку відкрито в Провіднику — порожня нікому не заважає
            pass
    (dst / ".from.txt").write_text(f"{src}\n{'dir' if alone else 'file'}", encoding="utf-8")
    for pid, p in list(PROJECTS.items()):
        if Path(p.get("output", "")).resolve() == f:
            PROJECTS.pop(pid, None)
    return {"ok": True, "name": dst.name}


def trash_list():
    d = trash_dir()
    items = []
    if d.is_dir():
        for x in sorted(d.iterdir(), reverse=True):
            if not x.is_dir():
                continue
            vids = [v for v in x.glob("*.mp4") if is_main_video(v)]
            try:
                when = time.mktime(time.strptime(x.name.split("__")[0], "%Y-%m-%d %H-%M-%S"))
            except ValueError:
                when = x.stat().st_mtime
            items.append({"name": x.name, "title": vids[0].stem if vids else x.name.split("__", 1)[-1],
                          "time": when, "left_days": max(0, round(TRASH_DAYS - (time.time() - when) / 86400, 1)),
                          "size": dir_size(x)})
    return items


def trash_restore(name):
    outputs_changed()
    x = trash_dir() / name
    if not x.is_dir() or "/" in name or "\\" in name:
        raise ValueError("Такого в кошику немає")
    try:
        ln = (x / ".from.txt").read_text(encoding="utf-8").strip().split("\n")
        src = Path(ln[0])
        single = ln[1] == "file" if len(ln) > 1 else src.suffix.lower() == ".mp4"     # записи до v72 — без другого рядка
    except OSError:
        src, single = OUT_DIR / name.split("__", 1)[-1], False
    folder = src.parent if single else src
    vids = [v for v in x.glob("*.mp4") if is_main_video(v)]
    files = [f for f in x.iterdir() if f.name != ".from.txt"]
    old = new = ""
    n = 2
    if single and vids:
        # файл із такою назвою вже є — повертаємо під новою, нічого не затираючи й не втрачаючи
        old = new = min((v.stem for v in vids), key=len)
        while any((folder / (new + f.name[len(old):])).exists() for f in files if f.name.startswith(old)):
            new = f"{old} ({n})"
            n += 1
    elif not single:
        while folder.exists() and any(folder.iterdir()):
            folder = src.with_name(f"{src.name} ({n})")
            n += 1
    folder.mkdir(parents=True, exist_ok=True)
    for f in files:
        to = folder / (new + f.name[len(old):] if old and f.name.startswith(old) else f.name)
        if not to.exists():
            patiently(lambda: os.rename(f, to))
    if all(f.name == ".from.txt" for f in x.iterdir()):    # якщо щось не повернулось — лишається в кошику, а не зникає
        shutil.rmtree(x, ignore_errors=True)
    return {"ok": True}


def trash_purge(all_=False):
    """Видаляє з кошика те, що лежить довше 7 днів (або все)."""
    freed = 0
    for it in trash_list():
        if all_ or it["left_days"] <= 0:
            freed += it["size"]
            shutil.rmtree(trash_dir() / it["name"], ignore_errors=True)
    return freed


# ============================================================ текст пісні з інтернету ==
_LS_TEMPO = re.compile(r"\b(sped|speed|spedup|slowed|slow|nightcore|пришвидшен\w*|прискорен\w*|сповільнен\w*)\b", re.I)
_LS_JUNK = re.compile(r"\b(sped|speed|slowed)[ -]?(up|down)?\b|\bspedup\b|\bnightcore\b|\breverb\b|\bofficial\b|\blyrics?\b|\b(audio|video)\b|\s(feat|ft)\.?\s.*$", re.I)


def _ls_clean(t):
    t = re.sub(r"[\(\[].*?[\)\]]", " ", t.replace("_", " "))
    return re.sub(r"\s+", " ", _LS_JUNK.sub(" ", t)).strip(" -–—.,")


def _ls_norm(t):
    return re.sub(r"[^\w]+", " ", _ls_clean(t or "").lower().replace("’", "").replace("'", "").replace("`", "")).split()


def scale_lrc(text, k):
    """Час рядків LRC, помножений на k: для пришвидшених і сповільнених версій пісні."""
    def one(m):
        t = (int(m[1]) * 60 + float(m[2].replace(":", "."))) * k
        return f"[{int(t // 60):02d}:{t % 60:05.2f}]"
    return re.sub(r"\[(\d{1,3}):(\d{2}(?:[.:]\d{1,3})?)\]", one, text)


LRCLIB = os.environ.get("AVT_LRCLIB") or "https://lrclib.net/api/search?"


def lyrics_search(sid, timeout=12):
    """Шукає текст пісні на lrclib.net (безкоштовна відкрита база текстів, без реєстрації).
    Назва файлу буває «виконавець - пісня» і навпаки, тому пробуємо обидва порядки, а потім усю назву разом."""
    import urllib.parse
    s = LIB.get(sid)
    if not s:
        raise ValueError("Пісню не знайдено")
    stem = Path(s["name"]).stem
    parts = [x for x in (_ls_clean(x) for x in stem.split(" - ")) if x]
    whole = " ".join(parts) or stem
    tries = [{"track_name": parts[1], "artist_name": parts[0]}, {"track_name": parts[0], "artist_name": parts[1]}] if len(parts) > 1 else [{"track_name": whole}]
    tries.append({"q": whole})
    title, artist = _ls_clean(s.get("title") or ""), _ls_clean(s.get("artist") or "")      # назва й виконавець із самого файлу — найточніше
    if title and artist:
        tries = [t for t in ({"track_name": title, "artist_name": artist}, *tries) if t != {"track_name": title, "artist_name": artist}]
        tries.insert(0, {"track_name": title, "artist_name": artist})
    data, seen, err, answered = [], set(), None, False
    for q in tries:
        try:
            with urlopen(Request(LRCLIB + urllib.parse.urlencode(q),
                                 headers={"User-Agent": f"Avtomontazh/{APP_VERSION} (desktop lyric video app)"}), timeout=timeout) as r:
                got = json.loads(r.read().decode("utf-8"))
            answered = True
        except Exception as e:
            err = e
            if not answered:                              # інтернету немає — ще дві спроби лише змусять чекати
                break
            continue
        for d in got or []:
            if d.get("id") not in seen:
                seen.add(d.get("id"))
                data.append(d)
        if len(data) >= 3:
            break
    if not answered:
        raise ValueError(f"Не вдалось з'єднатись із базою текстів (lrclib.net): {err}. Перевір інтернет.")
    D, tempo, want = float(s.get("duration") or 0), bool(_LS_TEMPO.search(stem)), set(_ls_norm(stem))
    want2 = set(_ls_norm(f"{artist} {title}")) if title and artist else want
    out = []
    for d in data:
        plain = (d.get("plainLyrics") or "").strip()
        synced = (d.get("syncedLyrics") or "").strip()
        if not plain and synced:
            plain = "\n".join(re.sub(r"^(\[[^\]]*\])+", "", ln).strip() for ln in synced.splitlines())
        if not plain:
            continue
        dd = float(d.get("duration") or 0)
        k = D / dd if D and dd else 1.0
        note, off = "", abs(D - dd) if D and dd else 9.0
        other = bool(_LS_TEMPO.search(f"{d.get('trackName') or ''} {d.get('albumName') or ''}"))
        if synced and off > 2.5:
            # інша версія пісні: чужий час рядків лише зіпсував би розстановку. Пришвидшену чи сповільнену — перераховуємо
            if (tempo or other) and 0.6 < k < 1.7:
                synced, note, off = scale_lrc(synced, k), "час рядків підігнано під твою версію", 2.5
            else:
                synced, note = "", "інша тривалість, тому лише текст"
        have = set(_ls_norm(f"{d.get('artistName') or ''} {d.get('trackName') or ''}"))
        name = max(len(w & have) / max(1, len(w | have)) for w in (want, want2))
        out.append((-round(name, 1), off > 2.5, not synced, off,
                    {"artist": d.get("artistName") or "", "title": d.get("trackName") or "", "album": d.get("albumName") or "",
                     "duration": dd, "lyrics": plain, "synced": synced, "note": note, "same": round(name, 2)}))
    out.sort(key=lambda x: x[:4])
    return {"query": " — ".join(parts) or stem, "items": [x[4] for x in out[:8]]}


def lyrics_auto(sid, force=False):
    """Текст для пісні, у якої його ще немає: знаходиться за назвою й виконавцем і зберігається сам.
    Беремо лише певний збіг назви — чужий текст гірший за порожній. Інакше кажемо, що є схожі варіанти."""
    d = song_data(sid)
    if not force and not lyrics_wanted(d):
        return {"found": False}
    s = LIB.get(sid)
    if not s:
        return {"found": False}
    near = ""                                             # файл .lrc чи .txt поруч із піснею — найнадійніше
    for ext in (".lrc", ".txt"):
        f = Path(s["path"]).with_suffix(ext)
        if f.is_file():
            t = f.read_text(encoding="utf-8-sig", errors="replace")
            near = "\n".join(ln.rstrip() for ln in t.splitlines() if not re.match(r"^\s*\[(ar|ti|al|by|offset|length|re|ve|id|la):", ln, re.I)).strip()
            if near:
                break
    if near:
        save_song_data(sid, lyrics=near, lyrics_src={"file": True})
        return {"found": True, "lyrics": near, "src": {"file": True}}
    r = lyrics_search(sid, timeout=7)
    items = r["items"]
    it = next((x for x in items if x["same"] >= 0.6), None)
    if not it:
        save_song_data(sid, lyrics_none=time.time())
        return {"found": False, "maybe": len(items), "query": r["query"]}
    text = it["synced"] or it["lyrics"]
    src = {"artist": it["artist"], "title": it["title"], "timed": bool(it["synced"])}
    kw = {}
    a, t = set(_ls_norm(it["artist"])), set(_ls_norm(it["title"]))
    ma, mt = set(_ls_norm(s.get("artist") or "")), set(_ls_norm(s.get("title") or ""))
    if a and t and ma and mt and a != t and a == mt and t <= ma | t and len(t & ma) >= len(ma) * 0.6:
        kw["swap"] = f"{s['artist']} - {s['title']}"
    if song_data(sid).get("lyrics", "").strip():          # поки шукали, людина вставила свій
        return {"found": False}
    save_song_data(sid, lyrics=text, lyrics_src=src, lyrics_none=0, **kw)
    log(f"Текст знайдено: {it['artist']} — {it['title']}" + (" (є час рядків)" if it["synced"] else ""))
    return {"found": True, "lyrics": text, "src": src, "swap": bool(kw)}


# ============================================================ розпізнати один рядок ==
def run_line(req):
    """Розпізнає ще раз лише одну фразу — точнішою моделлю, з текстом цієї фрази як підказкою."""
    try:
        p = PROJECTS[req["pid"]]
        ph = req["phrase"]
        a, b = float(ph["start"]), float(ph["end"])
        st = max(0.0, a - 0.6)
        en = min(float(p["song_duration"]), b + 0.6)
        text = " ".join(str(w.get("text", "")).strip() for w in ph["words"] if str(w.get("text", "")).strip())
        quality = req.get("quality") or "accurate"
        ram = E.free_ram_gb()
        if quality == "accurate" and ram is not None and ram < 3:
            quality = "balanced"
        set_job(stage="prepare", progress=0.0, message="Готую розпізнавання…")
        WORKER.prepare(quality)

        def on_event(ev):
            if ev["type"] == "stage":
                set_job(stage="recognize", progress=0.0, message=ev.get("message") or "Розпізнаю рядок…")
            elif ev["type"] == "progress":
                set_job(progress=ev.get("v", 0))
        res = WORKER.call({"cmd": "recognize", "song": p["song"], "start": float(p["song_start"]) + st, "duration": en - st,
                           "quality": quality, "language": p.get("language", ""), "lyrics": text}, on_event)
        if JOB.get("cancel"):
            raise Cancelled()
        rec = [{"text": w["text"], "s": float(w["s"]) + st, "e": float(w["e"]) + st, "p": w.get("p", 1.0)} for w in res["words"]]
        rec = [w for w in rec if w["e"] > a - 0.4 and w["s"] < b + 0.4]
        if not rec:
            raise ValueError("У цьому місці не вдалось розпізнати спів — постав слова вручну")
        target = E.parse_lyrics(text)
        al = E.align_lyrics(E.clean_words(rec, 30.0), target, log=log) if target else rec
        if len(al) != len(target):                     # текст і спів не збіглись — ділимо час рівномірно між словами фрази
            s0, e0 = min(w["s"] for w in rec), max(w["e"] for w in rec)
            k = (e0 - s0) / max(1, len(target))
            al = [{"text": t["text"], "s": s0 + i * k, "e": s0 + (i + 1) * k * 0.95} for i, t in enumerate(target)]
        words = [{"text": t["text"], "s": round(w["s"], 3), "e": round(w["e"], 3),
                  **({"p": round(w["p"], 2)} if w.get("p", 1) < 0.5 else {})} for t, w in zip(target, al)]
        set_job(busy=False, stage="done", progress=1.0,
                result={"mode": "line", "words": words, "start": round(words[0]["s"], 3),
                        "end": round(max(words[-1]["e"] + 0.25, b if b > words[-1]["e"] else 0), 3), "quality": quality})
    except Cancelled:
        set_job(busy=False, stage="cancelled")
    except Exception as e:
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


def library_sig():
    """Короткий «відбиток» папок з піснями — щоб помітити нові файли без повного оновлення."""
    root = songs_dir()
    n, newest = 0, 0.0
    for r in [root] + [Path(d) for d in extra_dirs()]:
        for f in list_song_files(r):
            n += 1
            try:
                newest = max(newest, f.stat().st_mtime)
            except OSError:
                pass
    return f"{n}|{int(newest)}"


# ============================================================ еталонні пісні і точність ==
REF_DIR = E.DATA_DIR / "еталони"


def shown_times(phrases):
    """Коли кожне слово з'являється на екрані — саме це людина виправляє в редакторі."""
    out = []
    for ph in LY.prepare_phrases(apply_edits(phrases)):
        for w in ph["words"]:
            out.append((str(w["text"]).strip(), round(float(w["_t"]), 3)))
    return out


def save_reference(pid):
    """Виправлений вручну ролик → еталон: точний час кожного слова, з яким порівнюється розпізнавання."""
    p = PROJECTS.get(pid)
    if not p or p.get("kind") != "lyric":
        raise ValueError("Ролик уже недоступний")
    REF_DIR.mkdir(parents=True, exist_ok=True)
    rid = hashlib.md5(f"{p['song']}|{p['song_start']:.2f}|{p['song_duration']:.2f}".encode()).hexdigest()[:10]
    data = {"id": rid, "song": p["song"], "name": Path(p.get("song_name") or p["song"]).stem, "start": p["song_start"],
            "duration": p["song_duration"], "lyrics": p.get("lyrics", ""), "language": p.get("language", ""),
            "words": shown_times(p["phrases"]), "saved": time.time()}
    if len(data["words"]) < 3:
        raise ValueError("Замало слів для еталона")
    (REF_DIR / f"{rid}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "id": rid, "words": len(data["words"]), "refs": list_references()}


def list_references():
    out = []
    if REF_DIR.is_dir():
        for f in sorted(REF_DIR.glob("*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                out.append({"id": d["id"], "name": d["name"], "words": len(d["words"]), "range": [d["start"], d["start"] + d["duration"]],
                            "ok": Path(d["song"]).exists()})
            except (OSError, ValueError, KeyError):
                pass
    return out


def run_accuracy(req):
    """Розпізнає кожну еталонну пісню так само, як при створенні ролика, і рахує похибку часу слів."""
    try:
        quality = req.get("quality") or "fast"
        refs = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(REF_DIR.glob("*.json"))] if REF_DIR.is_dir() else []
        refs = [r for r in refs if Path(r["song"]).exists()]
        if not refs:
            raise ValueError("Ще немає еталонів: виправ час слів у якомусь ролику і натисни «⭐ Зберегти як еталон»")
        rows, all_ref, all_pred = [], [], []
        set_job(batch_n=len(refs))
        for i, r in enumerate(refs):
            set_job(batch_i=i, stage="recognize", progress=0.0, message=f"Еталон {i + 1} з {len(refs)}: {r['name']}")
            p = E.new_project()
            p.update(kind="lyric", song=r["song"], song_name=Path(r["song"]).name, song_start=r["start"], song_duration=r["duration"],
                     clips=[], lyrics=r.get("lyrics", ""), language=r.get("language", ""), quality=quality, lyric=lyric_look(),
                     align=bool(req.get("align")))
            recognize_into(p)
            pred = shown_times(p["phrases"])
            ref = [tuple(x) for x in r["words"]]
            m = E.compare_timings(ref, pred)
            rows.append({"name": r["name"], **m})
            off = len(all_ref)
            all_ref += [(t, s_ + off * 1000) for t, s_ in ref]       # пісні не змішуються між собою
            all_pred += [(t, s_ + off * 1000) for t, s_ in pred]
        total = E.compare_timings(all_ref, all_pred)
        hist = load_settings().get("accuracy") or []
        hist.insert(0, {"time": time.time(), "version": APP_NAME, "quality": quality + ("+align" if req.get("align") else ""), **total})
        set_setting("accuracy", hist[:20])
        set_job(busy=False, stage="done", progress=1.0, result={"mode": "accuracy", "rows": rows, "total": total, "history": hist[:20]})
    except Cancelled:
        set_job(busy=False, stage="cancelled")
    except Exception as e:
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


# ============================================================ голос заздалегідь ==
PRESEP = {"key": None, "state": "", "progress": 0.0}


def presep(req):
    """Поки людина пише текст, відділяємо голос вибраного шматка у фоні (результат кешується)."""
    s = LIB.get(req.get("song"))
    if not s:
        return
    a, b = [float(x) for x in req["range"]]
    key = f"{s['path']}|{a:.2f}|{b:.2f}"
    with LOCK:
        busy = JOB["busy"]
    if busy or PRESEP["key"] == key or PRESEP["state"] == "work":
        return
    PRESEP.update(key=key, state="work", progress=0.0)

    def run():
        def on_event(ev):
            if ev["type"] == "progress":
                PRESEP["progress"] = ev.get("v", 0)
        try:
            WORKER.call({"cmd": "separate", "song": s["path"], "start": a, "duration": b - a}, on_event)
            PRESEP.update(state="done", progress=1.0)
        except Exception as e:
            log(f"Голос заздалегідь не відділено: {e}")
            PRESEP.update(state="", key=None)
    threading.Thread(target=run, daemon=True).start()


def models_info():
    try:
        return WORKER.call({"cmd": "models"}, lambda ev: None).get("models", {})
    except Exception as e:
        return {"error": str(e)}


# ============================================================ приклади «до / після» ==
_EX_LOCK = threading.Lock()
# що треба, щоб налаштування було видно: свій текст, пауза без слів, фото на фоні, кінцівка тощо
_EX_NEED = {"icons": "icons", "sticker": "gap", "sticker_style": "gap", "intro": "intro", "endcard": "end",
            "grade": "photo", "bg_dim": "photo", "kenburns": "photo", "bg_media": "photo", "bg_every": "photos", "bg_trans": "photos",
            "bg_cover": "cover", "cover_colors": "cover", "disc_ring": "cover", "text_auto": "photo", "text_band": "photo",
            "logo_img": "logo", "logo_pos": "logo", "logo_op": "logo", "logo_size": "logo", "big_by": "long", "max_words": "long"}
_EX_TPL = {"disc_ring": "disc", "next_line": "credits", "story_box": "stories"}     # діють лише у своєму шаблоні


def demo_photo(n=0):
    """Власний малюнок для прикладів (коли свого фото ще немає): захід сонця в горах або нічне місто."""
    import numpy as np
    out = E.DATA_DIR / "previews" / f"demo_{n}.jpg"
    if out.exists():
        return str(out)
    W, H = 720, 1280
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    v = (yy / H)[..., None]
    top, mid, low = ([38, 30, 84], [214, 92, 110], [255, 196, 120]) if n == 0 else ([6, 10, 34], [22, 34, 88], [70, 52, 120])
    top, mid, low = (np.array(c, np.float32) for c in (top, mid, low))
    img = np.where(v < .5, top + (mid - top) * v * 2, mid + (low - mid) * (v - .5) * 2)
    d = np.hypot(xx - W * (.62 if n == 0 else .28), yy - H * (.52 if n == 0 else .2))[..., None]
    img = img + (np.array([255, 236, 190], np.float32) - img) * np.clip((92 - d) / 6, 0, 1) + 70 * np.exp(-d / 170)
    rnd = np.random.default_rng(4 + n)
    if n == 0:                                             # гори шарами
        for k, (y0, c) in enumerate(((.60, [150, 70, 104]), (.70, [96, 44, 88]), (.82, [44, 24, 58]))):
            x = xx[0] / W * 6.28
            r = sum(np.sin(x * f + p) * a for f, p, a in zip((1.3 + k, 3.1, 7.7), rnd.uniform(0, 6, 3), (.05, .022, .008)))
            img = np.where((yy > (y0 + r)[None, :] * H)[..., None], np.array(c, np.float32), img)
    else:                                                  # місто з вікнами
        x = 0
        while x < W:
            w, h = int(rnd.integers(50, 120)), int(rnd.integers(260, 640))
            img[H - h:, x:x + w] = [13, 14, 30]
            for wy in range(H - h + 20, H - 20, 30):
                for wx in range(x + 9, min(W, x + w) - 14, 20):
                    if rnd.random() < .38:
                        img[wy:wy + 13, wx:wx + 9] = [255, 214, 130] if rnd.random() < .8 else [150, 190, 255]
            x += w + 3
    img = np.clip(img + rnd.normal(0, 2.2, img.shape), 0, 255).astype(np.uint8)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part.jpg")
    subprocess.run([E.FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-i", "-", "-q:v", "3", str(tmp)],
                   input=img.tobytes(), check=True, creationflags=E.NO_WINDOW)
    os.replace(tmp, out)
    return str(out)


def _ex_phrases(req, need, dur):
    """Рядки для прикладу: у редакторі — справжні фрази ролика, інакше — перші рядки тексту пісні (час приблизний)."""
    if need == "icons":
        lines = [[("люблю", None), ("тебе", "heart")], [("горить", None), ("вогонь", "flame")], [("наша", None), ("зірка", "star")]]
        lines = [[{"text": t, **({"icon": i} if i else {})} for t, i in ln] for ln in lines]
    else:
        src = req.get("phrases") or []
        if src:
            lines = [[{k: w[k] for k in ("text", "big", "accent", "color", "back") if w.get(k) is not None} for w in ph.get("words") or [] if str(w.get("text") or "").strip()]
                     for ph in src]
        else:
            lines = [[{"text": w} for w in ln.split()] for ln in E.clean_lyrics_text(req.get("lyrics") or "").splitlines()]
        lines = [ln[:8] for ln in lines if ln][:4] or [[{"text": w} for w in ln.split()] for ln in ("місто не спить", "ми летимо крізь ніч", "і світло навколо нас")]
    if need == "long":
        flat = [w for ln in lines for w in ln]
        while len(flat) < 7:
            flat = flat + flat
        lines = [flat[:7], flat[7:14]] if len(flat) >= 14 else [flat[:7]]
    out, t = [], 2.7 if need == "intro" else .35
    stop = dur - (2.5 if need == "end" else .2)
    for ln in lines:
        a, ws = t, []
        for k, w in enumerate(ln):
            step = .26 + .035 * min(9, len(w["text"])) + (.5 if need == "long" and k % 3 == 2 else 0)
            if t + step > stop and ws:
                break
            ws.append({**w, "s": round(t, 2), "e": round(t + step - .03, 2)})
            t += step
        out.append({"start": round(a, 2), "end": round(t + .1, 2), "words": ws})
        t += 2.6 if need == "gap" and len(out) == 1 else .25
        if t > stop - .5:
            break
    return out


def setting_example(req):
    """Короткий ролик без звуку: як виглядає кадр із певним значенням одного налаштування.
    Якщо в поточному шаблоні воно нічого не міняє — показує шаблон, де міняє, і каже про це."""
    key, off, val = str(req.get("key") or ""), req.get("off"), req.get("val")
    if key != "format" and key not in LY.LYRIC_DEFAULTS:
        raise ValueError("Немає прикладу для цього налаштування")
    need = _EX_NEED.get(key, "")
    dur = 5.0 if need in ("intro", "end", "gap", "photos") else 4.0
    look = {**lyric_look(), **(req.get("look") or {})}
    if key != "intro":
        look["intro"] = False
    if key != "endcard":
        look["endcard"] = False
    p = E.new_project()
    song, a, cover, name = "", 0.0, "", "Виконавець - Назва.mp3"
    fmt = (PROJECTS[req["pid"]].get("format") if req.get("pid") in PROJECTS else "") or req.get("format") or "vertical"
    if req.get("pid") in PROJECTS:
        q = PROJECTS[req["pid"]]
        song, a, cover, name = q.get("song") or "", float(q.get("song_start") or 0), q.get("cover") or "", q.get("song_name") or name
        ph = req.get("phrases") or []
        a += max(0.0, float(ph[0]["start"]) - .35) if ph else 0.0
    elif LIB.get(req.get("song")):
        s = LIB.get(req["song"])
        cov = COVERS / f"{req['song']}.jpg"
        song, a, cover, name = s["path"], float((req.get("range") or [0])[0]), str(cov) if cov.exists() else "", s["name"]
    if song and not Path(song).is_file():
        song = ""
    if song:
        full = E.media_duration(song)
        a = max(0.0, min(a, full - dur))
        if full < dur + .1:
            song = ""
    notes = []
    if need in ("photo", "photos"):
        own = [f for f in LY.bg_files(look) if not f.lower().endswith(tuple(LY.VIDEO_EXT))]
        if need == "photos" and len(own) < 2:
            own = [demo_photo(0), demo_photo(1)]
        elif not own:
            own = [demo_photo(0)]
            if key != "bg_media":
                notes.append("Фото для прикладу — наш малюнок. З твоїми фото буде так само.")
        look["bg_list"], look["bg_media"] = own[:4], own[0]
        if need == "photos" and key != "bg_every":
            look["bg_every"] = "beat2"
        look["bg_cover"] = False
    elif key in ("switch_bg", "trans", "bg_anim", "bg_cover"):
        look["bg_list"], look["bg_media"] = [], ""
        if key == "trans":
            look["switch_bg"] = True
        if key != "bg_cover":
            look["bg_cover"] = False
        if key in ("switch_bg", "trans"):
            look["bg_anim"] = ""
    if need == "cover" and not (cover and Path(cover).is_file()):
        cover = demo_photo(0)
        notes.append("У пісні ще немає обкладинки, тому в прикладі — наш малюнок.")
    if need == "logo" and key != "logo_img" and not (look.get("logo_img") and Path(look["logo_img"]).is_file()):
        look["logo_img"] = str(E.APP_DIR / "icon.ico")
    if key == "sticker_style":
        look["sticker"] = True
    if key in ("logo_speed", "logo_text"):
        look["logo"] = True
    phrases = _ex_phrases(req, need, dur)

    def build(lk, v):
        lk = {**lk, key: v} if key != "format" else dict(lk)
        if key == "template" and v in LY.TEMPLATES:        # два шаблони поруч: кожен зі своїм оформленням
            lk.update({k: x for k, x in LY.TEMPLATES[v]["look"].items() if k not in ("intro",)}, font_big="", font_small="", custom=False)
            lk.pop("custom", None)
        if key == "bg_media" and not v:
            lk["bg_list"], lk["bg_media"] = [], ""
        elif key == "bg_media":
            lk["bg_media"] = lk["bg_list"][0]
        pr = dict(p)
        ph2 = E.resplit([{**x, "words": [dict(w) for w in x["words"]]} for x in phrases], int(lk.get("max_words") or 4)) if key == "max_words" or need != "long" else phrases
        pr.update(kind="lyric", song=song, song_name=name, song_start=a, song_duration=dur, clips=[], format=v if key == "format" else fmt,
                  draft=True, loudnorm=False, cover=cover, lyric=lk, style={**default_style(), **(req.get("style") or {})}, phrases=ph2)
        return pr

    wd0 = Path(tempfile.gettempdir()) / f"avt_ex_{os.getpid()}"

    def sign(lk, v):
        d = LY.scene(build(lk, v), wd0, str)
        return json.dumps(d, sort_keys=True, default=str)

    with _EX_LOCK:
        t = look.get("template") or "star"
        other = req.get("probe") if req.get("probe") is not None else (val if val != off else None)
        if other is not None:
            tried = [t] + [x for x in (_EX_TPL.get(key), "star", "swiss", "disc") if x and x != t]
            for x in tried:
                lk = {**look, "template": x}
                if x != t:
                    lk.update({k: v for k, v in LY.TEMPLATES[x]["look"].items() if k not in (key, "intro")})
                    lk.update(font_big="", font_small="", layout_mode="", bg_anim="" if key != "bg_anim" else lk.get("bg_anim"))
                if sign(lk, off) != sign(lk, other):
                    if x != t:
                        notes.insert(0, f"У шаблоні «{LY.TEMPLATES[t]['name']}» це нічого не змінює. Приклад — у шаблоні «{LY.TEMPLATES[x]['name']}».")
                    look = lk
                    break
        pr = build(look, val)
        h = hashlib.sha1(json.dumps([pr["lyric"], pr["phrases"], pr["style"], song, round(a, 2), dur, cover, pr["format"], _draw_sha()],
                                    sort_keys=True, default=str).encode()).hexdigest()[:16]
        d = E.DATA_DIR / "previews" / "ex"
        out = d / f"{h}.mp4"
        if not out.exists():
            d.mkdir(parents=True, exist_ok=True)
            wd = tempfile.mkdtemp(prefix="avt_exv_")
            tmp = out.with_name(out.stem + ".part.mp4")
            LY.render_lyric(pr, tmp, wd, cache_dir=Path(wd) / "segs")
            os.replace(tmp, out)
            shutil.rmtree(wd, ignore_errors=True)
            old = sorted(d.glob("*.mp4"), key=lambda f: f.stat().st_mtime)
            for f in old[:-160]:                           # тримаємо останні 160 — це ~50 МБ
                try:
                    f.unlink()
                except OSError:
                    pass
    return {"url": f"/media/{register_file(out, 'preview')}", "note": " ".join(notes)}


def _ex_song(req):
    """Пісня й початок шматка для прикладу звуку: (файл, початок, скільки є далі, відділений голос, музика)."""
    if req.get("pid") in PROJECTS:
        p = PROJECTS[req["pid"]]
        a, full = E.song_span(p)
        return p["song"], a, full, p.get("vocals_wav") or "", p.get("music_wav") or ""
    s = LIB.get(req.get("song"))
    if not s:
        raise ValueError("Спершу вибери пісню")
    r = [float(x) for x in (req.get("range") or [0, 20])]
    return s["path"], r[0], max(3.0, min(E.media_duration(s["path"]), r[1]) - r[0]), "", ""


def sound_example(req):
    """Один момент пісні «до» і «після»: ті самі фільтри, що й у готовому ролику. Повертає два файли однакової довжини."""
    kind, val = str(req.get("key")), req.get("val")
    song, a, full, voc, mus = _ex_song(req)
    L = min(10.0, full)
    if kind in ("vboost", "minus") and not (voc and Path(voc).exists()):
        with LOCK:
            if JOB["busy"]:
                raise ValueError("зараз робиться ролик; спробуй, коли він буде готовий")
        r = WORKER.call({"cmd": "separate", "song": song, "start": a, "duration": full}, lambda ev: None)
        voc, mus = r.get("vocals") or "", r.get("music") or ""
        if not (voc and Path(voc).is_file()):
            raise ValueError("голос цього шматка відділити не вдалось")
    # де цікавіше слухати: гучна середина шматка; кінець — для відлуння і зациклення
    off = 0.0 if kind in ("loop",) else max(0.0, full - L) if kind == "echo_tail" else max(0.0, min(full - L, full * .35))
    base = {"song": song, "lyric": {}, "volume": 1.0, "loudnorm": True, "loud_i": -14}
    F = lambda p, tail="": f"[0:a]aresample=44100,{E.audio_chain(p, L, fades=kind == 'echo_tail')}{tail}[a]"
    A = lambda src, st: ["-ss", f"{st:.3f}", "-t", f"{L:.3f}", "-i", str(src)]
    main = A(song, a + off)
    before, after = (main, F(base)), None
    k = 1.0
    if kind == "audio_eq":
        after = (main, F({**base, "audio_eq": val}))
    elif kind == "echo_tail":
        after = (main, F({**base, "echo_tail": True}))
    elif kind == "volume":
        after = (main, F({**base, "volume": float(val)}))
    elif kind == "loud":
        before = (main, F({**base, "loudnorm": False}))
        after = (main, F({**base, "loud_i": val if val == "off" else float(val), "loudnorm": val != "off"}))
    elif kind == "vboost":
        after = (main + A(voc, off), f"[0:a]aresample=44100[m];[1:a]aresample=44100,volume={0.15 + 0.5 * min(1.0, float(val)):.2f}[v];"
                 f"[m][v]amix=inputs=2:duration=first:normalize=0,{E.audio_chain(base, L, fades=False)}[a]")
    elif kind == "minus" and not (mus and Path(mus).is_file()):
        raise ValueError("музику цього шматка відділити не вдалось")
    elif kind == "minus":
        after = (A(mus, off), F(base))
    elif kind == "eight_d":
        after = (main, F(base, "," + E.eight_d_filter(val, 3.0)))
    elif kind in ("slowed", "spedup"):
        v = E.SPEED_VARIANTS[kind]
        k = v["k"]
        after = (main, F(base, f",asetrate=44100*{k},aresample=44100{v['fx']},alimiter=limit=0.95:level=false"))
    elif kind == "loop":                                    # кінець і одразу початок: зі стиком і без
        x, h = E.LOOP_X, L / 2
        end = a + full
        seg = ["-ss", f"{end - h:.3f}", "-t", f"{h + x:.3f}", "-i", str(song), "-ss", f"{a:.3f}", "-t", f"{h:.3f}", "-i", str(song)]
        ch = E.audio_chain(base, L, fades=False)
        before = (seg, f"[0:a]aresample=44100,atrim=0:{h:.3f},afade=t=out:st={h - .5:.3f}:d=0.5[e];[1:a]aresample=44100,afade=t=in:d=0.3[s];[e][s]concat=n=2:v=0:a=1,{ch}[a]")
        after = (seg, f"[0:a]aresample=44100,asplit[p][q];[p]atrim=0:{h:.3f}[e];[q]atrim={h:.3f}:{h + x:.3f},asetpts=PTS-STARTPTS,afade=t=out:d={x}[t];"
                      f"[1:a]aresample=44100,afade=t=in:d={x}[s0];[s0][t]amix=inputs=2:duration=first:normalize=0[s];[e][s]concat=n=2:v=0:a=1,{ch}[a]")
    if not after:
        raise ValueError("Немає прикладу для цього налаштування")
    d = E.DATA_DIR / "previews" / "exa"
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for args, graph in (before, after):
        f = d / (hashlib.sha1(json.dumps([args, graph, "2"]).encode()).hexdigest()[:16] + ".m4a")
        if not f.exists():
            tmp = f.with_name(f.stem + ".part.m4a")
            run_ff([E.FFMPEG, "-y", "-v", "error", *args, "-filter_complex", graph, "-map", "[a]", "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(tmp)],
                   "зробити приклад звуку")
            os.replace(tmp, f)
        out.append(f"/media/{register_file(f, 'preview')}")
    for old in sorted(d.glob("*.m4a"), key=lambda f: f.stat().st_mtime)[:-60]:
        try:
            old.unlink()
        except OSError:
            pass
    return {"a": out[0], "b": out[1], "k": k, "len": L}


def quality_example(req):
    """Справжній шматок ролика в цій якості: збільшений фрагмент кадру (картинкою) або рух (коротким відео) і вага 30 секунд."""
    look = {**lyric_look(), **(req.get("look") or {}), "intro": False, "endcard": False}
    vq = E.vq_clean(req.get("vq"))
    song, a, cover = "", 0.0, ""
    s = LIB.get(req.get("song"))
    if s and Path(s["path"]).is_file():
        song, a = s["path"], float((req.get("range") or [0])[0])
        cov = COVERS / f"{req['song']}.jpg"
        cover = str(cov) if cov.exists() else ""
        if E.media_duration(song) - a < 2.2:
            song = ""
    motion = req.get("key") == "vq_fps"
    p = E.new_project()
    p.update(kind="lyric", song=song, song_name=s["name"] if s else "", song_start=a, song_duration=2.0, clips=[], format=req.get("format") or "vertical",
             draft=bool(req.get("draft")), loudnorm=False, cover=cover, lyric=look, style=default_style(), phrases=_ex_phrases(req, "", 2.0), vq=vq)
    d = E.DATA_DIR / "previews" / "exq"
    h = hashlib.sha1(json.dumps([look, vq, p["phrases"], song, a, p["format"], p["draft"], motion, _draw_sha()], sort_keys=True, default=str).encode()).hexdigest()[:16]
    out, info = d / (h + (".mp4" if motion else ".jpg")), d / f"{h}.json"
    with _EX_LOCK:
        if not (out.exists() and info.exists()):
            d.mkdir(parents=True, exist_ok=True)
            wd = Path(tempfile.mkdtemp(prefix="avt_exq_"))
            v, t0 = wd / "v.mp4", time.time()
            LY.render_lyric(p, v, wd, encoder="x264", cache_dir=wd / "segs")
            spent = time.time() - t0
            if motion:
                run_ff([E.FFMPEG, "-y", "-v", "error", "-i", str(v), "-an", "-vf", "scale=-2:720", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(out)],
                       "зробити приклад")
            else:                                          # та сама ділянка кадру, розтягнута однаково — різницю видно оком
                run_ff([E.FFMPEG, "-y", "-v", "error", "-ss", "1.2", "-i", str(v), "-frames:v", "1",
                        "-vf", "crop=iw*0.34:iw*0.34:(iw-iw*0.34)*0.42:(ih-iw*0.34)*0.5,scale=560:560:flags=bilinear", "-q:v", "2", str(out)], "зробити приклад")
            info.write_text(json.dumps({"mb": v.stat().st_size / 2 * 30 / 2 ** 20, "sec": spent}))
            shutil.rmtree(wd, ignore_errors=True)
            for old in sorted(d.glob("*.*"), key=lambda f: f.stat().st_mtime)[:-80]:
                try:
                    old.unlink()
                except OSError:
                    pass
    j = json.loads(info.read_text())
    mb = j["mb"]
    return {"url": f"/media/{register_file(out, 'preview')}", "img": not motion,
            "cap": f"30 с ≈ {mb:.0f} МБ" if mb >= 10 else f"30 с ≈ {mb:.1f} МБ".replace(".", ",")}


# ============================================================ прев'ю 5 с зі звуком ==
def lyric_preview_video(req):
    """5 секунд з початку вибраного шматка: твій текст, оформлення і звук — без розпізнавання (час слів приблизний)."""
    sid = req.get("song")
    s = LIB.get(sid)
    if not s:
        raise ValueError("Спершу вибери пісню")
    a = float((req.get("range") or [0])[0])
    dur = 5.0
    lines = E.clean_lyrics_text(req.get("lyrics") or "").splitlines()[:3] or ["Тут буде", "текст твоєї пісні"]
    p = E.new_project()
    p.update(kind="lyric", song=s["path"], song_name=s["name"], song_start=a, song_duration=dur, clips=[],
             format=req.get("format") or "vertical", draft=True, loudnorm=False)
    p["lyric"] = {**lyric_look(), **(req.get("look") or {}), "intro": False}
    p["style"] = {**default_style(), **(req.get("style") or {})}
    cov = COVERS / f"{sid}.jpg"
    p["cover"] = str(cov) if cov.exists() else ""
    mw = int(p["lyric"].get("max_words", 4))
    phrases, t = [], 0.25
    per = (dur - 0.3) / max(1, min(3, len(lines)))
    for ln in lines[:3]:
        ws = ln.split()[:mw] or ["…"]
        step = per * 0.7 / len(ws)
        phrases.append({"start": round(t, 2), "end": round(t + per - 0.1, 2),
                        "words": [{"text": w, "s": round(t + k * step, 2), "e": round(t + (k + 1) * step, 2)} for k, w in enumerate(ws)]})
        t += per
    p["phrases"] = phrases
    wd = tempfile.mkdtemp(prefix="avt_lv_")
    out = Path(wd) / "preview.mp4"
    LY.render_lyric(p, out, wd, cache_dir=Path(wd) / "segs")
    return f"/media/{register_file(out, 'preview')}"


# ============================================================ прозоре відео ==
def run_overlay(req):
    try:
        p = PROJECTS[req["pid"]]
        set_job(stage="render", progress=0.0, message="Роблю прозоре відео з текстом…", duration=float(p["song_duration"]))
        out = Path(p["output"])
        dst = out.with_name(f"{out.stem} (прозорий текст).mov")
        tmp = dst.with_name(dst.stem + ".new.mov")
        wd = tempfile.mkdtemp(prefix="avt_ov_")
        group = LY.ProcGroup()
        RENDER_PROC[0] = group
        try:
            LY.render_overlay({**p, "phrases": apply_edits(p["phrases"])}, tmp, wd, on_progress=lambda v: set_job(progress=v), group=group)
        finally:
            RENDER_PROC[0] = None
            shutil.rmtree(wd, ignore_errors=True)
        if JOB.get("cancel"):
            raise Cancelled()
        p["out_overlay"] = str(replace_file(tmp, dst))
        save_project(p)
        set_job(busy=False, stage="done", progress=1.0, result={"mode": "overlay", "path": p["out_overlay"],
                                                              "items": [item_payload(p["pid"])]})
    except Cancelled:
        set_job(busy=False, stage="cancelled")
    except Exception as e:
        log(traceback.format_exc())
        set_job(busy=False, stage="error", error=friendly_error(e))


# ============================================================ самоперевірка ==
def selftest():
    """Швидка перевірка, що все на місці і працює: версії файлів, FFmpeg, шрифти, кожен шаблон, звук, таймінги."""
    res = []

    def check(name, fn):
        t = time.time()
        try:
            msg = fn() or ""
            res.append({"name": name, "ok": True, "msg": msg, "sec": round(time.time() - t, 1)})
        except Exception as e:
            res.append({"name": name, "ok": False, "msg": str(e)[:300], "sec": round(time.time() - t, 1)})

    def versions():
        if FILE_WARNINGS:
            raise RuntimeError(" ".join(FILE_WARNINGS))
        return f"версія {APP_NAME}, усі файли однієї версії"

    def ffmpeg():
        out = subprocess.run([E.FFMPEG, "-version"], capture_output=True, text=True, creationflags=E.NO_WINDOW).stdout.split("\n")[0]
        if not out:
            raise RuntimeError("FFmpeg не запускається")
        return out[:60]

    def fonts():
        bad = [f.name for f in E.FONTS_DIR.iterdir() if f.suffix.lower() in (".ttf", ".otf") and not E.font_family(f)]
        if bad:
            raise RuntimeError("Пошкоджені файли шрифтів (заміни їх або видали): " + ", ".join(bad))
        fam = sorted({E.font_family(f) for f in E.FONTS_DIR.iterdir() if f.suffix.lower() in (".ttf", ".otf")} - {None})
        need = {"Avt Cond", "Avt Round", "Avt Lyric Serif"}
        miss = need - set(fam)
        if miss:
            raise RuntimeError("Бракує шрифтів: " + ", ".join(sorted(miss)))
        return f"шрифтів: {len(fam)}"

    def timing():
        env = [-60.0] * 900
        for i in list(range(0, 200)) + list(range(700, 900)):
            env[i] = -15.0
        rec = [{"text": "я", "s": 0.2, "e": 0.6}, {"text": "іду", "s": 0.7, "e": 1.4}, {"text": "ніч", "s": 1.6, "e": 7.4},
               {"text": "знов", "s": 7.5, "e": 8.2}]
        ph = E.words_to_phrases(rec, 9, 6, 40, "", env=env)
        if len(ph) != 2 or ph[0]["end"] > 2.6 or ph[1]["start"] < 6.9:
            raise RuntimeError(f"слова в програші: {ph}")
        al = E.align_lyrics([{"text": "раз", "s": 0, "e": .3}, {"text": "три", "s": 1, "e": 1.3}], E.parse_lyrics("раз два три"), log=lambda *_: None)
        if [w["text"] for w in al] != ["раз", "два", "три"] or not al[1].get("miss"):
            raise RuntimeError("зіставлення тексту зі співом працює неправильно")
        return "слова не потрапляють у програш, текст зіставляється"

    def templates():
        wd = tempfile.mkdtemp(prefix="avt_st_")
        ph = [{"start": 0.2, "end": 1.8, "words": [{"text": "перевірка", "s": 0.2, "e": 0.8}, {"text": "звʼязку", "s": 0.9, "e": 1.6}]}]
        bad = []
        for k in LY.TEMPLATES:
            try:
                p = {"phrases": ph, "song": "", "song_start": 0, "song_duration": 2.0, "format": "_preview", "cover": "",
                     "lyric": {**LY.TEMPLATES[k]["look"], "template": k, "intro": False}, "style": {}}
                f = Path(wd) / f"{k}.png"
                LY.render_lyric_frame(p, 1.0, f, wd)
                if not f.exists() or f.stat().st_size < 1000:
                    bad.append(k)
            except Exception as e:
                bad.append(f"{k} ({str(e)[:80]})")
        shutil.rmtree(wd, ignore_errors=True)
        if bad:
            raise RuntimeError("не малюються: " + ", ".join(bad))
        return f"усі {len(LY.TEMPLATES)} шаблонів малюються"

    def video():
        if not LIB:
            scan_library()
        s = next(iter(LIB.values()), None)
        wd = tempfile.mkdtemp(prefix="avt_sv_")
        p = E.new_project()
        p.update(kind="lyric", song=s["path"] if s else "", song_start=0, song_duration=2.0, clips=[], format="vertical",
                 draft=True, lyric={**lyric_look(), "intro": False}, style=default_style(),
                 phrases=[{"start": 0.2, "end": 1.8, "words": [{"text": "тест", "s": 0.2, "e": 1.0}]}])
        out = Path(wd) / "t.mp4"
        LY.render_lyric(p, out, wd, cache_dir=Path(wd) / "segs")
        d = E.media_duration(out)
        shutil.rmtree(wd, ignore_errors=True)
        if abs(d - 2.0) > 0.25:
            raise RuntimeError(f"довжина {d:.2f} с замість 2")
        return "відео зі звуком збирається" if s else "відео збирається (пісень немає — без звуку)"

    def space():
        iss = E.environment_check()
        if iss:
            raise RuntimeError(" ".join(iss))
        return "місця і пам'яті достатньо"

    def modules():
        """Короткі перевірки кожного модуля: налаштування, бібліотека, створення, черга, кошик."""
        import rqueue
        done = []
        set_setting("_selftest", 1)                                   # core: запис налаштувань під замком
        assert load_settings().get("_selftest") == 1, "налаштування не зберігаються"
        with SETTINGS_LOCK:
            st_ = load_settings()
            st_.pop("_selftest", None)
            _save_settings(st_)
        done.append("core")
        assert project_file("a/b.mp4").name == "b.avt.json", "файл проєкту"            # library
        done.append("library")
        pp = {"lyrics": "раз два три\nне йди не йди\nне йди не йди", "phrases": [], "song_start": 1, "song_duration": 10}
        assert chorus_line(pp) == "не йди не йди", "не знаходиться рядок приспіву"      # production
        assert edits_key(pp).startswith("1.00-10.00|"), "ключ виправлень"
        done.append("production")
        assert rqueue.night_time("03:15") > 0 and rqueue.night_time("abc") == 0, "нічний режим"          # rqueue
        done.append("rqueue")
        import qr as _QR
        assert len(_QR.qr_matrix("http://192.168.0.2:8765/m?k=test")) == 29, "QR-код для пульта"          # qr
        done.append("qr")
        assert isinstance(trash_list(), list), "кошик"                                             # extras
        done.append("extras")
        assert E.compare_timings([("a", 1.0)], [("a", 1.1)])["mean"] == 100, "порівняння часу"               # engine
        ph = [{"start": 0.2, "end": 1.0, "words": [{"text": "а", "s": 0.2, "e": 0.6, "line": 0}]}]
        assert E.apply_lrc(ph, "[00:03.00] а", 0, 8) == 1 and abs(ph[0]["start"] - 3.0) < 0.01, "LRC-час не застосовується"
        full = "\n".join(f"[00:{i * 3:02d}.00] {t}" for i, t in enumerate(("раз два три чотири", "ми ідемо додому разом", "небо синє наче море", "ми ідемо додому разом", "кінець нашої довгої пісні")))
        part = E.crop_lyrics(full, [{"text": w} for w in "ми ідемо додому разом кінець нашої довгої пісні".split()], 9, 6)
        assert [bool(x) for x in part.splitlines()] == [False, False, False, True, True], "з тексту пісні береться не та частина"
        lrc = "\n".join(f"[00:{i * 5:02d}.00] рядок номер {n}" for i, n in enumerate(("один", "два", "три", "чотири", "п'ять", "шість")))
        assert "чотири" not in E.lyrics_hint(lrc, 15, 10) and "два" in E.lyrics_hint(lrc, 15, 10), "підказка містить рядки самого шматка"
        # два однакові приспіви, у першому слово почуто з помилкою: другий не можна прикладати до першого
        cho = "хворі ми хворобою однією на щастя ще не вигадали від неї панацею".split()
        rec = [{"text": "що" if i == 6 else w, "s": i * 0.5, "e": i * 0.5 + 0.4} for i, w in enumerate(cho + cho)]
        al = E.align_lyrics(rec, E.parse_lyrics(" ".join(cho) + "\n" + " ".join(cho)), log=lambda *a: None)
        assert all(abs(x["s"] - i * 0.5) < 0.3 for i, x in enumerate(al)), "однакові приспіви плутаються"
        done.append("engine")
        return "усе гаразд: " + ", ".join(done)

    for n, f in (("Файли програми", versions), ("FFmpeg", ffmpeg), ("Шрифти", fonts), ("Місце і пам'ять", space),
                 ("Час слів", timing), ("Модулі", modules), ("Шаблони", templates), ("Збирання відео", video)):
        check(n, f)
    import importlib.util
    ta = importlib.util.find_spec("torchaudio") is not None
    res.append({"name": "Точне вирівнювання", "ok": True, "sec": 0,
                "msg": "можна вмикати (torchaudio є; модель ~1,2 ГБ скачається при першому використанні)" if ta
                else "недоступне: немає бібліотеки torchaudio — працює звичайне розпізнавання"})
    m = models_info()
    if "error" not in m:
        have = [k for k, v in m.items() if v]
        res.append({"name": "Моделі", "ok": bool(have), "sec": 0,
                    "msg": ("скачано: " + ", ".join(have)) if have else "ще не скачано — потрібен інтернет при першому розпізнаванні"})
    return res


# ============================================================ скільки пам'яті займає програма ==
def _procs():
    """{pid: (батько, назва)} усіх процесів."""
    out = {}
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes as W

        class PE(ctypes.Structure):
            _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("pid", W.DWORD), ("heap", ctypes.c_size_t),
                        ("mod", W.DWORD), ("threads", W.DWORD), ("ppid", W.DWORD), ("pri", W.LONG), ("flags", W.DWORD),
                        ("exe", W.WCHAR * 260)]
        k = ctypes.WinDLL("kernel32")
        k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PE)]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.CreateToolhelp32Snapshot(2, 0)
        e = PE()
        e.dwSize = ctypes.sizeof(PE)
        ok = k.Process32FirstW(h, ctypes.byref(e))
        while ok:
            out[e.pid] = (e.ppid, e.exe.lower())
            ok = k.Process32NextW(h, ctypes.byref(e))
        k.CloseHandle(h)
        return out
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                s = (d / "stat").read_text(errors="ignore")
                r = s.rsplit(")", 1)
                out[int(d.name)] = (int(r[1].split()[1]), r[0].split("(", 1)[1].lower())
            except (OSError, ValueError, IndexError):
                pass
    return out


def _proc_mb(pid):
    """Пам'ять процесу в МБ — власна, як у «Диспетчері завдань» (без спільної з іншими програмами)."""
    try:
        if os.name != "nt":
            pss = priv = 0
            for line in open(f"/proc/{pid}/smaps_rollup"):
                if line.startswith(("Private_Clean", "Private_Dirty")):
                    priv += int(line.split()[1])
            return priv / 1024
        import ctypes
        from ctypes import wintypes as W

        class PMC(ctypes.Structure):
            _fields_ = [("cb", W.DWORD), ("faults", W.DWORD)] + [(x, ctypes.c_size_t) for x in (
                "peak", "ws", "a", "b", "c", "d", "pf", "ppf", "private", "private_ws")] + [("shared", ctypes.c_ulonglong)]
        k = ctypes.WinDLL("kernel32")
        k.OpenProcess.restype = ctypes.c_void_p
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, W.DWORD]
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return 0.0
        try:
            m = PMC()
            for size, field in ((ctypes.sizeof(PMC), "private_ws"), (PMC.private_ws.offset, "ws")):
                m.cb = size                              # нові Windows кажуть точніше число, старі — загальне
                if k.K32GetProcessMemoryInfo(h, ctypes.byref(m), size) and getattr(m, field):
                    return getattr(m, field) / 2 ** 20
            return 0.0
        finally:
            k.CloseHandle(h)
    except Exception:
        return 0.0


def memory_info():
    P = _procs()
    kids = {}
    for pid, (pp, _) in P.items():
        kids.setdefault(pp, []).append(pid)

    def tree(root, stop=()):
        got, todo = [], [root]
        while todo:
            p = todo.pop()
            if p in got or p in stop or p not in P:
                continue
            got.append(p)
            todo += kids.get(p, [])
        return got
    me = os.getpid()
    worker = set(tree(WORKER.proc.pid)) if WORKER.alive() else set()
    ff = {p for p in tree(me) if "ffmpeg" in P[p][1] or "ffprobe" in P[p][1]} - worker
    engine = set(tree(me)) - worker - ff
    host = int(os.environ.get("AVT_HOST_PID") or 0)
    win = set(tree(host, stop=engine | worker | ff)) if host in P else set()
    if host and win:                                     # venv: python.exe — це запускач, а не вікно
        win -= {p for p in win if "python" in P[p][1]}
    s = lambda ps: round(sum(_proc_mb(p) for p in ps), 1)
    items = [{"name": "Вікно", "mb": s(win)}] if win else []
    items += [{"name": "Двигун", "mb": s(engine)}, {"name": "Розпізнавання", "mb": s(worker)}]
    if ff:
        items.append({"name": "Обробка відео", "mb": s(ff)})
    try:
        total = E.total_ram_gb() * 1024
    except Exception:
        total = 0
    return {"eco": eco(), "items": items, "total": round(total or 0), "free": round((E.free_ram_gb() or 0) * 1024)}


# ============================================================ оновлення з архіву ==
UPD_FILES = ("app.py", "core.py", "library.py", "production.py", "extras.py", "rqueue.py", "server.py", "desktop.py",
             "engine.py", "lyric.py", "styles.py", "laptop.py", "worker.py", "falign.py", "remote.py", "qr.py", "updates.py", "ui/index.html")
UPD_EXT = {".cs", ".dll", ".manifest", ".bat", ".py", ".html", ".ttf", ".otf", ".png", ".ico", ".txt", ".md", ".json", ".css", ".js"}
PREV_DIR = E.DATA_DIR / "попередня версія"


def upd_path_ok(rel):
    """Чи можна оновленню писати такий файл: лише всередині папки програми і лише знайомих видів."""
    rel = str(rel)
    return bool(rel) and ".." not in rel.split("/") and not rel.startswith("/") and "\\" not in rel and ":" not in rel \
        and Path(rel).suffix.lower() in UPD_EXT and rel.split("/")[0] not in ("runtime", "bin", "models")


def update_from_zip(path):
    """Ставить оновлення з архіву (як ті, що я надсилаю): перевіряє файли, зберігає поточну версію для відкату."""
    import zipfile
    z = zipfile.ZipFile(path)
    names = [n for n in z.namelist() if not n.endswith("/")]
    root = ""
    for n in names:
        if n.endswith("app.py") and n.count("/") <= 1:
            root = n[:-len("app.py")]
            break
    if not any(n[len(root):] in UPD_FILES for n in names if n.startswith(root)):
        raise ValueError("Це не архів оновлення Автомонтажу (немає app.py, engine.py…)")
    return install_files({n[len(root):]: z.read(n) for n in names if n.startswith(root) and upd_path_ok(n[len(root):])}, (), "Оновлення з архіву")


def _put(dst, data):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmpf = dst.with_name(dst.name + ".upd")
    tmpf.write_bytes(data)
    safe_replace(tmpf, dst)


def _host_new():
    """Змінилось саме вікно програми — збираємо новий exe (старий працює до повного закриття)."""
    if (E.APP_DIR / "Avtomontazh.exe").exists() and os.name == "nt":
        try:
            import build_app
            build_app.swap_host(E.APP_DIR)
            log("Avtomontazh.exe перезібрано — нове вікно буде після повного закриття програми.")
        except Exception as e:
            log(f"Avtomontazh.exe не перезібрався, працює попередній: {e}")


def install_files(files, remove=(), what="Оновлення"):
    """files: {шлях: вміст}. Спершу перевіряє, тоді зберігає поточні файли для відкату, тоді замінює. Не вийшло на
    півдорозі (файл тримає інша програма, скінчилось місце) — повертає все, як було."""
    import py_compile
    tmp = Path(tempfile.mkdtemp(prefix="avt_upd_"))
    try:
        for rel, data in files.items():                 # нові .py мають компілюватись — інакше не ставимо
            if rel.endswith(".py"):
                f = tmp / rel.replace("/", "_")
                f.write_bytes(data)
                try:
                    py_compile.compile(str(f), doraise=True)
                except py_compile.PyCompileError as e:
                    raise ValueError(f"У файлі {rel} помилка — оновлення не поставлено: {str(e)[-200:]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    total = len(files)
    files = {r: d for r, d in files.items() if not ((E.APP_DIR / r).is_file() and (E.APP_DIR / r).read_bytes() == d)}
    remove = [r for r in remove if upd_path_ok(r) and r not in files and (E.APP_DIR / r).is_file()]
    if not files and not remove:
        return {"ok": True, "count": 0, "files": []}
    shutil.rmtree(PREV_DIR, ignore_errors=True)
    PREV_DIR.mkdir(parents=True, exist_ok=True)
    fresh = [r for r in files if not (E.APP_DIR / r).exists()]
    for rel in [*files, *remove]:
        if rel not in fresh:
            (PREV_DIR / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(E.APP_DIR / rel, PREV_DIR / rel)
    if fresh:
        (PREV_DIR / "new_files.txt").write_text("\n".join(fresh) + "\n", encoding="utf-8")
    (PREV_DIR / "version.txt").write_text(APP_NAME, encoding="utf-8")
    flag = E.DATA_DIR / "after_update.txt"
    flag.write_text(APP_NAME, encoding="utf-8")       # ще до заміни: якщо нова версія не запуститься — app.py поверне стару
    try:
        for rel, data in files.items():
            _put(E.APP_DIR / rel, data)
        for rel in remove:
            (E.APP_DIR / rel).unlink(missing_ok=True)
    except Exception:
        log(f"{what}: не вдалось замінити файли — повертаю попередні.")
        flag.unlink(missing_ok=True)
        _put_back()
        shutil.rmtree(PREV_DIR, ignore_errors=True)
        raise
    if {"host/host.cs", "host/app.manifest"} & set(files):
        _host_new()
    log(f"{what}: замінено {len(files)} файлів із {total} (попередня версія {APP_NAME} збережена).")
    return {"ok": True, "count": len(files), "files": sorted(files)}


AFTER_UPDATE = {}


def check_after_update():
    """Перший запуск після оновлення: програма сама себе перевіряє; якщо щось зламалось — пропонує відкотити."""
    flag = E.DATA_DIR / "after_update.txt"
    if not flag.exists():
        return
    try:
        old = flag.read_text(encoding="utf-8").strip()
        time.sleep(4)                                    # поки прапорець на місці, невдалий запуск сам поверне попередню версію
        flag.unlink(missing_ok=True)
        items = selftest()
        bad = [i for i in items if not i["ok"]]
        AFTER_UPDATE.update(version=APP_NAME, old=old, ok=not bad, bad=bad, items=items)
        log(f"Самоперевірка після оновлення {old} → {APP_NAME}: " + ("усе працює" if not bad else
            "проблеми: " + "; ".join(f"{i['name']}: {i['msg']}" for i in bad)))
    except Exception as e:
        log(f"Самоперевірка після оновлення не вдалась: {e}")


def _put_back():
    n = 0
    for f in PREV_DIR.rglob("*"):
        rel = f.relative_to(PREV_DIR).as_posix()
        if f.is_file() and rel not in ("version.txt", "new_files.txt"):
            dst = E.APP_DIR / rel
            if not (dst.is_file() and dst.read_bytes() == f.read_bytes()):
                _put(dst, f.read_bytes())
            n += 1
    try:
        for rel in (PREV_DIR / "new_files.txt").read_text(encoding="utf-8").splitlines():
            if rel.strip():
                (E.APP_DIR / rel.strip()).unlink(missing_ok=True)
    except OSError:
        pass
    return n


def rollback_update():
    if not (PREV_DIR / "version.txt").exists():
        raise ValueError("Попередньої версії немає — відкочувати нічого")
    n = _put_back()
    ver = (PREV_DIR / "version.txt").read_text(encoding="utf-8").strip()
    host = (PREV_DIR / "host").is_dir()
    shutil.rmtree(PREV_DIR, ignore_errors=True)
    if host:
        _host_new()
    log(f"Відкочено до версії {ver}.")
    return {"ok": True, "count": n, "version": ver}


def restart_app():
    """Перезапуск: нова копія стартує через 2 с (сама закриє цю), а ця закривається."""
    if HOST["on"]:                                       # власне вікно саме перезапустить програму
        HOST["restart"] = True
        return
    exe = E.APP_DIR / "Avtomontazh.exe"
    if os.name == "nt":
        target = f'start "" "{exe}"' if exe.exists() else f'start "" "{sys.executable}" -X utf8 "{E.APP_DIR / "app.py"}"'
        subprocess.Popen(f'cmd /c timeout /t 2 /nobreak >nul & {target}', shell=True,
                         creationflags=0x00000008 | 0x00000200 | E.NO_WINDOW, cwd=str(E.APP_DIR))
    elif not os.environ.get("AVT_NO_RESTART"):
        subprocess.Popen(["sh", "-c", f'sleep 2; exec "{sys.executable}" "{E.APP_DIR / "app.py"}"'], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    from desktop import quit_now                        # вікно і трей живуть у desktop.py
    threading.Thread(target=lambda: (time.sleep(0.5), quit_now()), daemon=True).start()



# ============================================================ резервні копії ==
BACKUPS = E.DATA_DIR / "backups"


def make_backup():
    """Копія налаштувань і текстів пісень (zip). Тримаємо останні 6."""
    import zipfile
    BACKUPS.mkdir(parents=True, exist_ok=True)
    out = BACKUPS / f"копія {time.strftime('%Y-%m-%d %H-%M')}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        if SETTINGS_FILE.exists():
            z.write(SETTINGS_FILE, "settings.json")
        if UI_STATE_FILE.exists():
            z.write(UI_STATE_FILE, "ui_state.json")
        if SONG_DATA.exists():
            for f in SONG_DATA.glob("*.json"):
                if not f.name.endswith(".tmp.json"):
                    z.write(f, "songs/" + f.name)
    for old in sorted(BACKUPS.glob("*.zip"))[:-6]:
        old.unlink(missing_ok=True)
    return out


# ============================================================ перенесення на інший комп'ютер ==
MOVE_SKIP = {"songs_dir", "songs_dirs_extra", "winsize", "library_cache"}     # шляхи цього комп'ютера не переносимо


def export_all():
    """Усе своє одним архівом: налаштування, набори, тексти пісень (за назвою файлу), еталони."""
    import zipfile
    if not LIB:
        scan_library()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"Автомонтаж — перенесення {time.strftime('%Y-%m-%d')}.zip"
    songs = []
    for sid, s in LIB.items():
        d = song_data(sid)
        if d:
            songs.append({"file": Path(s["path"]).name, "size": Path(s["path"]).stat().st_size if Path(s["path"]).exists() else 0, "data": d})
    refs = []
    if REF_DIR.is_dir():
        for f in REF_DIR.glob("*.json"):
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
                refs.append({**r, "song_file": Path(r["song"]).name})
            except (OSError, ValueError):
                pass
    st = {k: v for k, v in load_settings().items() if k not in MOVE_SKIP}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("avtomontazh_move.json", json.dumps({"version": APP_VERSION, "made": time.time(), "settings": st, "ui_state": ui_state()["d"],
                                                       "songs": songs, "references": refs}, ensure_ascii=False))
    return {"ok": True, "path": str(out), "songs": len(songs), "references": len(refs)}


def import_all(path):
    """Перенесення з іншого комп'ютера: налаштування додаються, тексти пісень і еталони — до пісень з такими ж назвами."""
    import zipfile
    with zipfile.ZipFile(path) as z:
        if "avtomontazh_move.json" not in z.namelist():
            raise ValueError("Це не архів перенесення Автомонтажу")
        data = json.loads(z.read("avtomontazh_move.json").decode("utf-8"))
    make_backup()                                      # поточний стан — у резервну копію
    with SETTINGS_LOCK:
        cur = load_settings()
        for k, v in (data.get("settings") or {}).items():
            if k in MOVE_SKIP:
                continue
            if k == "presets" and isinstance(v, dict):
                cur["presets"] = {**(cur.get("presets") or {}), **v}
            else:
                cur[k] = v
        _save_settings(cur)
    if isinstance(data.get("ui_state"), dict):
        ui_state_put(data["ui_state"])
    if not LIB:
        scan_library()
    by_name = {}
    for sid, s in LIB.items():
        by_name.setdefault(Path(s["path"]).name.lower(), sid)
    n_s = n_r = 0
    miss = []
    for it in data.get("songs") or []:
        sid = by_name.get(str(it.get("file", "")).lower())
        if not sid:
            miss.append(it.get("file"))
            continue
        d = {k: v for k, v in (it.get("data") or {}).items() if k != "videos"}
        save_song_data(sid, **d)
        n_s += 1
    REF_DIR.mkdir(parents=True, exist_ok=True)
    for r in data.get("references") or []:
        sid = by_name.get(str(r.get("song_file", "")).lower())
        if not sid:
            continue
        r = {**r, "song": LIB[sid]["path"]}
        r.pop("song_file", None)
        (REF_DIR / f"{r['id']}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        n_r += 1
    return {"ok": True, "songs": n_s, "references": n_r, "missing": miss[:20], "missing_n": len(miss)}


def auto_backup():
    try:
        last = max((f.stat().st_mtime for f in BACKUPS.glob("*.zip")), default=0)
        if time.time() - last > 7 * 86400:
            make_backup()
    except Exception as e:
        log(f"Резервна копія не вдалась: {e}")


def list_backups():
    return [{"name": f.name, "time": f.stat().st_mtime, "size": f.stat().st_size}
            for f in sorted(BACKUPS.glob("*.zip"), reverse=True)] if BACKUPS.exists() else []


def restore_backup(name):
    import zipfile
    f = BACKUPS / Path(name).name
    if not f.exists():
        raise ValueError("Такої копії немає")
    try:                                               # спершу читаємо копію цілком: make_backup() видаляє найстарішу — а це може бути саме вона
        with zipfile.ZipFile(f) as z:
            data = {n: z.read(n) for n in z.namelist()}
        json.loads(data.get("settings.json", b"{}").decode("utf-8"))
    except (zipfile.BadZipFile, ValueError, OSError):
        raise ValueError("Ця копія пошкоджена — вибери іншу")
    make_backup()                                      # поточний стан зберігаємо — щоб можна було повернутись
    if True:
        for n in data:
            if n == "settings.json":
                with SETTINGS_LOCK:
                    _save_settings(json.loads(data[n].decode("utf-8")))
            elif n == "ui_state.json":
                try:
                    ui_state_put(json.loads(data[n].decode("utf-8")).get("d") or {})
                except (ValueError, AttributeError):
                    pass
            elif n.startswith("songs/") and n.endswith(".json"):
                SONG_DATA.mkdir(parents=True, exist_ok=True)
                with SONG_LOCK:
                    write_safely(SONG_DATA / Path(n).name, data[n].decode("utf-8"))


def set_autostart(req):
    """Н105: запуск «Автомонтажу» разом з Windows (у трей, без вікна, якщо так налаштовано закриття)."""
    on = bool(req.get("on"))
    if os.name != "nt":
        if "on" in req:
            raise ValueError("Автозапуск працює лише у Windows")
        return {"ok": True, "on": False, "supported": False}
    import winreg
    key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    if "on" not in req:                                # лише дізнатися стан
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                winreg.QueryValueEx(k, "Avtomontazh")
            return {"ok": True, "on": True, "supported": True}
        except OSError:
            return {"ok": True, "on": False, "supported": True}
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    exe = pyw if pyw.exists() else exe
    app = Path(__file__).resolve().with_name("app.py")
    cmd = f'"{exe}" "{app}" --tray'
    own = app.with_name("Avtomontazh.exe")
    if HOST["on"] and own.exists():
        cmd = f'"{own}" --tray'
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "Avtomontazh", 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(k, "Avtomontazh")
            except FileNotFoundError:
                pass
    set_setting("autostart", on)
    return {"ok": True, "on": on, "supported": True}


# ================================================== прибирання тимчасових папок ==
_TMP_RE = re.compile(r"^avt_(?:(?:lp|th|frame|prev|lv|live|ov|st|sv|exv|exq|cov|upd|year)_[a-z0-9_]{8}|ex_\d+|[a-z0-9_]{8})$")


def clean_temp(hours=24):
    """Робочі папки програми в тимчасовій теці системи, старші за добу. Раніше після кожного кадру-прикладу лишалась
    копія шрифтів. Чіпаємо лише папки з нашими іменами. Повертає (скільки, байтів)."""
    n = size = 0
    try:
        L = [d for d in os.scandir(tempfile.gettempdir()) if _TMP_RE.match(d.name)]
    except OSError:
        return 0, 0
    old = time.time() - hours * 3600
    for d in L:
        try:
            if not d.is_dir(follow_symlinks=False) or d.stat().st_mtime > old:
                continue
            size += sum(f.stat().st_size for f in Path(d.path).rglob("*") if f.is_file())
            shutil.rmtree(d.path, ignore_errors=True)
            n += 1
            time.sleep(0.01)                               # тихенько, щоб не заважати роботі
        except OSError:
            pass
    if n:
        log(f"Прибрано тимчасових папок: {n}, {size / 1048576:.0f} МБ")
    return n, size


def warm_songs():
    """Поки програма нічим не зайнята — по одній готує пісні з папки, щоб перше відкриття було миттєвим."""
    n = 0
    for s in list(LIB.values()):
        for _ in range(600):                               # монтаж чи розпізнавання — важливіше: чекаємо
            if not JOB.get("busy"):
                break
            time.sleep(3)
        if s.get("bad") or not s.get("path"):
            continue
        try:
            if E.song_ready(s["path"]):
                n += 1
                time.sleep(1.0)
        except Exception:
            pass
    if n:
        log(f"Підготовлено пісень наперед: {n}")
