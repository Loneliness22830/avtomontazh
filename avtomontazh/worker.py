# -*- coding: utf-8 -*-
"""
Окремий процес розпізнавання. Тримає моделі в пам'яті між роликами,
отримує команди (JSON-рядки) через stdin і повідомляє прогрес через stdout.
"""
MODULE_VERSION = "123"          # має збігатися з версією app.py
import json
import os
import re
import sys
import threading
import time
import traceback
from pathlib import Path

# stdout — тільки для протоколу; все стороннє (print бібліотек) іде в stderr/журнал
_proto = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)
sys.stdout = sys.stderr
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

import engine as E  # noqa: E402
import falign as FA  # noqa: E402

PROFILES = {
    # Швидко: невелика модель, але голос завжди відділяється від музики —
    # без цього неможливо точно знати, де спів, а де програш
    "fast": {"model": "small", "separate": True, "beam": 2},
    # Збалансовано: та сама модель + відділення голосу від музики (помітно точніше на співі)
    "balanced": {"model": "small", "separate": True, "beam": 3},
    # Точно: велика модель turbo (якщо недоступна — medium) + відділення голосу
    "accurate": {"model": "large-v3-turbo", "fallback": "medium", "separate": True, "beam": 5},
}
MODEL_MB = {"tiny": 75, "base": 145, "small": 484, "medium": 1530, "large-v3": 3090, "large-v3-turbo": 1620}
VOICE_FILTER = "highpass=f=90,lowpass=f=8000,dynaudnorm=f=150:g=15:p=0.9"
FAKE = bool(os.environ.get("AVT_FAKE_ASR"))
_whisper = {}
_demucs = [None]
_lock = threading.Lock()


def emit(**ev):
    with _lock:
        _proto.write(json.dumps(ev, ensure_ascii=False) + "\n")
        _proto.flush()


def dir_size(p):
    total = 0
    try:
        for f in Path(p).rglob("*"):
            try:
                if f.is_file() and not f.is_symlink():
                    total += f.stat().st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def watch_download(cid, folder, total_mb, label):
    """Показує, скільки МБ уже скачано (рахує розмір папки кешу)."""
    stop = [False]
    base = dir_size(folder)

    def loop():
        while not stop[0]:
            mb = (dir_size(folder) - base) / 2 ** 20
            emit(id=cid, type="progress", v=min(0.99, mb / total_mb),
                 message=f"{label}: {mb:.0f} з ~{total_mb} МБ (лише перший раз)")
            time.sleep(1)
    threading.Thread(target=loop, daemon=True).start()
    return stop


# ------------------------------------------------------------------ models --
def ensure_whisper(cid, name, fallback=None):
    try:
        return _ensure_whisper(cid, name)
    except Exception:
        if not fallback or FAKE:
            raise
        traceback.print_exc()
        emit(id=cid, type="stage", stage="load", message=f"Модель {name} недоступна — беру {fallback}…")
        return _ensure_whisper(cid, fallback)


