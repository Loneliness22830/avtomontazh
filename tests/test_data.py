# -*- coding: utf-8 -*-
"""Перевірки того, що не має губитись: тексти, налаштування, проєкти, резервні копії, черга, оновлення.
Запуск: python tests/test_data.py  (нейромережі й Windows не потрібні, потрібен лише FFmpeg)."""
import json, os, sys, tempfile, threading, time, unittest
from pathlib import Path
TMP = Path(tempfile.mkdtemp(prefix="avttest_"))
os.environ.update(LOCALAPPDATA=str(TMP / "data"), AVT_OUT_DIR=str(TMP / "out"), AVT_NO_WINDOW="1", AVT_FAKE_ASR="1", AVT_NO_RESTART="1")
APP = Path(os.environ.get("AVT_TEST_APP") or Path(__file__).resolve().parent.parent / "avtomontazh")
sys.path.insert(0, str(APP)); sys.dont_write_bytecode = True
import core, library as L, production as P, extras as X, rqueue as Q, updates as U, server as S      # noqa: E402
core.E.DATA_DIR.mkdir(parents=True, exist_ok=True)


class Data(unittest.TestCase):
    def test_asr_language_and_hallucination_filter(self):
        E=core.E
        english="I found my keys and you have the map."
        self.assertEqual(E.pick_language("",english),"en")
        self.assertEqual(E.pick_language("uk",english),"en")
        self.assertEqual(E.pick_language("uk","Bonjour, je suis dans la ville"),"")
        self.assertEqual(E.pick_language("pl","To jest piękny dzień w mieście"),"pl")
        self.assertEqual(E.pick_language("en","I see your map // Я бачу твою карту"),"en")
        mixed=english+"\nЯ бачу карту і я йду до міста"
        self.assertEqual(E.pick_language("en",mixed),"")
        def ws(text):return [{"text":w,"s":i*.3,"e":i*.3+.25,"p":.9} for i,w in enumerate(text.split())]
        sample=ws("I found my keys Дякую за перегляд! and the map")
        self.assertEqual([x["text"] for x in E.filter_asr_words(sample,"en",english)],["I","found","my","keys","and","the","map"])
        self.assertEqual(E.filter_asr_words(ws("Дякую за перегляд!"),"", ""),[])
        self.assertEqual(E.filter_asr_words(ws("Дякую за перегляд!"),"uk","Дякую за перегляд!"),ws("Дякую за перегляд!"))
        self.assertEqual(E.filter_asr_words(ws("I бачу карту"),"",mixed),ws("I бачу карту"))
        self.assertEqual(E.filter_asr_words(ws("Thank you for your help"),"en",""),ws("Thank you for your help"))
        self.assertEqual(E.filter_asr_words(ws("Thank you for watching"),"en","Thank you for watching"),ws("Thank you for watching"))

    def test_ui_state_revisions(self):
        stamp=int(time.time()*1000)
        core.ui_state_put({"avt_persist_test":"new"},{"avt_persist_test":stamp+3})
        core.ui_state_put({"avt_persist_test":"old"},{"avt_persist_test":stamp+2})
        self.assertEqual(core.ui_state()["d"]["avt_persist_test"],"new")
        core.ui_state_put({"avt_persist_test":None},{"avt_persist_test":stamp+4})
        core.ui_state_put({"avt_persist_test":"stale"},{"avt_persist_test":stamp+3})
        self.assertNotIn("avt_persist_test",core.ui_state()["d"])
        core._UIS["d"]=None
        self.assertEqual(core.ui_state()["r"]["avt_persist_test"],stamp+4)
        self.assertNotIn("avt_persist_test",core.ui_state()["d"])

    def test_template_autosave_and_personal_queue(self):
        from unittest.mock import patch
        old=core.load_settings()
        try:
            L.manage_presets({"save":"Fixture","create":True,"look":{"template":"star","size":1.1}})
            before=core.SETTINGS_FILE.read_bytes()
            with patch.object(core,"_save_settings",side_effect=AssertionError("read writes settings")):
                self.assertIn("Fixture",L.manage_presets({"list":True})["presets"])
            self.assertEqual(core.SETTINGS_FILE.read_bytes(),before)
            L.manage_presets({"apply":"Fixture"})
            L.edit_lyric_look({"look":{"size":1.35},"preset_edit":"Fixture"})
            self.assertEqual(L.manage_presets({"list":True})["looks"]["Fixture"]["size"],1.35)
            self.assertEqual(L.lyric_look()["size"],1.35)
            with self.assertRaises(ValueError):L.manage_presets({"save":"Fixture","create":True})
            self.assertEqual(L.manage_presets({"rename":"Fixture","to":"Renamed"})["name"],"Renamed")
            copy=L.manage_presets({"duplicate":"Renamed"})["name"]
            items=Q._queue_items({"format":"square","lyric":{"template":"star"}},["m:"+copy],{"name":"test.wav"})
            self.assertEqual(items[0]["req"]["lyric"]["size"],1.35)
            self.assertEqual(items[0]["req"]["lyric"]["format"],"square")
            L.manage_presets({"delete":copy})
            self.assertNotIn(copy,L.manage_presets({"list":True})["presets"])
            self.assertEqual(items[0]["req"]["lyric"]["size"],1.35)
        finally:
            with core.SETTINGS_LOCK:core._save_settings(old)

    def test_locked_song_is_not_wiped(self):
        L.save_song_data("aa", lyrics="мій текст")
        real, n = Path.read_text, [0]
        def busy(self, *a, **k):
            if self.name == "aa.json" and n[0] < 3:
                n[0] += 1; raise PermissionError("зайнято")
            return real(self, *a, **k)
        Path.read_text = busy
        try: L.save_song_data("aa", opened=1)
        finally: Path.read_text = real
        self.assertEqual(L.song_data("aa").get("lyrics"), "мій текст")

    def test_broken_song_comes_back_from_backup(self):
        L.save_song_data("bb", lyrics="цінний текст"); X.make_backup()
        (L.SONG_DATA / "bb.json").write_text('{"lyrics": "цін', encoding="utf-8")
        L.save_song_data("bb", opened=1)
        self.assertEqual(L.song_data("bb").get("lyrics"), "цінний текст")

    def test_oldest_backup_can_be_restored(self):
        X.BACKUPS.mkdir(parents=True, exist_ok=True)
        for f in X.BACKUPS.glob("*.zip"): f.unlink()
        core.set_setting("probe", "старе"); core.ui_state_put({"avt_x": "старе"})
        first = X.make_backup(); first = first.rename(first.with_name("копія 2020-01-01 00-00.zip"))
        for i in range(2, 7): (X.BACKUPS / f"копія 2020-01-0{i} 00-00.zip").write_bytes(first.read_bytes())
        core.set_setting("probe", "нове"); core.ui_state_put({"avt_x": "нове"})
        X.restore_backup(first.name)
        self.assertEqual(core.load_settings()["probe"], "старе")
        self.assertEqual(core.ui_state()["d"]["avt_x"], "старе")

    def test_project_survives_crash_and_broken_file_is_explained(self):
        out = TMP / "out" / "a.mp4"; out.parent.mkdir(exist_ok=True)
        p = {"kind": "lyric", "output": str(out), "song": str(out), "phrases": [], "song_duration": 5}
        P.save_project(p); good = L.project_file(out).read_text(encoding="utf-8")
        real = os.replace
        def boom(*a): raise OSError("вимкнулось світло")
        os.replace = boom
        try: P.save_project({**p, "phrases": [1]})
        finally: os.replace = real
        self.assertEqual(L.project_file(out).read_text(encoding="utf-8"), good)
        L.project_file(out).write_text(good[:20], encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "NO_PROJECT"): P.open_project(str(out))

    def test_queue_all_skips_songs_from_old_folder(self):
        a, b = TMP / "s1", TMP / "s2"
        for d in (a, b):
            d.mkdir(); (d / f"{d.name}.mp3").write_bytes(b"x"); (d / f"{d.name}.txt").write_text("раз два", encoding="utf-8")
        for d in (a, b):
            core.set_setting("songs_dir", str(d)); L.scan_library()
        got, real = [], Q.queue_add
        for s in L.LIB.values(): L.save_song_data(s["id"], range=[0, 5])
        Q.queue_add = lambda r: got.append(L.LIB[r["req"]["song"]]["name"])
        try: Q.queue_add_all({})
        finally: Q.queue_add = real
        self.assertEqual(got, ["s2.mp3"])

    def test_batch_and_review(self):
        folder = TMP / "batch"; folder.mkdir()
        sources = {}
        for sid in ("batch1", "batch2"):
            path = folder / (sid + ".mp3"); path.write_bytes(b"fixture")
            sources[sid] = {"id": sid, "name": path.name, "path": str(path), "duration": 45}
        from unittest.mock import patch
        saved = Q.QUEUE["items"][:]
        try:
            with patch.object(Q, "live_songs", return_value=sources), patch.object(Q, "ensure_queue_runner"), patch.object(Q, "queue_save"):
                request = {"songs": [{"id": "batch1", "mode": "auto", "length": 20},
                                     {"id": "batch2", "mode": "manual", "range": [8, 24]}],
                           "req": {"format": "vertical", "lyric": {"template": "star"}}, "templates": [None]}
                invalid = {**request, "songs": [request["songs"][0], {"id":"batch2","mode":"manual","range":[8,99]}]}
                with self.assertRaises(ValueError): Q.queue_batch_add(invalid)
                self.assertEqual(Q.QUEUE["items"], saved)
                result = Q.queue_batch_add(request)
                self.assertEqual((result["added"], result["songs"]), (2, 2))
                a,b = Q.QUEUE["items"][-2:]
                self.assertEqual(a["req"]["batch_auto"],20)
                self.assertEqual(b["req"]["range"],[8,24])
                self.assertNotIn("batch_auto",b["req"])
        finally:
            Q.QUEUE["items"][:] = saved
        clip = P.OUT_DIR / "review-test.mp4"; clip.parent.mkdir(exist_ok=True); clip.write_bytes(b"fixture")
        self.assertEqual(P.output_review_state(clip),"unpub")
        P.mark_new_output(clip)
        self.assertEqual(P.output_review_state(clip),"start")
        self.assertTrue(P.review_output(clip)["changed"])
        self.assertEqual(P.output_review_state(clip),"unpub")
        self.assertFalse(P.review_output(clip)["changed"])
        self.assertEqual(clip.read_bytes(),b"fixture")
        P.mark_new_output(clip); P.set_published([str(clip)],True)
        self.assertEqual(P.output_review_state(clip),"pub")
        P.set_published([str(clip)],False)
        self.assertEqual(P.output_review_state(clip),"unpub")

    def test_batch_hides_only_songs_with_existing_ready_video(self):
        from unittest.mock import patch
        folder = TMP / "batch-filter"; folder.mkdir()
        paths = {}
        for name in ("start", "unpub", "pub", "legacy", "new", "deleted", "trash", "copy"):
            path = folder / (name + ".wav"); path.write_bytes(b"fixture")
            paths[name] = path
        ids = {name: L.song_id(path) for name, path in paths.items()}
        out = P.OUT_DIR / "batch-filter"; out.mkdir(parents=True)
        def video(name, path=None, project=True):
            clip = path or out / (name + ".mp4")
            clip.parent.mkdir(parents=True, exist_ok=True); clip.write_bytes(b"fixture")
            if project:
                L.project_file(clip).write_text(json.dumps({"kind": "lyric", "song": str(paths[name])}), encoding="utf-8")
            return clip
        pending = video("start",out/"renamed.mp4")
        P.mark_new_output(pending)
        video("unpub")
        P.set_published([str(video("pub"))],True)
        legacy = video("legacy",project=False)
        L.save_song_data(ids["legacy"],videos=[{"path":str(legacy)}])
        deleted = video("deleted"); deleted.unlink()
        L.save_song_data(ids["deleted"],videos=[{"path":str(deleted)}])
        video("trash",P.OUT_DIR/core.TRASH_NAME/"trash.mp4")
        video("copy",out/"copy (8D).mp4")
        sources = {sid: {"id":sid,"name":paths[name].name,"path":str(paths[name]),"duration":45}
                   for name,sid in ids.items()}
        lib = {"songs":[{"id":sid,"videos":len(L.made_videos(sid)), "bad":False} for sid in ids.values()]}
        with patch.object(Q,"scan_library",return_value=lib), patch.object(Q,"live_songs",return_value=sources):
            expected = {ids[n] for n in ("start","unpub","pub","legacy")}
            self.assertEqual(P.completed_song_ids(ids.values()), expected)
            batch = Q.batch_library()
            self.assertEqual(batch["completed_hidden"],4)
            self.assertEqual({s["id"] for s in batch["songs"]},set(ids.values())-expected)
            request={"songs":[{"id":ids["new"]},{"id":ids["start"]}]}
            with self.assertRaisesRegex(ValueError,"ролик уже готовий"), patch.object(Q,"_append_queue") as append:
                Q.queue_batch_add(request)
            append.assert_not_called()
            P.review_output(pending)
            self.assertEqual(P.completed_song_ids(ids.values()),expected)
            pending.unlink()
            self.assertIn(ids["start"],{s["id"] for s in Q.batch_library()["songs"]})

    def test_drag_status_moves_metadata_only(self):
        folder = P.OUT_DIR / "drag-state"; folder.mkdir(parents=True)
        clips = [folder / f"{n}.mp4" for n in ("a","b")]
        for c in clips:
            c.write_bytes(b"fixture")
            P.mark_new_output(c)
        paths = [str(c) for c in clips]
        self.assertEqual(P.set_output_status(paths,"pub")["changed"],2)
        self.assertEqual([P.output_review_state(c) for c in clips],["pub","pub"])
        self.assertEqual(P.set_output_status(paths,"pub")["changed"],0)
        with self.assertRaises(ValueError):
            P.set_output_status(paths+[str(folder/"missing.mp4")],"start")
        self.assertEqual([P.output_review_state(c) for c in clips],["pub","pub"])
        self.assertEqual(P.set_output_status(paths,"unpub")["changed"],2)
        self.assertEqual([P.output_review_state(c) for c in clips],["unpub","unpub"])
        self.assertEqual(P.set_output_status(paths,"start")["changed"],2)
        self.assertEqual([P.output_review_state(c) for c in clips],["start","start"])
        self.assertEqual([c.read_bytes() for c in clips],[b"fixture",b"fixture"])
        self.assertTrue(all(c.exists() for c in clips))

    def test_done_songs(self):
        d = TMP / "s3"; d.mkdir()
        for n in "abc": (d / f"{n}.mp3").write_bytes(b"x")
        core.set_setting("songs_dir", str(d)); L.scan_library()
        ids = {s["name"][0]: s["id"] for s in L.LIB.values() if Path(s["path"]).parent == d}
        L.save_song_data(ids["a"], lyrics="текст"); L.songs_done([ids["a"], ids["b"], "чужий"], True)
        names = lambda r, k: sorted(x["file"][0] for x in r[k])
        r = L.scan_library(); self.assertEqual((names(r, "songs"), names(r, "done"), names(r, "gone")), (["c"], ["a", "b"], []))
        self.assertNotIn(ids["a"], L.live_songs())                      # «усі пісні в чергу» їх не бере
        L.save_song_data(ids["b"], done=time.time() - 8 * 86400)
        r = L.scan_library(); self.assertEqual((names(r, "done"), names(r, "gone")), (["a"], ["b"]))
        core.set_setting("done_days", 0); self.assertEqual(names(L.scan_library(), "done"), ["a", "b"]); core.set_setting("done_days", 7)
        L.songs_done(ids.values(), False)
        r = L.scan_library(); self.assertEqual(names(r, "songs"), ["a", "b", "c"]); self.assertEqual(L.song_data(ids["a"])["lyrics"], "текст")
        self.assertTrue((d / "b.mp3").exists())

    def test_caption_signature_variants(self):
        signatures = ["MusicL.F.", "00y.01h"]
        self.assertEqual(P.caption_variants({"phrases": []}), signatures)
        p = {
            "kind": "lyric", "song_name": "Studio sample.wav",
            "lyrics": "Перший простий рядок\nДругий рядок тут\nДругий рядок тут\nОстанній довший рядок для перевірки",
            "phrases": [], "output": str(TMP / "caption-check.mp4"),
            "lyric": {"logo_text": "Мій напис"},
        }
        caps = P.caption_variants(p)
        self.assertEqual(caps[-2:], signatures)
        self.assertEqual(len(caps), 6)
        self.assertEqual(len(caps), len(set(caps)))
        P.export_extras(p)
        desc = (TMP / "caption-check — опис.txt").read_text(encoding="utf-8")
        self.assertIn("— Варіанти підпису —", desc)
        self.assertIn("5. MusicL.F.", desc)
        self.assertIn("6. 00y.01h", desc)
        self.assertIn("Мій напис", desc)

    def test_style_is_in_page_from_first_frame(self):
        import re
        ui = (APP / "ui/index.html").read_text(encoding="utf-8")
        head = dict(re.findall(r"(\w+): '(dark|light)'", re.search(r"var B = \{(.*?)\}", ui)[1]))
        skins = dict(re.findall(r"^  (\w+): \{n: '[^']+', base: '(\w+)'", ui, re.M))
        self.assertEqual(head, skins)
        self.assertLess(ui.index("var B = {"), ui.index("<style>"))

    def test_version(self):
        self.assertEqual(len({core.APP_VERSION} | {m.MODULE_VERSION for m in (core, L, P, X, Q, U, S)}), 1)
        import app
        self.assertEqual(app.APP_NAME, core.APP_NAME)
        base = {"app": "avtomontazh", "commit": "a" * 40, "files": {"app.py": {"sha256": "b" * 64, "size": 1}}}
        m = U._clean({**base, "version": "999", "name": "1.0.1", "history": [{"version": "999", "name": "1.0.1", "news": []}]})
        U._save(latest=m)
        s = U.updates_state()
        self.assertTrue(s["available"]); self.assertEqual((s["current"], s["version"], s["news"][0]["version"]), (core.APP_NAME, "1.0.1", "1.0.1"))
        self.assertEqual(U._clean({**base, "version": "113"})["name"], "113")

    def test_media_range_past_end(self):
        import http.client
        f = TMP / "v.mp4"; f.write_bytes(b"0" * 100)
        srv = S.QuietServer(("127.0.0.1", 0), S.Handler); threading.Thread(target=srv.serve_forever, daemon=True).start()
        fid = core.register_file(f, "result"); port = srv.server_address[1]
        def get(r):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5); c.request("GET", f"/media/{fid}", headers={"Range": r})
            x = c.getresponse(); return x.status, len(x.read())
        self.assertEqual(get("bytes=0-9"), (206, 10)); self.assertEqual(get("bytes=90-"), (206, 10)); self.assertEqual(get("bytes=500-"), (416, 0))
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5); c.request("POST", "/api/ping", "{}")
        self.assertEqual(json.loads(c.getresponse().read())["version"], core.APP_NAME)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5); c.request("POST", "/api/ping", "{}", {"Origin": "http://evil.example"})
        self.assertEqual(c.getresponse().status, 403)
        srv.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=1)
