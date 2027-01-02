# -*- coding: utf-8 -*-
"""Автомонтаж — Локальний веб-сервер: усі запити від вікна програми."""
from core import *
from library import *
from production import *
from core import _save_settings
from extras import *
from rqueue import *
from updates import updates_state, updates_action, work_left

MODULE_VERSION = "121"


def _desk():
    """Вікно і трей — у desktop.py (він імпортує цей модуль, тому беремо його лише під час запиту)."""
    import desktop
    return desktop


# ============================================================== server ==
PEAK_CACHE = {}


class QuietServer(ThreadingHTTPServer):
    """Вікно закрилось чи перезавантажилось посеред запиту — це не помилка, не засмічуємо журнал."""
    daemon_threads = True
    # у Windows «повторне використання адреси» дозволило б двом програмам сісти на один порт — там воно вимкнене
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            import socket
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        import sys as _s
        e = _s.exc_info()[1]
        if isinstance(e, (ConnectionError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 25                    # з'єднання, що зависло без діла, закривається саме

    def log_message(self, fmt, *args):
        pass

    def send_json(self, obj, code=200, ascii_only=False):
        body = json.dumps(obj, ensure_ascii=ascii_only).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        return json.loads(self._body or b"{}")

    def foreign(self):
        """Захист: програма відповідає лише собі. Запити з чужих сайтів (інший Origin) і з підставною
        адресою (Host не 127.0.0.1/localhost) відхиляються — сторінка в браузері не зможе керувати програмою."""
        port = self.server.server_address[1]
        ok = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = (self.headers.get("Host") or "").strip().lower()
        origin = (self.headers.get("Origin") or "").strip().lower()
        if host and host not in ok:
            return True
        if origin and origin != "null" and origin not in {"http://" + h for h in ok}:
            return True
        if origin == "null" and self.command == "POST":
            return True
        return False

    def do_GET(self):
        u = urlparse(self.path)
        if self.foreign():
            return self.send_error(403)
        try:
            if u.path in ("/", "/index.html"):
                return self.send_page()
            if u.path.startswith("/ui/"):
                f = (UI_DIR / unquote(u.path[4:])).resolve()
                if UI_DIR.resolve() in f.parents and f.is_file():
                    return self.send_static(f)
            if u.path.startswith("/font/"):                # шрифти програми — для стилю «Сюрреалізм»
                f = E.FONTS_DIR / Path(unquote(u.path[6:])).name
                if f.is_file() and f.suffix.lower() in (".ttf", ".otf"):
                    return self.send_static(f)
            if u.path.startswith("/media/"):
                fid = u.path.split("/")[2]
                if fid in FILES:
                    return self.send_media(Path(FILES[fid]["path"]))
            if u.path == "/api/status":
                with LOCK:
                    j = dict(JOB)
                j["elapsed"] = time.time() - j["started"] if j["started"] else 0
                j["eta"] = job_eta(j)
                j["worker"] = WORKER.state
                return self.send_json(j)
            if u.path == "/api/config":
                return self.send_json({"fonts": E.custom_fonts() + SYSTEM_FONTS, "langs": LANGS,
                                       "presets8d": [(k, v["name"]) for k, v in E.EIGHT_D_PRESETS.items()],
                                       "animations": E.ANIMATIONS, "style": default_style(),
                                       "factory_style": E.DEFAULT_STYLE,
                                       "out_dir": str(OUT_DIR)})
            if u.path == "/api/library":
                return self.send_json(scan_library())
            if u.path == "/api/batch/library":
                return self.send_json(batch_library())
            if u.path == "/api/library/sig":
                return self.send_json({"sig": library_sig()})
            if u.path.startswith("/api/song/"):
                return self.send_json(song_details(u.path.split("/")[3]))
            if u.path == "/api/queue":
                return self.send_json(queue_state())
            if u.path == "/api/storage":
                return self.send_json(storage_info())
            if u.path == "/api/fonts":
                return self.send_json({"fonts": sorted({E.font_family(f) for f in E.FONTS_DIR.iterdir()
                                                        if f.suffix.lower() in (".ttf", ".otf")} - {None})
                                       if E.FONTS_DIR.is_dir() else []})
            if u.path == "/api/outputs":
                return self.send_json({"dir": str(OUT_DIR), "items": list_outputs()})
            if u.path == "/api/lyric_config":
                return self.send_json({"look": lyric_look(), "factory": LY.LYRIC_DEFAULTS,
                                       "themes": LY.THEMES, "formats": {k: v[2] for k, v in LY.LYRIC_FORMATS.items() if not k.startswith("_")},
                                       "templates": {k: {"name": v["name"], "desc": v["desc"], "look": v["look"], "mood": (["нові"] if k in LY.TEMPLATE_NEW else []) + LY.TEMPLATE_MOODS.get(k, [])}
                                                     for k, v in LY.TEMPLATES.items()},
                                       "songs_dir": str(songs_dir()), "out_dir": str(OUT_DIR),
                                       "ui": load_settings().get("ui", {}), "warnings": FILE_WARNINGS + E.environment_check(),
                                       "resume": {"name": RESUME.get("name"), "time": RESUME.get("time")} if RESUME else None,
                                       "can_rollback": (PREV_DIR / "version.txt").exists(),
                                       "after_update": AFTER_UPDATE or None,
                                       "version": APP_NAME, "build": APP_VERSION,
                                       "vq": E.vq_clean(load_settings().get("vq")),
                                       "vq_opts": {"q": {k: {"name": v["name"], "hint": v["hint"], "crf": v["crf"], "preset": v["preset"], "ab": v["ab"]} for k, v in E.VQ.items()},
                                                   "res": E.VRES_NAMES, "fps": list(E.VFPS)}})
            if u.path == "/api/updates":
                return self.send_json(updates_state())
            if u.path == "/api/ping":
                LAST_PING[0] = time.time()
                _desk().on_window_alive()
                return self.send_json({"ok": True, "app": "avtomontazh", "version": APP_VERSION,
                                       "pid": os.getpid()})
            self.send_error(404)
        except (ConnectionError, BrokenPipeError):
            pass
        except Exception as e:                       # будь-яка помилка — зрозуміла відповідь, а не обірване з'єднання
            log(traceback.format_exc())
            try:
                self.send_json({"error": str(e) or "Помилка"}, 400)
            except Exception:
                pass

    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        self._body = b""
        if u.path != "/api/upload":                 # завжди дочитуємо тіло запиту
            self._body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.foreign():
            if u.path == "/api/upload":
                self.close_connection = True
            return self.send_error(403)
        try:
            if u.path == "/api/upload":
                n = int(self.headers.get("Content-Length") or 0)
                info = handle_upload(q.get("kind", ["video"])[0], q.get("name", ["file"])[0], self.rfile, n)
                return self.send_json(info)
            if u.path == "/api/best_start":
                req = self.read_json()
                s = FILES[req["song"]]
                r = E.best_range(s["path"], float(req["length"]), req.get("lyrics") or song_data(req["song"]).get("lyrics") or "", s.get("duration") or 0,
                                 lead=float(load_settings().get("lead_in", 1.0)))
                return self.send_json({"start": r[0], "end": r[1]})
            if u.path == "/api/line_range":                # край шматка — на межу рядка, якщо в тексті є час
                req = self.read_json()
                s = FILES[req["song"]]
                r = E.line_range(req.get("lyrics") or "", req["range"][0], req["range"][1], s.get("duration") or 0, chorus=bool(req.get("chorus")))
                return self.send_json({"range": r})
            if u.path == "/api/reference":
                r = self.read_json()
                if r.get("pid"):
                    return self.send_json(save_reference(r["pid"]))
                if r.get("delete"):
                    (REF_DIR / f"{re.sub(r'[^0-9a-f]', '', r['delete'])}.json").unlink(missing_ok=True)
                return self.send_json({"refs": list_references(), "history": load_settings().get("accuracy") or []})
            if u.path == "/api/accuracy":
                return self.send_json({"ok": start_job("accuracy", run_accuracy, self.read_json())})
            if u.path == "/api/move":                      # перенесення на інший комп'ютер
                r = self.read_json()
                if r.get("export"):
                    return self.send_json(export_all())
                path = r.get("path") or pick_file("zip")
                if not path:
                    return self.send_json({"ok": False})
                return self.send_json(import_all(path))
            if u.path == "/api/report":
                return self.send_json(weekly_report(int(self.read_json().get("days") or 7)))
            if u.path == "/api/presep":
                presep(self.read_json())
                return self.send_json(PRESEP)
            if u.path == "/api/models":
                return self.send_json({"models": models_info()})
            if u.path == "/api/lyric_preview_video":
                return self.send_json({"url": lyric_preview_video(self.read_json())})
            if u.path == "/api/overlay":
                req = self.read_json()
                if req.get("pid") not in PROJECTS:
                    raise ValueError("Ролик уже недоступний для редагування")
                return self.send_json({"ok": start_job("overlay", run_overlay, req)})
            if u.path == "/api/selftest":
                with LOCK:
                    if JOB["busy"]:
                        raise ValueError("Зачекай, поки програма доробить ролик")
                return self.send_json({"items": selftest()})
            if u.path == "/api/updates":
                return self.send_json(updates_action(self.read_json()))
            if u.path == "/api/update":
                r = self.read_json()
                if work_left():
                    raise ValueError("Зачекай: " + work_left())
                if r.get("rollback"):
                    out = rollback_update()
                else:
                    path = r.get("path") or pick_file("zip")
                    if not path:
                        return self.send_json({"ok": False})
                    out = update_from_zip(path)
                if r.get("restart", True):
                    queue_save(restart=True)
                    restart_app()
                return self.send_json(out)
            if u.path == "/api/marks":                    # мітки куплет / приспів на шкалі
                r = self.read_json()
                p = PROJECTS.get(r.get("pid"))
                if not p:
                    raise ValueError("Ролик уже недоступний для редагування")
                p["marks"] = [{"t": round(float(m["t"]), 2), "name": str(m.get("name", ""))[:30]} for m in (r.get("marks") or [])][:40]
                save_project(p)
                return self.send_json({"ok": True, "marks": p["marks"]})
            if u.path == "/api/line":
                req = self.read_json()
                if req.get("pid") not in PROJECTS:
                    raise ValueError("Ролик уже недоступний для редагування")
                return self.send_json({"ok": start_job("line", run_line, req)})
            if u.path == "/api/trash":
                r = self.read_json()
                if r.get("path"):
                    return self.send_json(trash_video(r["path"]))
                if r.get("restore"):
                    trash_restore(r["restore"])
                if r.get("empty"):
                    trash_purge(True)
                return self.send_json({"items": trash_list(), "days": TRASH_DAYS})
            if u.path == "/api/lyrics_auto":                # текст з інтернету сам, щойно відкрили пісню
                r = self.read_json()
                try:
                    return self.send_json(lyrics_auto(r["song"], bool(r.get("force"))))
                except ValueError as e:
                    return self.send_json({"found": False, "error": str(e)})
            if u.path == "/api/lines_in":                   # які рядки звучать у вибраному шматку
                r = self.read_json()
                so = LIB.get(r.get("song")) or {}
                return self.send_json(E.lines_in(r.get("lyrics") or "", r["range"][0], r["range"][1] - r["range"][0], so.get("duration") or 0))
            if u.path == "/api/lyrics_search":
                return self.send_json(lyrics_search(self.read_json()["song"]))
            if u.path == "/api/resume":
                r = self.read_json()
                if not RESUME:
                    return self.send_json({"ok": False})
                if r.get("go"):
                    req = RESUME["req"]
                    RESUME.clear()
                    return self.send_json({"ok": start_job("lyric", run_lyric, req)})
                RESUME.clear()
                forget_job()
                return self.send_json({"ok": True})
            if u.path == "/api/best_starts":               # кілька найкращих шматків (приспів, куплет…)
                req = self.read_json()
                s = FILES[req["song"]]
                ln = float(req["length"])
                st = E.best_segments(s["path"], ln, int(req.get("count", 3)))
                txt, D = req.get("lyrics") or song_data(req["song"]).get("lyrics") or "", s.get("duration") or 0
                rs = []
                for x in st:
                    r = E.line_range(txt, x, x + ln, D) or [x, min(D or x + ln, x + ln)]
                    if all(abs(r[0] - o[0]) > 2 for o in rs):
                        rs.append(r)
                return self.send_json({"starts": st, "ranges": rs})
            if u.path == "/api/recheck":                   # «Друга думка» для сумнівних слів
                req = self.read_json()
                if req.get("pid") not in PROJECTS:
                    raise ValueError("Ролик уже недоступний для редагування")
                return self.send_json({"ok": start_job("recheck", run_recheck, req)})
            if u.path == "/api/qc":                        # перевірка готового ролика
                req = self.read_json()
                p = PROJECTS.get(req.get("pid"))
                return self.send_json({"qc": (p or {}).get("qc")})
            if u.path == "/api/learn":                     # навчання на правках часу слів
                req = self.read_json()
                with SETTINGS_LOCK:
                    s = load_settings()
                    if "on" in req:
                        s["learn_on"] = bool(req["on"])
                    if req.get("reset"):
                        s.update(learn_bias=0.0, learn_lead=0.0, learn_lines=[], learn_recent=[], learn_projects=0)
                    if "on" in req or req.get("reset"):
                        _save_settings(s)
                return self.send_json(learn_state())
            if u.path == "/api/year_video":                # ролик-підсумок року
                return self.send_json({"ok": start_job("year", run_year_video, self.read_json())})
            if u.path == "/api/song_mood":                 # «Здивуй мене»: настрій шматка пісні
                req = self.read_json()
                s = FILES[req["song"]]
                a, b = [float(x) for x in (req.get("range") or [0, 45])]
                return self.send_json(E.song_mood(s["path"], a, b, req.get("lyrics") or ""))
            if u.path == "/api/beat_snap":                 # початок і кінець шматка — на удари пісні
                req = self.read_json()
                s = FILES[req["song"]]
                a, b = [float(x) for x in req["range"]]
                beats = E.beat_grid(s["path"], a, b)
                if len(beats) < 4:
                    raise ValueError("Не вдалось знайти ритм у цьому шматку")
                na = min(beats, key=lambda t: abs(t - a))
                period = (beats[-1] - beats[0]) / (len(beats) - 1)
                bars = max(1, round((b - na) / (period * 4)))    # ціла кількість тактів по 4 удари
                nb = min(float(s.get("duration") or b + 10), na + bars * period * 4)
                return self.send_json({"range": [round(max(0.0, na), 2), round(nb, 2)], "bpm": round(60 / period)})
            if u.path == "/api/cover_colors":
                req = self.read_json()
                src = req.get("image")
                if not src:
                    sid = req["song"]
                    src = extract_cover(LIB[sid]["path"], sid) if sid in LIB else None
                if not src:
                    raise ValueError("У цієї пісні немає обкладинки")
                d, l = E.cover_colors(src)
                return self.send_json({"dark": d, "light": l})
            if u.path == "/api/queue/add_all":
                return self.send_json(queue_add_all(self.read_json()))
            if u.path == "/api/queue/night":
                r = self.read_json()
                if r.get("abort_shutdown"):
                    QUEUE["shutdown_at"] = 0
                    if os.name == "nt":
                        subprocess.run(["shutdown", "/a"], creationflags=E.NO_WINDOW)
                    return self.send_json(queue_state())
                QUEUE["shutdown"] = bool(r.get("shutdown"))
                QUEUE["start_at"] = night_time(r.get("start_at") or "")
                queue_save()
                ensure_queue_runner()
                return self.send_json(queue_state())
            if u.path == "/api/winsize":
                r = self.read_json()
                set_setting("winsize", [max(800, min(3000, int(r["w"]))), max(600, min(2000, int(r["h"])))])
                return self.send_json({"ok": True})
            if u.path == "/api/bg_info":                   # мініатюри фонів для вибору й порядку
                return self.send_json({"items": bg_info(self.read_json().get("paths") or [])})
            if u.path == "/api/presets/export":
                pres = load_settings().get("presets") or {}
                if not pres:
                    raise ValueError("Ще немає збережених наборів")
                out = OUT_DIR / "Набори оформлення Автомонтаж.json"
                OUT_DIR.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps({"avtomontazh_presets": 1, "presets": pres}, ensure_ascii=False, indent=1), encoding="utf-8")
                return self.send_json({"ok": True, "path": str(out), "count": len(pres)})
            if u.path == "/api/presets/import":
                r = self.read_json()
                path = r.get("path") or pick_file("json")
                if not path:
                    return self.send_json({"ok": False})
                data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
                got = data.get("presets") if isinstance(data, dict) else None
                if not isinstance(got, dict):
                    raise ValueError("Це не файл наборів Автомонтажу")
                pres = load_settings().get("presets") or {}
                known = set(LY.LYRIC_DEFAULTS)
                for name, look in got.items():
                    if isinstance(look, dict):
                        pres[str(name)[:40]] = {k: v for k, v in look.items() if k in known}
                set_setting("presets", pres)
                return self.send_json({"ok": True, "count": len(got), "presets": sorted(pres)})
            if u.path == "/api/make":
                ok = start_job("make", run_make, self.read_json())
                return self.send_json({"ok": ok})
            if u.path == "/api/batch":
                ok = start_job("batch", run_batch, self.read_json())
                return self.send_json({"ok": ok})
            if u.path == "/api/rerender":
                if self.read_json().get("pid") not in PROJECTS:
                    return self.send_json({"error": "Цей ролик уже недоступний для редагування"}, 400)
                ok = start_job("rerender", run_rerender, self.read_json())
                return self.send_json({"ok": ok})
            if u.path == "/api/versions":                 # історія версій ролика
                r = self.read_json()
                return self.send_json(ver_edit(r) if r.get("id") else ver_list(r.get("pid")))
            if u.path == "/api/versions/restore":
                return self.send_json({"ok": start_job("rerender", run_ver_restore, self.read_json())})
            if u.path == "/api/versions/space":
                return self.send_json(ver_space(bool(self.read_json().get("clear"))))
            if u.path == "/api/learn_skip":               # слова розставлено на слух — на цьому ролику не вчимось
                q = PROJECTS.get(self.read_json().get("pid"))
                if q:
                    q["auto_shown"] = None
                return self.send_json({"ok": True})
            if u.path == "/api/bye":                      # вікно закривається (хрестик)
                TRAY["bye"] = time.time()
                return self.send_json({"ok": True})
            if u.path == "/api/show":                     # «Відкрити» зі значка в треї
                threading.Thread(target=_desk().show_window, daemon=True).start()
                return self.send_json({"ok": True})
            if u.path == "/api/tray/action":
                action = self.read_json().get("action")
                nav = {"songs": "secSongs", "batch": "secQueue", "ready": "secReady", "settings": "secSettings"}
                if action in nav:
                    TRAY["navigate"] = nav[action]
                    threading.Thread(target=_desk().show_window, daemon=True).start()
                elif action in ("pause", "resume"):
                    queue_pause(action == "pause")
                elif action == "folder":
                    OUT_DIR.mkdir(parents=True, exist_ok=True)
                    if os.name == "nt":
                        os.startfile(str(OUT_DIR))
                else:
                    raise ValueError("Невідома дія меню")
                return self.send_json({"ok": True})
            if u.path == "/api/tray":                     # значок у треї питає, чи щось показати
                msg, TRAY["balloon"] = TRAY["balloon"], ""
                with LOCK:
                    busy = JOB["busy"]
                return self.send_json({"ok": True, "balloon": msg, "busy": busy, "hidden": TRAY["hidden"],
                                       "quit": TRAY.get("quitting", False)}, ascii_only=True)
            if u.path == "/api/ui_state":                 # вікно щось запам'ятало — тримаємо копію у файлі
                ui_state_put(self.read_json().get("d") or {})
                return self.send_json({"ok": True})
            if u.path == "/api/host":                     # власне вікно програми чекає на вказівки
                return self.send_json(host_poll(self.read_json()), ascii_only=True)
            if u.path == "/api/host/state":               # вікно щойно відкрили чи закрили
                HOST["window"], HOST["seen"] = bool(self.read_json().get("window")), time.time()
                return self.send_json({"ok": True})
            if u.path == "/api/host/answer":              # що вибрали в діалозі Windows
                r = self.read_json()
                HOST["answers"][int(r.get("id") or 0)] = r.get("path") or ""
                return self.send_json({"ok": True})
            if u.path == "/api/smooth":                   # плавність гортання на цьому комп'ютері (лише для себе, у теці даних)
                (E.DATA_DIR / "smooth.json").write_text(json.dumps({"version": APP_VERSION, "t": time.time(), **self.read_json()}), encoding="utf-8")
                return self.send_json({"ok": True})
            if u.path == "/api/memory":                   # скільки пам'яті займає програма; ощадливий режим
                r = self.read_json()
                if "eco" in r:
                    set_setting("eco", bool(r["eco"]))
                    if not r["eco"]:
                        WORKER.wake()
                return self.send_json(memory_info())
            if u.path == "/api/quit":
                self.send_json({"ok": True})
                threading.Thread(target=_desk().quit_now, daemon=True).start()
                return
            if u.path == "/api/prepare":
                q = self.read_json().get("quality", "fast")
                if eco() and not WORKER.alive():          # ощадливий режим: моделі — лише коли почнеться ролик
                    WORKER.last_quality = q
                else:
                    WORKER.prepare(q)
                return self.send_json({"ok": True})
            if u.path == "/api/cancel":
                cancel_job()
                return self.send_json({"ok": True})
            if u.path == "/api/frame":
                if self.read_json().get("pid") not in PROJECTS:
                    return self.send_json({"error": "Цей ролик уже недоступний для редагування"}, 400)
                return self.send_json({"url": make_frame(self.read_json())})
            if u.path == "/api/scene":
                r = self.read_json()
                if r.get("pid") not in PROJECTS:
                    return self.send_json({"error": "Цей ролик уже недоступний для редагування"}, 400)
                return self.send_json(make_scene(r))
            if u.path == "/api/library/dir":
                req = self.read_json()
                path = pick_folder() if req.get("pick") else req.get("path")
                if path:
                    if not Path(path).is_dir():
                        return self.send_json({"error": "Такої папки немає"}, 400)
                    set_setting("songs_dir", str(Path(path)))
                return self.send_json({"ok": bool(path), **scan_library()})
            if u.path.startswith("/api/song/"):
                sid = u.path.split("/")[3]
                req = self.read_json()
                keep = {k: req[k] for k in ("lyrics", "range") if k in req}
                if "lyrics" in keep:                       # прибрав текст сам — більше не підставляємо; виправив чи вставив — це вже твій текст
                    keep["lyrics_off"] = not keep["lyrics"].strip()
                    keep["lyrics_src"] = req.get("lyrics_src") or None
                return self.send_json({"ok": True, "data": save_song_data(sid, **keep)})
            if u.path == "/api/lyric_look":
                req = self.read_json()
                look = {} if req.get("reset") else {k: v for k, v in (req.get("look") or {}).items()
                                                     if k in LY.LYRIC_DEFAULTS or k == "format"}
                if not req.get("reset"):
                    old = load_settings().get("lyric") or {}
                    t = look.get("template")
                    if t and t in LY.TEMPLATES and t != old.get("template", "star"):
                        # новий шаблон — беремо його налаштування (тему, ефекти), напис і формат лишаємо свої
                        look = {**LY.TEMPLATES[t]["look"], **{k: v for k, v in look.items() if k != "theme"}}
                        look = {**{k: v for k, v in old.items() if k in ("logo_text", "logo_speed", "format", "size", "logo_img",
                                                                         "logo_pos", "logo_op", "logo_size", "grade", "bg_media", "bg_dim", "bg_list", "bg_every", "bg_trans",
                                                                         "particles", "text_auto")},
                                **look, "template": t}
                    else:
                        look = {**old, **look}
                set_setting("lyric", look)
                return self.send_json({"ok": True, "look": lyric_look()})
            if u.path == "/api/remote":                      # Н30: телефон як пульт
                import remote as RM
                r = self.read_json()
                if "on" in r:
                    set_setting("remote_on", bool(r["on"]))
                    if r["on"]:
                        RM.start_remote()
                    else:
                        RM.stop_remote()
                if r.get("new_key"):
                    RM.stop_remote()
                    RM.remote_token(new=True)
                    if load_settings().get("remote_on"):
                        RM.start_remote()
                url = RM.remote_url()
                import qr as QR
                return self.send_json({"on": bool(url), "url": url, "qr": QR.qr_svg(url, 5) if url else ""})
            if u.path == "/api/ui":
                set_setting("ui", {**(load_settings().get("ui") or {}), **self.read_json()})
                return self.send_json({"ok": True})
            if u.path == "/api/project/variant":             # Н94: ще версія в іншому шаблоні
                return self.send_json({"ok": start_job("lyric", run_variant, self.read_json())})
            if u.path == "/api/song_peaks":                  # детальна хвиля вибраного шматка (для збільшеного вигляду)
                r = self.read_json()
                so = LIB.get(r.get("song"))
                if not so:                                   # пісню вже закрили чи список оновився — просто порожньо
                    return self.send_json({"a": 0, "b": 0, "peaks": []})
                a0, b0 = max(0.0, float(r.get("a") or 0)), float(r.get("b") or 0)
                n = max(50, min(2000, int(r.get("n") or 800)))
                key = (so["path"], round(a0, 2), round(b0, 2), n)
                if key not in PEAK_CACHE:
                    if len(PEAK_CACHE) > 40:
                        PEAK_CACHE.clear()
                    PEAK_CACHE[key] = E.range_peaks(so["path"], a0, b0, n)
                return self.send_json({"a": a0, "b": b0, "peaks": PEAK_CACHE[key]})
            if u.path == "/api/project/prev":                # Н100: порівняти з попередньою версією
                return self.send_json(prev_video(self.read_json().get("pid")))
            if u.path == "/api/project/cover":               # Н101: свій кадр для обкладинки
                return self.send_json(set_cover(self.read_json()))
            if u.path == "/api/project/phone":               # Н104: у рамці телефона
                return self.send_json(make_phone(self.read_json()))
            if u.path == "/api/autostart":                    # Н105: запуск разом з Windows
                return self.send_json(set_autostart(self.read_json()))
            if u.path == "/api/project/gif":                 # Н96: GIF-прев'ю
                return self.send_json(make_gif(self.read_json()))
            if u.path == "/api/project/look":                # Н91: взяти оформлення з готового ролика
                rq = self.read_json()
                pf = project_file(rq.get("path", ""))
                if not pf.exists():
                    raise ValueError("У цього ролика немає файлу проєкту — оформлення не взяти")
                lk = json.loads(pf.read_text(encoding="utf-8")).get("lyric") or {}
                look = {k: v for k, v in lk.items() if (k in LY.LYRIC_DEFAULTS or k == "format") and not k.startswith("_")}
                if not look:
                    raise ValueError("Це не лірик-відео — оформлення не взяти")
                if rq.get("peek"):                          # лише подивитись (редактор), налаштування нових роликів не чіпаємо
                    return self.send_json({"ok": True, "look": look})
                set_setting("lyric", look)
                return self.send_json({"ok": True, "look": lyric_look()})
            if u.path == "/api/project/undo":                # Н82: повернути попередню версію
                return self.send_json({"ok": True, "item": undo_rerender(self.read_json().get("pid"))})
            if u.path == "/api/outputs/status":
                r = self.read_json()
                return self.send_json(set_output_status(r.get("paths"), r.get("state")))
            if u.path == "/api/outputs/review":
                r = self.read_json()
                if r.get("confirm") is True:
                    return self.send_json(review_output(r.get("path", "")))
                return self.send_json({"ok": True, "review_state": output_review_state(r.get("path", ""))})
            if u.path == "/api/outputs/bulk":                # Н66/Н67: кілька роликів разом
                r = self.read_json()
                paths = [x for x in (r.get("paths") or []) if isinstance(x, str)]
                if r.get("action") == "trash":
                    done, errs = 0, []
                    for pth in paths:
                        try:
                            trash_video(pth)
                            done += 1
                        except Exception as e:
                            errs.append(f"{Path(pth).name}: {e}")
                    return self.send_json({"ok": True, "n": done, "errors": errs})
                if r.get("action") == "note":                 # Н75: нотатка до ролика
                    return self.send_json(set_note(paths[0] if paths else "", r.get("note", "")))
                if r.get("action") == "csv":                  # Н76: список роликів у таблицю
                    return self.send_json(outputs_csv())
                if r.get("action") in ("publish", "unpublish"):
                    return self.send_json(set_published(paths, r["action"] == "publish"))
                return self.send_json({"error": "Невідома дія"}, 400)
            if u.path == "/api/pick_file":
                path = pick_file(self.read_json().get("kind") or "media")
                return self.send_json({"ok": bool(path), "path": path or ""})
            if u.path == "/api/backup":
                r = self.read_json()
                if r.get("restore"):
                    restore_backup(r["restore"])
                else:
                    make_backup()
                return self.send_json({"ok": True, "items": list_backups()})
            if u.path == "/api/presets":
                r = self.read_json()
                pres = load_settings().get("presets") or {}
                if r.get("save"):
                    pres[r["save"].strip()[:40]] = {k: v for k, v in lyric_look().items() if not k.startswith("_")}
                elif r.get("delete"):
                    pres.pop(r["delete"], None)
                elif r.get("rename"):                                       # Н81
                    new = str(r.get("to") or "").strip()[:40]
                    if not new or r["rename"] not in pres:
                        raise ValueError("Вкажи нову назву")
                    if new in pres and new != r["rename"]:
                        raise ValueError(f"Набір «{new}» уже є")
                    pres = {(new if k == r["rename"] else k): v for k, v in pres.items()}
                elif r.get("duplicate"):
                    if r["duplicate"] not in pres:
                        raise ValueError("Такого набору немає")
                    base, n = r["duplicate"][:32] + " (копія)", 2
                    new = base
                    while new in pres:
                        new = f"{base} {n}"
                        n += 1
                    pres[new] = json.loads(json.dumps(pres[r["duplicate"]]))
                elif r.get("apply"):
                    if r["apply"] not in pres:
                        raise ValueError("Такого набору немає")
                    set_setting("lyric", pres[r["apply"]])
                set_setting("presets", pres)
                return self.send_json({"ok": True, "presets": sorted(pres), "look": lyric_look(), "looks": pres})
            if u.path == "/api/prefs":                      # налаштування програми (назви файлів, папки…)
                r = self.read_json()
                for k in ("name_pattern", "upload_dir_on", "cache_limit_gb", "lead_in", "folder_pattern", "ui_theme", "make_cover", "show_short", "lyrics_auto"):
                    if k in r:
                        set_setting(k, r[k])
                if "vq" in r:
                    set_setting("vq", E.vq_clean(r["vq"]))
                if r.get("loud") in ("-14", "-11", "-16", "off"):
                    set_setting("loud", r["loud"])
                if r.get("extra_add"):
                    path = pick_folder() if r["extra_add"] is True else r["extra_add"]
                    if path:
                        ex = load_settings().get("songs_dirs_extra") or []
                        if path not in ex:
                            set_setting("songs_dirs_extra", ex + [path])
                if r.get("extra_remove"):
                    set_setting("songs_dirs_extra", [d for d in (load_settings().get("songs_dirs_extra") or []) if d != r["extra_remove"]])
                st = load_settings()
                return self.send_json({"name_pattern": st.get("name_pattern") or "{song}", "upload_dir_on": bool(st.get("upload_dir_on")),
                                       "extra": st.get("songs_dirs_extra") or [], "backups": list_backups(),
                                       "presets": sorted(st.get("presets") or {}), "speed": {k: v["name"] for k, v in E.SPEED_VARIANTS.items()},
                                       "stats": st.get("stats") or {}, "cache_limit_gb": st.get("cache_limit_gb") or 8,
                                       "lead_in": st.get("lead_in", 1.0), "folder_pattern": st.get("folder_pattern") or "",
                                       "ui_theme": st.get("ui_theme") or "dark", "tpl_stats": template_stats(),
                                       "make_cover": st.get("make_cover", True) is not False, "lyrics_auto": st.get("lyrics_auto", True) is not False, "loud": st.get("loud", "-14"),
                                       "learn": learn_state()})
            if u.path == "/api/queue/add":
                return self.send_json(queue_add(self.read_json()))
            if u.path == "/api/queue/batch":
                return self.send_json(queue_batch_add(self.read_json()))
            if u.path == "/api/queue/pause":
                return self.send_json(queue_pause(self.read_json().get("on")))
            if u.path == "/api/queue/move":
                r = self.read_json()
                return self.send_json(queue_move(r.get("id"), r.get("index", 0)))
            if u.path == "/api/project_peaks":            # хвиля музики під шкалою часу в редакторі
                r = self.read_json(); p = PROJECTS.get(r.get("pid"))
                if not p or not p.get("song"):
                    return self.send_json({"peaks": []})
                key = (p["song"], float(p.get("song_start") or 0), float(p["song_duration"]))
                if key not in PEAK_CACHE:
                    import numpy as _np
                    x = E.load_pcm(p["song"], 8000, 1, key[1], key[2])[0]
                    n = max(1, int(key[2] / 0.02)); k = max(1, x.size // n)
                    v = _np.abs(x[: k * (x.size // k)].reshape(-1, k)).max(axis=1) if x.size else _np.zeros(0)
                    m = float(v.max()) if v.size else 1.0
                    if len(PEAK_CACHE) > 40:
                        PEAK_CACHE.clear()
                    PEAK_CACHE[key] = (v / (m or 1.0)).round(3).tolist()
                return self.send_json({"peaks": PEAK_CACHE[key], "step": 0.02})
            if u.path == "/api/song_lines":               # рядки з часом — з твоїх попередніх роликів цієї пісні
                r = self.read_json(); sid = r.get("song")
                ed = (song_data(sid).get("edits") or {}) if sid else {}
                best = max(ed.values(), key=lambda e: e.get("time", 0)) if ed else None
                lines = []
                if best:
                    k = next(k for k, v in ed.items() if v is best)
                    st = float(k.split("-")[0]) if k[:1].isdigit() else 0.0
                    for ph in best.get("phrases") or []:
                        ws = ph.get("words") or []
                        txt = " ".join((w.get("text") or w.get("w") or "") for w in ws).strip()
                        a0 = ph.get("start", ws[0].get("t0", 0) if ws else 0); a1 = ph.get("end", ws[-1].get("t1", a0) if ws else a0)
                        if txt:
                            lines.append({"t0": round(st + float(a0), 2), "t1": round(st + float(a1), 2), "text": txt})
                return self.send_json({"lines": lines})
            if u.path == "/api/queue/remove":
                rid = self.read_json().get("id")
                with QUEUE["lock"]:
                    QUEUE["items"] = [i for i in QUEUE["items"] if not (i["id"] == rid and i["status"] != "running")]
                queue_save()
                return self.send_json(queue_state())
            if u.path == "/api/queue/clear":
                with QUEUE["lock"]:
                    QUEUE["items"] = [i for i in QUEUE["items"] if i["status"] in ("waiting", "running")]
                queue_save()
                return self.send_json(queue_state())
            if u.path == "/api/storage/clean":
                freed = storage_clean()
                return self.send_json({"ok": True, "freed": freed, **storage_info()})
            if u.path == "/api/song_tags":                 # свої мітки пісні
                r = self.read_json()
                tags = [str(t).strip()[:24] for t in (r.get("tags") or []) if str(t).strip()][:8]
                save_song_data(r["id"], tags=tags)
                return self.send_json({"ok": True, "tags": tags})
            if u.path == "/api/song_done":                 # пісня більше не потрібна для роликів → «Готове»; або повернути
                r = self.read_json()
                if "days" in r:
                    set_setting("done_days", max(0, min(365, int(r["days"]))))
                n = songs_done([str(x) for x in (r.get("ids") or [])], bool(r.get("done")))
                return self.send_json({"ok": True, "n": n, **scan_library()})
            if u.path == "/api/song_fav":
                r = self.read_json()
                save_song_data(r["id"], fav=bool(r.get("fav")))
                return self.send_json({"ok": True})
            if u.path == "/api/schedule":
                r = self.read_json()
                if r.get("add"):
                    schedule_add(r["add"])
                if r.get("done") is not None and r.get("path"):
                    schedule_set(r["path"], done=bool(r["done"]))
                if r.get("remove"):
                    schedule_set(r["remove"], _remove=True)
                return self.send_json({"items": schedule_list()})
            if u.path == "/api/queue/week":
                return self.send_json(queue_week(self.read_json()))
            if u.path == "/api/project/rebuild":
                return self.send_json({"ok": start_job("lyric", run_rebuild, self.read_json())})
            if u.path == "/api/project/open":
                pid = open_project(self.read_json()["path"])
                return self.send_json({"ok": True, "item": item_payload(pid)})
            if u.path == "/api/snap":                       # «Підігнати до голосу»
                return self.send_json(snap_to_voice(self.read_json()))
            if u.path == "/api/idle":                       # вікно згорнуте — двигун теж віддає пам'ять
                self.read_json()
                trim_memory()
                return self.send_json({"ok": True})
            if u.path == "/api/setting_example":
                return self.send_json(setting_example(self.read_json()))
            if u.path == "/api/sound_example":
                return self.send_json(sound_example(self.read_json()))
            if u.path == "/api/quality_example":
                return self.send_json(quality_example(self.read_json()))
            if u.path == "/api/template_preview":
                return self.send_json(template_preview(self.read_json()))
            if u.path == "/api/lyric_preview":
                return self.send_json({"url": lyric_preview(self.read_json())})
            if u.path == "/api/lyric_make":
                ok = start_job("lyric", run_lyric, self.read_json())
                return self.send_json({"ok": ok})
            if u.path == "/api/settings":
                req = self.read_json()
                if req.get("reset"):
                    save_default_style({})
                elif "style" in req:
                    save_default_style(req["style"])
                return self.send_json({"ok": True, "style": default_style()})
            if u.path == "/api/open_folder":
                path = self.read_json().get("path") or str(OUT_DIR)
                OUT_DIR.mkdir(parents=True, exist_ok=True)
                allowed = {str(OUT_DIR), str(songs_dir()), str(OUT_DIR / "На завантаження"), str(BACKUPS)} | set(extra_dirs()) | {v["path"] for v in list_outputs()} | \
                          {v["folder"] for v in list_outputs()} | \
                          {p.get(k) for p in PROJECTS.values() for k in ("output", "output8d", "mp3_main", "mp3_8d")} | \
                          {str(Path(p["output"]).parent) for p in PROJECTS.values() if p.get("output")} | \
                          {str(Path(p["output"]).parent.parent) for p in PROJECTS.values() if p.get("output")}
                norm = lambda x: os.path.normcase(os.path.normpath(str(x))) if x else ""
                if os.name == "nt" and norm(path) in {norm(a) for a in allowed}:
                    path = os.path.normpath(path)
                    if Path(path).is_dir():
                        subprocess.Popen(["explorer", path])
                    else:
                        subprocess.Popen(["explorer", "/select,", path])
                return self.send_json({"ok": True})
            if u.path == "/api/ping":
                LAST_PING[0] = time.time()
                _desk().on_window_alive()
                result = {"ok": True, "version": APP_NAME}
                if self.read_json().get("tray_ui"):
                    result["navigate"] = TRAY.pop("navigate", "")
                return self.send_json(result)
            self.send_error(404)
        except (ConnectionError, BrokenPipeError):
            pass
        except Exception as e:
            log(traceback.format_exc())
            self.send_json({"error": str(e)}, 400)

    def send_page(self):
        """Головна сторінка; у неї вкладаємо все, що вікно запам'ятало раніше (див. ui/state0.js)."""
        st = json.dumps(ui_state(), ensure_ascii=False).replace("</", "<\\/").replace("\u2028", " ").replace("\u2029", " ")
        th = re.sub(r"[^a-z]", "", str((load_settings().get("ui") or {}).get("theme") or ""))      # вибраний стиль — одразу в сторінку: без миготіння початкового
        data = (UI_DIR / "index.html").read_text(encoding="utf-8").replace("<!--UISTATE-->", f"<script>window.__UIS={st};window.__TH={json.dumps(th)}</script>", 1).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_static(self, f):
        data = f.read_bytes()
        self.send_response(200)
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if f.name.endswith(".wasm.txt"):
            ctype = "application/wasm"
        elif f.suffix == ".js":                          # у реєстрі Windows .js буває «text/plain» — тоді браузер його не виконає
            ctype = "text/javascript"
        elif f.suffix.lower() == ".css":
            ctype = "text/css"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_media(self, f):
        # Відео віддаємо шматками до 2 МБ. Інакше браузер тримає «завислі» з'єднання з відео
        # (він читає їх лише в міру перегляду), а їх у браузера всього 6 — і через якийсь час
        # кнопки перестають працювати, бо запитам до програми просто немає вільного з'єднання.
        CHUNK = 2 * 1024 * 1024
        st_ = f.stat()
        size = st_.st_size
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if ctype.startswith("image/"):
            # картинки (обкладинки, мініатюри): браузер перепитує «чи змінилась?» і, якщо ні, бере свою копію —
            # список із сотень роликів відкривається без повторного завантаження всіх мініатюр
            etag = f'"{int(st_.st_mtime_ns)}-{size}"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)
            return
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                    end = min(end, start + CHUNK - 1)
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
            if start >= size or start > end:                   # просять те, чого у файлі вже немає (ролик саме оновили на коротший)
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        # Файл відкриваємо лише на мить читання, а не на весь час, поки браузер його приймає: інакше на Windows
        # ролик, який зараз на екрані, не можна ні оновити (з'являвся дублікат з часом у назві), ні видалити
        pos, left = start, end - start + 1
        while left > 0:
            try:
                with open(f, "rb") as fh:
                    if os.fstat(fh.fileno()).st_mtime_ns != st_.st_mtime_ns:
                        data = b""                            # ролик саме оновили — старий хвіст уже ні до чого
                    else:
                        fh.seek(pos)
                        data = fh.read(min(CHUNK, left))
            except OSError:
                data = b""
            if not data:
                self.close_connection = True
                break
            self.wfile.write(data)
            pos += len(data)
            left -= len(data)