def _ensure_whisper(cid, name):
    if name in _whisper:
        return _whisper[name]
    if FAKE:
        emit(id=cid, type="stage", stage="download", message="Качаю модель…")
        for k in range(8):
            time.sleep(0.1)
            emit(id=cid, type="progress", v=(k + 1) / 8, message=f"Качаю модель: {(k + 1) * 60} з ~484 МБ")
        _whisper[name] = "fake"
        return "fake"
    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model
    try:
        path = download_model(name, local_files_only=True)
    except Exception:
        path = None
    if not path:
        emit(id=cid, type="stage", stage="download",
             message=f"Качаю модель розпізнавання (~{MODEL_MB.get(name, '?')} МБ, лише перший раз)…")
        try:
            from faster_whisper.utils import _MODELS
            from huggingface_hub.constants import HF_HUB_CACHE
            repo = _MODELS.get(name, name)
            folder = Path(HF_HUB_CACHE) / ("models--" + repo.replace("/", "--"))
        except Exception:
            folder = Path.home() / ".cache" / "huggingface"
        stop = watch_download(cid, folder, MODEL_MB.get(name, 500), "Качаю модель розпізнавання")
        try:
            path = download_model(name)
        finally:
            stop[0] = True
    emit(id=cid, type="stage", stage="load", message="Завантажую модель у пам'ять…")
    model = WhisperModel(path, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    _whisper.clear()                       # тримаємо в пам'яті тільки одну модель
    _whisper[name] = model
    return model


def demucs_places():
    """Де лежить модель відділення голосу: demucs 4.0 качає її в кеш torch, demucs 4.1 — у кеш HuggingFace."""
    import importlib.util as iu
    from huggingface_hub.constants import HF_HUB_CACHE
    import torch
    old = Path(torch.hub.get_dir()) / "checkpoints"
    new = Path(HF_HUB_CACHE) / "models--adefossez--HTDemucs"
    hf = iu.find_spec("demucs.hf") is not None
    ready = any(old.glob("955717e8*")) and not hf or any(new.glob("snapshots/*/955717e8*"))
    return ready, new if hf else old


def ensure_demucs(cid):
    if _demucs[0] is not None:
        return _demucs[0]
    import torch
    from demucs.pretrained import get_model
    torch.set_num_threads(os.cpu_count() or 4)
    ready, folder = demucs_places()
    stop = None
    if not ready:
        emit(id=cid, type="stage", stage="download", message="Качаю модель відділення голосу (~80 МБ)…")
        stop = watch_download(cid, folder, 80, "Качаю модель відділення голосу")
    try:
        model = get_model("htdemucs")
    finally:
        if stop:
            stop[0] = True
    model.eval()
    _demucs[0] = model
    return model


def separate(cid, song, start, duration, out_wav):
    import torch
    import demucs.apply as DA
    model = ensure_demucs(cid)
    emit(id=cid, type="stage", stage="separate", message="Відділяю голос від музики…")

    class _Progress:                      # підміняємо tqdm у demucs, щоб бачити прогрес
        @staticmethod
        def tqdm(it, **kw):
            items = list(it)
            for i, x in enumerate(items):
                yield x
                emit(id=cid, type="progress", v=(i + 1) / max(1, len(items)))
    try:
        DA.tqdm = _Progress
        progress = True
    except Exception:
        progress = False
    mix = torch.from_numpy(E.load_pcm(song, model.samplerate, model.audio_channels, start, duration))
    ref = mix.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    with torch.no_grad():
        sources = DA.apply_model(model, ((mix - mean) / std)[None], device="cpu", shifts=0,
                                 split=True, overlap=0.1, progress=progress)[0]
    vi = model.sources.index("vocals")
    vocals = (sources[vi] * std + mean).numpy()
    E.save_wav(out_wav, vocals, model.samplerate)
    # усе, крім голосу, — мінусовка (окремим файлом, якщо попросять)
    music = sum(sources[i] for i in range(len(model.sources)) if i != vi) * std + mean
    E.save_wav(Path(str(out_wav).replace(".part.wav", ".music.part.wav")), music.numpy(), model.samplerate)


# --------------------------------------------------------------- commands --
def cmd_prepare(cid, a):
    prof = PROFILES.get(a.get("quality", "fast"), PROFILES["fast"])
    ensure_whisper(cid, prof["model"], prof.get("fallback"))
    if prof["separate"] and not FAKE:
        ensure_demucs(cid)
    emit(id=cid, type="ready", model=prof["model"])


def mixed_lang(text):
    """Чи є в тексті і кириличні, і латинські рядки (мінімум по два)."""
    cyr = lat = 0
    for ln in (text or "").splitlines():
        c = sum(1 for ch in ln if "а" <= ch.lower() <= "я" or ch.lower() in "іїєґ")
        l_ = sum(1 for ch in ln if "a" <= ch.lower() <= "z")
        if c > 3 and c > l_:
            cyr += 1
        elif l_ > 3 and l_ > c:
            lat += 1
    return cyr >= 2 and lat >= 2


def maybe_align(cid, a, words, vocals, start, duration):
    """Точне вирівнювання тексту (якщо ввімкнено і текст збігається зі співом). Повертає (слова, примітка)."""
    import difflib
    lyrics = a.get("lyrics") or ""
    if not a.get("align") or not lyrics.strip():
        return words, ""
    if duration > FA.MAX_SECONDS:
        return words, f"шматок довший за {FA.MAX_SECONDS} с — точне вирівнювання пропущено"
    toks = E.parse_lyrics(E.crop_lyrics(lyrics, words, start, duration))
    sm = difflib.SequenceMatcher(None, [E.norm(w["text"]) for w in words], [E.norm(t["text"]) for t in toks], autojunk=False)
    ratio = sum(b.size for b in sm.get_matching_blocks()) / max(1, len(toks))
    if ratio < FA.MIN_MATCH:
        return words, f"текст збігається зі співом лише на {ratio:.0%} — лишаю звичайне розпізнавання"
    try:
        emit(id=cid, type="stage", stage="recognize", message="Точно прикладаю текст до голосу…")
        if FAKE:
            def aligner(rom):                     # тестовий режим: рівномірно по шматку
                k = (duration - 0.6) / max(1, len(rom))
                return [(0.3 + i * k, 0.3 + (i + 0.8) * k, 0.9) for i in range(len(rom))]
        else:
            src = vocals if vocals and Path(vocals).exists() else a["song"]
            off = (0.0, 0.0) if src != a["song"] else (start, duration)
            audio = E.load_pcm(src, 16000, 1, *off)[0]
            aligner = FA.mms_aligner(audio, lambda m: emit(id=cid, type="stage", stage="load", message=m))
        out = FA.align_words([t["text"] for t in toks], aligner, duration)
        if not out:
            return words, "точне вирівнювання не вдалось — лишаю звичайне розпізнавання"
        return out, f"текст прикладено до голосу точно ({len(out)} слів)"
    except Exception as e:
        traceback.print_exc()
        return words, f"точне вирівнювання недоступне ({str(e)[:120]}) — лишаю звичайне розпізнавання"


def cmd_recognize(cid, a):
    import hashlib
    prof = PROFILES.get(a.get("quality", "fast"), PROFILES["fast"])
    song, start, duration = a["song"], float(a["start"]), float(a["duration"])
    st = Path(song).stat()
    # мова видна з тексту шматка: модель не вгадує її сама, а загальна настройка не повинна псувати пісню іншою мовою
    inside = E.lyrics_inside(a.get("lyrics", ""), start, duration)
    a = {**a, "language": E.pick_language(a.get("language", ""), inside)}
    hint = E.lyrics_hint(a.get("lyrics", ""), start, duration)
    key = hashlib.md5(json.dumps([str(song), st.st_size, st.st_mtime, round(start, 2), round(duration, 2),
                                  prof, a["language"], inside, hint, "voc10"]).encode()).hexdigest()
    E.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = E.CACHE_DIR / f"{key}.words.json"
    # відділений голос кешується окремо від моделі розпізнавання: зміна якості чи мови — без повторного відділення
    vkey = hashlib.md5(json.dumps([str(song), st.st_size, st.st_mtime, round(start, 2), round(duration, 2), "v1"]).encode()).hexdigest()
    vocals = E.CACHE_DIR / f"{vkey}.vocals.wav"
    music = E.CACHE_DIR / f"{vkey}.music.wav"

    def files():
        return {"vocals": str(vocals) if vocals.exists() else "", "music": str(music) if music.exists() else ""}
    if cache.exists() and not FAKE and (music.exists() or not a.get("need_music")):
        data = json.loads(cache.read_text(encoding="utf-8"))
        w2, note = maybe_align(cid, a, data["words"], str(vocals) if vocals.exists() else "", start, duration)
        emit(id=cid, type="result", words=w2, env=data.get("env", []), align_note=note, **files())
        return
    model = ensure_whisper(cid, prof["model"], prof.get("fallback"))
    if FAKE:
        for stage in (["separate"] if prof["separate"] else []) + ["recognize"]:
            emit(id=cid, type="stage", stage=stage, message="")
            for k in range(6):
                time.sleep(0.12)
                emit(id=cid, type="progress", v=(k + 1) / 6)
        if not vocals.exists():                   # тестовий режим: «голос» і «мінус» — просто шматки пісні
            for f, af in ((vocals, "highpass=f=300"), (music, "lowpass=f=300")):
                E.run([E.FFMPEG, "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(song),
                       "-af", af, "-ac", "2", "-ar", "44100", str(f)])
        fw = E.fake_words(duration, a.get("lyrics", ""))
        w2, note = maybe_align(cid, a, fw, str(vocals), start, duration)
        emit(id=cid, type="result", words=w2, env=[], align_note=note, **files())
        return
    audio = E.CACHE_DIR / f"{key}.wav"
    if prof["separate"]:
        if vocals.exists() and (music.exists() or not a.get("need_music")):
            emit(id=cid, type="stage", stage="separate", message="Голос уже відділено раніше — беру готовий")
        else:
            tmpv = E.CACHE_DIR / f"{vkey}.part.wav"
            separate(cid, song, start, duration, tmpv)
            os.replace(tmpv, vocals)
            tmpm = Path(str(tmpv).replace(".part.wav", ".music.part.wav"))
            if tmpm.exists():
                os.replace(tmpm, music)
        try:                                     # гучність «чистого» голосу — де спів, а де програш
            env = E.voice_envelope(vocals)
        except Exception:
            env = []
        E.run([E.FFMPEG, "-y", "-v", "error", "-i", str(vocals), "-af", "dynaudnorm=f=150:g=15:p=0.9",
               "-ac", "1", "-ar", "16000", str(audio)])
    else:
        emit(id=cid, type="stage", stage="cut", message="Готую звук під голос…")
        E.run([E.FFMPEG, "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(song),
               "-vn", "-af", VOICE_FILTER, "-ac", "1", "-ar", "16000", str(audio)])
        env = []
    emit(id=cid, type="stage", stage="recognize", message="Розпізнаю слова…")
    kw = dict(language=a["language"] or None, word_timestamps=True,
              beam_size=prof["beam"], best_of=1, temperature=[0.0, 0.2, 0.4],
              condition_on_previous_text=False, initial_prompt=hint or None,
              vad_filter=prof["separate"], vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 150},
              no_speech_threshold=0.75)
    extra = dict(hallucination_silence_threshold=2.0,    # не вигадувати слова у програшах
                 language_detection_segments=4)           # мову визначати по кількох шматках, а не по першому
    if E.mixed_lyrics(inside) and not a.get("language"):
        extra["multilingual"] = True                      # укр. і англ. рядки в одній пісні — мова по кожному шматку
        emit(id=cid, type="progress", v=0.01, message="У тексті дві мови — розпізнаю кожен рядок своєю")
    lang = []

    def listen(src=None, **over):
        k2 = {**kw, **extra, **over}
        try:
            segments, info = model.transcribe(str(src or audio), **k2)
        except TypeError:                                 # старіша версія faster-whisper
            k2.pop("multilingual", None)
            try:
                segments, info = model.transcribe(str(src or audio), **k2)
            except TypeError:
                segments, info = model.transcribe(str(src or audio), **{**kw, **{k: v for k, v in over.items() if k != "multilingual"}})
        lang.append(getattr(info, "language", None))
        if not a.get("language"):
            emit(id=cid, type="progress", v=0.02, message=f"Мова пісні: {lang[-1] or '?'}")
        out = []
        for seg in segments:
            for w in seg.words or []:
                if E.norm(w.word):
                    out.append({"text": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3),
                                "p": round(float(getattr(w, "probability", 1.0) or 0), 2)})
            emit(id=cid, type="progress", v=min(1.0, seg.end / duration), message=seg.text.strip()[:120])
        return E.filter_asr_words(out, a["language"], inside)
    words = listen()
    detected = lang[-1] if lang else None
    # голос є, а слів майже немає — модель збилася. Пробуємо без підказки, потім ще й без вирізання тиші
    for over in ({"initial_prompt": None}, {"initial_prompt": None, "vad_filter": False, "temperature": [0.2, 0.5, 0.8]}):
        if not E.heard_badly(words, env, duration):
            break
        emit(id=cid, type="stage", stage="recognize", message="Слів почуто замало — слухаю ще раз…")
        again = listen(**over)
        worth = lambda ws: sum(max(0.05, min(1.0, w["p"])) for w in ws if len(E.norm(w["text"])) <= 30)
        if worth(again) > worth(words):
            words = again
            detected=lang[-1] if lang else detected
    # голос є, а слів немає кілька секунд поспіль: дослухаємо саме ці місця окремо
    for a0, b0 in E.silent_holes(words, env, duration)[:4]:
        a1, b1 = max(0.0, a0 - 0.15), min(duration, b0 + 0.15)
        emit(id=cid, type="stage", stage="recognize", message=f"Дослухаю пропущене місце {a1:.0f}–{b1:.0f} с…")
        part = E.CACHE_DIR / f"{key}.hole.wav"
        try:
            E.run([E.FFMPEG, "-y", "-v", "error", "-ss", f"{a1:.3f}", "-t", f"{b1 - a1:.3f}", "-i", str(audio), "-ac", "1", "-ar", "16000", str(part)])
            # Keep the language of the accepted full-clip pass, not a
            # previous rejected attempt or an isolated hallucinated Cyrillic word.
            own = {"language": a.get("language") or detected}
            if extra.get("multilingual"):
                own["language"] = None
            more = listen(part, initial_prompt=None, vad_filter=False, **own)
            more = [{**w, "s": round(w["s"] + a1, 3), "e": round(w["e"] + a1, 3)} for w in more if len(E.norm(w["text"])) <= 30]
            more = [w for w in more if a0 - 0.1 <= w["s"] < b0 - 0.05]
            if more and not E.heard_badly(more, [], 0):
                words = sorted(words + more, key=lambda w: w["s"])
        except Exception:
            traceback.print_exc()
        finally:
            part.unlink(missing_ok=True)
    if not env:
        try:
            env = E.voice_envelope(audio)
        except Exception:
            env = []
    words=E.filter_asr_words(words, a["language"], inside)
    cache.write_text(json.dumps({"words": words, "env": env}, ensure_ascii=False), encoding="utf-8")
    try:
        audio.unlink()
    except OSError:
        pass
    w2, note = maybe_align(cid, a, words, str(vocals) if vocals.exists() else "", start, duration)
    emit(id=cid, type="result", words=w2, env=env, align_note=note, **files())


def _vkey(song, start, duration):
    import hashlib
    st = Path(song).stat()
    return hashlib.md5(json.dumps([str(song), st.st_size, st.st_mtime, round(start, 2), round(duration, 2), "v1"]).encode()).hexdigest()


def cmd_separate(cid, a):
    """Відділити голос заздалегідь (поки людина пише текст) — потім розпізнавання почнеться одразу."""
    song, start, duration = a["song"], float(a["start"]), float(a["duration"])
    vk = _vkey(song, start, duration)
    vocals = E.CACHE_DIR / f"{vk}.vocals.wav"
    if vocals.exists() or FAKE:
        emit(id=cid, type="result", ready=True, cached=vocals.exists())
        return
    E.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmpv = E.CACHE_DIR / f"{vk}.part.wav"
    separate(cid, song, start, duration, tmpv)
    os.replace(tmpv, vocals)
    tmpm = Path(str(tmpv).replace(".part.wav", ".music.part.wav"))
    if tmpm.exists():
        os.replace(tmpm, E.CACHE_DIR / f"{vk}.music.wav")
    emit(id=cid, type="result", ready=True, cached=False)


def cmd_models(cid, a):
    """Які моделі вже є на комп'ютері (для роботи без інтернету)."""
    out = {}
    for name in ("small", "medium", "large-v3-turbo"):
        ok = False
        if not FAKE:
            try:
                from faster_whisper.utils import download_model
                ok = bool(download_model(name, local_files_only=True))
            except Exception:
                ok = False
        out[name] = ok or (FAKE and name == "small")
    try:
        out["htdemucs"] = demucs_places()[0]
    except Exception:
        out["htdemucs"] = False
    emit(id=cid, type="result", models=out)


def main():
    emit(type="hello", pid=os.getpid())
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            a = json.loads(line)
        except ValueError:
            continue
        cid = a.get("id")
        try:
            if a["cmd"] == "prepare":
                cmd_prepare(cid, a)
            elif a["cmd"] == "recognize":
                cmd_recognize(cid, a)
            elif a["cmd"] == "separate":
                cmd_separate(cid, a)
            elif a["cmd"] == "models":
                cmd_models(cid, a)
        except Exception as e:
            traceback.print_exc()
            msg = str(e) or e.__class__.__name__
            if isinstance(e, ModuleNotFoundError):
                msg = f"Не встановлена бібліотека {e.name}. {E.FIX_HINT}"
            emit(id=cid, type="error", message=msg[:400], details=traceback.format_exc()[-3000:])


if __name__ == "__main__":
    main()
