# -*- coding: utf-8 -*-
"""
Рушій автомонтажу (без вікна): розпізнавання пісні, фрази, стилі й анімації тексту,
монтаж кількох відео з переходами, прев'ю-проксі та фінальний експорт через FFmpeg.
"""
MODULE_VERSION = "123"          # має збігатися з версією app.py
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Avtomontazh"
CACHE_DIR = DATA_DIR / "cache"
# програма, поставлена інсталятором, тримає моделі у своїй папці — там, де її поставили, а не на диску C
MODELS_DIR = APP_DIR / "models"
if MODELS_DIR.is_dir():
    os.environ.setdefault("HF_HOME", str(MODELS_DIR / "hf"))
    os.environ.setdefault("TORCH_HOME", str(MODELS_DIR / "torch"))
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")      # справжні файли замість посилань: папку можна копіювати
FONTS_DIR = APP_DIR / "fonts"
# не показувати чорні вікна ffmpeg + пріоритет «нижче звичайного»: під час рендера ноутбук не гальмує
NO_WINDOW = (0x08000000 | 0x00004000) if os.name == "nt" else 0

FORMATS = {
    "vertical": (1080, 1920, "Вертикальне 9:16 (Reels, TikTok, Shorts)"),
    "horizontal": (1920, 1080, "Горизонтальне 16:9 (YouTube)"),
    "square": (1080, 1080, "Квадрат 1:1"),
}

TRANSITIONS = [
    ("cut", "Різка склейка"), ("fade", "Плавний перехід"), ("dissolve", "Розчинення"),
    ("fadeblack", "Через чорне"), ("fadewhite", "Через біле"), ("hblur", "Розмиття"),
    ("zoomin", "Наближення"), ("slideleft", "Зсув вліво"), ("slideup", "Зсув вгору"),
    ("smoothleft", "М'який зсув"), ("wipeleft", "Шторка"), ("circleopen", "Коло"),
    ("radial", "Радіальний"), ("pixelize", "Пікселі"),
]

ANIMATIONS = [
    ("fade", "Плавна поява"), ("slide", "Поява знизу"), ("zoom", "Збільшення"),
    ("blur", "З розмиття"), ("typewriter", "Друкарська машинка"),
    ("words", "Слова по черзі"), ("karaoke", "Підсвітка слова"), ("none", "Без анімації"),
]

DEFAULT_STYLE = {
    "font": "Georgia", "size": 1.0, "spacing": 0.12, "bold": False, "italic": False,
    "uppercase": True, "color": "#FFFFFF", "highlight": "#FFD400",
    "glow_color": "#000000", "glow": 0.45, "glow_size": 1.0,
    "position": 0.5, "animation": "fade", "anim_ms": 300, "max_words": 3,
    "wm_on": True, "wm_text": "MusicL.F.", "wm_opacity": 0.5, "wm_size": 1.0,
}

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"}


# ===================================================================== tools ==
def find_tool(name):
    exe = name + (".exe" if os.name == "nt" else "")
    local = APP_DIR / "bin" / exe
    if local.exists():
        return str(local)
    return shutil.which(name)


# що порадити, коли чогось бракує: готова програма збирається наново, стара копія — доставляє своє через install.bat
FIX_HINT = ("Запусти AvtomontazhSetup.exe ще раз і вибери ту саму папку: він доставить те, чого бракує." if (APP_DIR / "installed.txt").exists()
            else "Запусти install.bat ще раз.")
FFMPEG = find_tool("ffmpeg")
FFPROBE = find_tool("ffprobe")


def run(cmd, cwd=None):
    return subprocess.run([str(c) for c in cmd], check=True, cwd=cwd,
                          capture_output=True, creationflags=NO_WINDOW)


_dur_cache = {}


def media_duration(path):
    key = (str(path), Path(path).stat().st_mtime)
    if key not in _dur_cache:
        out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=duration",
                              "-of", "json", str(path)], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", creationflags=NO_WINDOW).stdout
        dur = 0.0
        try:
            info = json.loads(out or "{}")
            vals = [info.get("format", {}).get("duration")] + [s.get("duration") for s in info.get("streams", [])]
            for v in vals:
                try:
                    dur = max(dur, float(v))
                except (TypeError, ValueError):
                    pass
        except ValueError:
            pass
        if dur <= 0:                          # останній варіант: прочитати файл до кінця
            r = subprocess.run([FFMPEG, "-v", "error", "-stats", "-i", str(path), "-f", "null", "-"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               creationflags=NO_WINDOW)
            m = re.findall(r"time=(\d+):(\d+):([\d.]+)", r.stderr)
            if m:
                h, mi, s = m[-1]
                dur = int(h) * 3600 + int(mi) * 60 + float(s)
        if dur <= 0:
            return 0.0                        # не кешуємо невдачу
        _dur_cache[key] = dur
    return _dur_cache[key]


# ===================================================================== audio ==
def load_pcm(path, sr, channels, start=0.0, duration=0.0):
    import numpy as np
    cmd = [FFMPEG, "-v", "error", "-ss", f"{start:.3f}", "-i", str(path)]
    if duration > 0:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-vn", "-f", "f32le", "-ac", str(channels), "-ar", str(sr), "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True, creationflags=NO_WINDOW).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, channels).T.copy()


def save_wav(path, data, sr):
    import numpy as np
    mono = data.mean(axis=0) if data.ndim == 2 else data
    pcm = (np.clip(mono, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sr)
        f.writeframes(pcm.tobytes())


def waveform_peaks(path, buckets=1500):
    """Пікові значення гучності для малювання хвилі пісні. Раз пораховане лежить на диску: пісня відкривається одразу,
    а не через 2–3 с (раніше весь файл читався й розкодовувався при кожному кліку)."""
    import numpy as np
    keep = None
    try:
        st_ = Path(path).stat()
        keep = CACHE_DIR / "peaks" / (hashlib.sha1(f"{path}|{st_.st_size}|{st_.st_mtime}|{buckets}".encode("utf-8")).hexdigest()[:16] + ".json")
        if keep.exists():
            d = json.loads(keep.read_text(encoding="utf-8"))
            return d["p"], d["d"]
    except (OSError, ValueError, KeyError):
        pass
    data = load_pcm(path, 8000, 1)[0]
    if data.size == 0:
        return [], 0.0
    n = max(1, data.size // buckets)
    usable = data[: n * (data.size // n)].reshape(-1, n)
    peaks = np.abs(usable).max(axis=1)
    peaks = peaks / (peaks.max() or 1)
    res = [round(float(x), 4) for x in peaks]
    try:                                                  # файл уже розкодовано: одразу рахуємо й решту, що знадобиться для цієї пісні
        _fine_env(path, data)
        _song_features(path, data)
    except Exception:
        pass
    if keep:
        try:
            keep.parent.mkdir(parents=True, exist_ok=True)
            keep.write_text(json.dumps({"p": res, "d": data.size / 8000}), encoding="utf-8")
        except OSError:
            pass
    return res, data.size / 8000


FINE = 200                                               # відліків хвилі за секунду — для збільшеного вигляду шматка


def _fine_env(path, data=None):
    """Дрібна хвиля всієї пісні (байт на 5 мс), збережена на диску: збільшений шматок малюється без розкодовування файлу."""
    import numpy as np
    st_ = Path(path).stat()
    f = CACHE_DIR / "peaks" / (hashlib.sha1(f"fine|{path}|{st_.st_size}|{st_.st_mtime}".encode("utf-8")).hexdigest()[:16] + ".npy")
    if f.exists():
        try:
            return np.load(f)
        except Exception:
            pass
    x = load_pcm(path, 8000, 1)[0] if data is None else data
    k = 8000 // FINE
    pk = np.clip(np.abs(x[: k * (x.size // k)].reshape(-1, k)).max(axis=1) * 255, 0, 255).astype(np.uint8)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        np.save(f, pk)
    except OSError:
        pass
    return pk


def song_ready(path):
    """Готує пісню наперед: хвиля, дрібна хвиля й дані для пошуку приспіву. True — довелося рахувати."""
    st_ = Path(path).stat()
    name = lambda k, ext: CACHE_DIR / "peaks" / (hashlib.sha1(f"{k}{path}|{st_.st_size}|{st_.st_mtime}".encode("utf-8")).hexdigest()[:16] + ext)
    if name("fine|", ".npy").exists():
        return False
    data = load_pcm(path, 8000, 1)[0]
    if data.size:
        _fine_env(path, data)
        _song_features(path, data)
        waveform_peaks(path, 600)
    return True


def range_peaks(path, a, b, n):
    """Хвиля шматка a–b приблизно з n стовпчиків, 0..1."""
    import numpy as np
    x = _fine_env(path)[int(a * FINE):max(int(a * FINE) + 1, int(b * FINE))].astype(np.float32)
    if not x.size:
        return []
    k = max(1, x.size // n)
    pk = x[: k * (x.size // k)].reshape(-1, k).max(axis=1)
    return (pk / (float(pk.max()) or 1.0)).round(3).tolist()


def separate_vocals(song, start, duration, out_wav, log=print):
    import torch
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    torch.set_num_threads(os.cpu_count() or 4)
    log("Завантажую модель відділення голосу…")
    model = get_model("htdemucs")
    model.eval()
    mix = torch.from_numpy(load_pcm(song, model.samplerate, model.audio_channels, start, duration))
    ref = mix.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    log("Відділяю голос від музики… (це найдовший крок)")
    with torch.no_grad():
        sources = apply_model(model, ((mix - mean) / std)[None], device="cpu",
                              split=True, overlap=0.25, progress=False)[0]
    vocals = (sources[model.sources.index("vocals")] * std + mean).numpy()
    save_wav(out_wav, vocals, model.samplerate)


def transcribe(audio, model_name, language, prompt, use_vad, log=print, progress=None, total=None):
    from faster_whisper import WhisperModel

    log(f"Завантажую модель розпізнавання «{model_name}»… (перший раз — довго, вона качається)")
    model = WhisperModel(model_name, device="cpu", compute_type="int8",
                         cpu_threads=os.cpu_count() or 4)
    log("Розпізнаю слова…")
    segments, _ = model.transcribe(
        str(audio), language=language or None, word_timestamps=True, beam_size=5,
        condition_on_previous_text=False, initial_prompt=prompt or None,
        vad_filter=use_vad, vad_parameters={"min_silence_duration_ms": 1000})
    words = []
    for seg in segments:
        for w in seg.words or []:
            words.append({"text": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)})
        log(f"Розпізнано: {seg.text.strip()}")
        if progress and total:
            progress(min(1.0, seg.end / total))
    return words


def fake_words(duration, lyrics):
    """Тестовий режим без моделей (AVT_FAKE_ASR=1)."""
    toks = [t["text"] for t in parse_lyrics(lyrics)] or "це тестовий текст для перевірки програми".split()
    words, t, i = [], 0.4, 0
    while t < duration - 0.6:
        words.append({"text": toks[i % len(toks)], "s": round(t, 2), "e": round(t + 0.4, 2)})
        t += 0.5 if (i + 1) % 4 else 1.3
        i += 1
    return words


def recognize(song, start, duration, model="medium", language="", lyrics="",
              separate=True, log=print, fresh=False, progress=None, stage=None):
    """Повертає список слів з таймінгами (відносно start). Результат кешується."""
    st = Path(song).stat()
    inside = lyrics_inside(lyrics, start, duration)
    language = pick_language(language, inside)
    key = hashlib.md5(json.dumps([str(song), st.st_size, st.st_mtime, round(start, 2),
                                  round(duration, 2), model, language, separate, inside, "asr10"]).encode()).hexdigest()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f"{key}.words.json"
    if os.environ.get("AVT_FAKE_ASR"):
        import time
        for st in ("separate", "recognize"):
            if stage:
                stage(st)
            for k in range(10):
                time.sleep(0.15)
                if progress:
                    progress((k + 1) / 10)
        return fake_words(duration, lyrics)
    if cache.exists() and not fresh:
        log("Ця пісня вже розпізнавалась — беру збережений результат.")
        return json.loads(cache.read_text(encoding="utf-8"))
    audio = CACHE_DIR / f"{key}.wav"
    if stage:
        stage("separate")
    if separate:
        separate_vocals(song, start, duration, audio, log)
    else:
        save_wav(audio, load_pcm(song, 16000, 1, start, duration), 16000)
    if stage:
        stage("recognize")
    prompt = " ".join(lyrics.split())[:200]
    words = filter_asr_words(transcribe(audio, model, language, prompt, separate, log, progress, duration), language, inside)
    cache.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
    try:
        audio.unlink()
    except OSError:
        pass
    return words


# ====================================================================== text ==
PUNCT = re.compile(r"[.,;:«»\"“”„…()\[\]]+")


def display(word):
    return PUNCT.sub("", word).strip()


def norm(word):
    return re.sub(r"[\W_]+", "", word.lower()).replace("ё", "е")


BRK = re.compile(r"[,.;:!?…—–)»”\"]+$")                 # після такого слова фразу природно розділити


def clean_words(words, max_len=1.2):
    out, prev_s = [], 0.0
    for w in words:
        text = display(w["text"])
        if not norm(text):
            continue
        s, e = float(w["s"]), float(w["e"])
        s = max(s, prev_s, e - max_len)
        e = max(e, s + 0.08)
        out.append({"text": text, "s": s, "e": e, "line": w.get("line"), "p": w.get("p", 1.0),
                    **({"miss": True} if w.get("miss") else {}), **({"back": True} if w.get("back") else {}),
                    **({"brk": True} if w.get("brk") or BRK.search(w["text"]) else {}),
                    **({"icon": w["icon"]} if w.get("icon") else {})})
        prev_s = s
    return out


def parse_lyrics(text):
    """Текст пісні → слова. Слова в (дужках) — підпевка/бек-вокал: їх показуємо дрібніше і вони не перебивають
    основний текст. [Приспів], [Куплет] — службові позначки, пропускаються."""
    tokens = []
    for li, line in enumerate(text.splitlines()):
        line = line.split("//", 1)[0]                    # «рядок // переклад» — переклад не співається
        line = re.sub(r"\[.*?\]", " ", line)
        depth = 0
        for word in line.split():
            opens, closes = word.count("("), word.count(")")
            back = depth > 0 or opens > 0
            depth = max(0, depth + opens - closes)
            icon = next((ic for ch, ic in ICONS.items() if ch in word), None)
            if icon:                                     # «любов❤️» — слово + значок біля нього на відео
                word = "".join(ch for ch in word if ch not in ICONS and ch not in "\ufe0f\u200d")
            if norm(word):
                tokens.append({"text": display(word), "line": li, **({"back": True} if back else {}),
                               **({"brk": True} if BRK.search(word) else {}),
                               **({"icon": icon} if icon else {})})
            elif icon and tokens and tokens[-1]["line"] == li:
                tokens[-1]["icon"] = icon                # окремий значок після слова — до попереднього слова
    return tokens


ICONS = {"❤": "heart", "♥": "heart", "💖": "heart", "💗": "heart", "💕": "heart", "💔": "heart", "😍": "heart",
         "⭐": "star", "🌟": "star", "★": "star", "✨": "sparkle", "🔥": "flame"}


def _alike(a, b, _c={}):
    """Чи це те саме слово з поправкою на помилку розпізнавання: 1 — однакові, 0.6 — схожі, 0 — різні."""
    if a == b:
        return 1.0
    if not a or not b or len(a) < 4 or len(b) < 4 or abs(len(a) - len(b)) > 3:
        return 0.0
    k = (a, b)
    if k not in _c:
        if len(_c) > 200000:
            _c.clear()
        _c[k] = 0.6 if difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.7 else 0.0
    return _c[k]


def _line_ends(L, total=None):
    """Коли доспівано кожен рядок: [(час, слів)] → [кінець]. Наступний рядок починається пізніше, якщо між ними пауза."""
    pace = sorted((L[i + 1][0] - L[i][0]) / max(1, L[i][1]) for i in range(len(L) - 1))
    pace = max(0.2, min(1.5, pace[len(pace) // 2])) if pace else 0.4
    return [min(L[i + 1][0] if i + 1 < len(L) else (total or 1e9), L[i][0] + max(1.2, 0.4 + 1.05 * pace * L[i][1])) for i in range(len(L))]


def _word_times(toks, times):
    """Приблизний час кожного слова: рядок відомий з LRC, слова всередині — рівномірно."""
    n = {}
    for t in toks:
        n[t["line"]] = n.get(t["line"], 0) + 1
    order = sorted((times[li], li) for li in n if li in times)
    ends = dict(zip((li for _, li in order), _line_ends([(t, n[li]) for t, li in order])))
    out, k, last = [], 0, None
    for t in toks:
        li = t["line"]
        k = k + 1 if li == last else 0
        last = li
        out.append(times[li] + (ends[li] - times[li]) * k / n[li] if li in ends else None)
    return out


def lines_in(text, start, duration, total=0.0):
    """Для сторінки пісні: кожен рядок тексту з часом і тим, чи звучить він у шматку — in, part (частково) або out."""
    times, raw = lrc_times(text), (text or "").splitlines()
    rows = [{"i": i, "t": times.get(i), "text": clean_lyrics_text(ln)} for i, ln in enumerate(raw)]
    rows = [r for r in rows if r["text"]]
    L = sorted((r["t"], len(r["text"].split()), r["i"]) for r in rows if r["t"] is not None)
    if len(L) < 3:
        return {"timed": False, "rows": rows}
    ends, a, b = dict(zip((x[2] for x in L), _line_ends([(x[0], x[1]) for x in L], total))), float(start), float(start) + float(duration)
    for r in rows:
        t, e = r["t"], ends.get(r["i"])
        r["st"] = "out" if t is None or t > b - 0.3 or e < a + 0.4 else "in" if t >= a - 0.15 and e <= b + 0.35 else "part"
    return {"timed": True, "rows": rows}


def crop_lyrics(text, recognized, song_start=0.0, duration=0.0):
    """Залишає з тексту цілої пісні лише те, що співають у вибраному шматку. Кількість рядків не змінюється
    (решта стає порожньою), тому номери рядків, час LRC і переклад лишаються на місці.
    Шукає найкращий збіг підряд; якщо є час рядків, дивиться лише поруч із шматком — приспів береться саме той."""
    toks = parse_lyrics(text or "")
    rec = [norm(w["text"]) for w in recognized or []]
    rec = [x for x in rec if x]
    if len(toks) < 8 or not rec:
        return text
    times = lrc_times(text)
    lines = (text or "").splitlines()
    ok = [True] * len(toks)
    if len(times) >= 3 and duration:
        near = {li for li, t in times.items() if song_start - 14 <= t <= song_start + duration + 6}
        if near:
            lo, hi = min(near), max(near)
            ok = [lo <= t["line"] <= hi for t in toks]
    elif len(toks) <= len(rec) * 1.3 + 4:                # вставлено текст лише цього шматка
        return text
    b = [norm(t["text"]) for t in toks]
    n, m = len(rec), len(b)
    prev, best = [(0.0, 0, 0)] * (m + 1), (0.0, 0, 0, 0, 0)   # (бали, звідки в тексті, звідки у співі)
    for i in range(1, n + 1):
        cur = [(0.0, 0, i)] * (m + 1)
        for j in range(1, m + 1):
            if not ok[j - 1]:
                continue
            sim = _alike(rec[i - 1], b[j - 1])
            d = prev[j - 1]
            ds = d[0] + (2.0 * sim if sim else -0.7)
            c = (ds, d[1], d[2]) if d[0] > 0 else (ds, j - 1, i - 1)
            if prev[j][0] - 0.5 > c[0]:
                c = (prev[j][0] - 0.5, prev[j][1], prev[j][2])
            if cur[j - 1][0] - 0.5 > c[0]:
                c = (cur[j - 1][0] - 0.5, cur[j - 1][1], cur[j - 1][2])
            cur[j] = c if c[0] > 0 else (0.0, j, i)
            if cur[j][0] > best[0]:
                best = (cur[j][0], cur[j][1], j, cur[j][2], i)
        prev = cur
    score, j0, j1, i0, i1 = best
    if score < max(4.0, 0.3 * n):                         # справді інша пісня — хай вирішує align_lyrics
        return text
    # слова, почуті на краях, але не впізнані: добираємо стільки ж слів тексту
    back, fwd = i0, n - i1
    while back > 0 and j0 > 0 and ok[j0 - 1]:
        head_t = times.get(toks[j0]["line"]) if toks[j0 - 1]["line"] != toks[j0]["line"] else None
        if head_t is not None and duration and head_t - song_start < 1.0:
            break                                         # шматок починається цим рядком: хвіст попереднього на екрані не потрібен
        j0 -= 1
        back -= 1
    while fwd > 0 and j1 < m and ok[j1]:
        j1 += 1
        fwd -= 1
    if len(times) >= 3 and duration:                      # рядок є в шматку за часом бази, хоч розпізнавання його не почуло
        at = _word_times(toks, times)
        # кінець шматка посеред рядка: беремо лише слова, які встигають прозвучати, а не весь рядок
        while j1 < m and ok[j1] and at[j1] is not None and at[j1] < song_start + duration - 0.15 \
                and (toks[j1]["line"] == toks[j1 - 1]["line"] or times.get(toks[j1]["line"], 1e9) < song_start + duration - 1.0):
            j1 += 1
        while j0 > 0 and ok[j0 - 1] and times.get(toks[j0 - 1]["line"], -1e9) >= song_start - 0.1:
            j0 -= 1
        k = j0                                             # хвіст попереднього рядка в першу секунду лише заважає: починаємо з цілого рядка
        while k < j1 and toks[k]["line"] == toks[j0]["line"]:
            k += 1
        if k < j1 and times.get(toks[j0]["line"], 1e9) < song_start - 0.1 and times.get(toks[k]["line"], 1e9) - song_start < 1.0:
            j0 = k
        t0 = times.get(toks[j0]["line"])
        while t0 is not None and t0 >= song_start - 0.1 and j0 > 0 and toks[j0 - 1]["line"] == toks[j0]["line"]:
            j0 -= 1                                      # рядок починається вже в шматку — беремо його цілим
    keep = {}
    for t in toks[j0:j1]:
        keep[t["line"]] = keep.get(t["line"], 0) + 1
    full = {}
    for t in toks:
        full[t["line"]] = full.get(t["line"], 0) + 1
    out = []
    first, last = toks[j0]["line"], toks[j1 - 1]["line"]
    for li, ln in enumerate(lines):
        if li not in keep:
            out.append("")
        elif keep[li] == full[li]:
            out.append(ln)
        else:                                             # рядок потрапив у шматок не весь
            head = re.match(r"^\s*(\[[^\]]*\]\s*)*", ln).group(0) if li != first else ""     # початок відрізано — час рядка вже не підходить
            body, _, tr = re.sub(r"\[.*?\]", " ", ln).partition("//")
            ws = [w for w in body.split() if norm(w)]
            if li == first and li == last:
                k = next(i for i, t in enumerate(toks) if t["line"] == li)
                ws = ws[j0 - k:j1 - k]
            elif li == first:
                ws = ws[-keep[li]:]
            else:
                ws = ws[:keep[li]]
            out.append(head + " ".join(ws) + (" //" + tr if tr else ""))
    return "\n".join(out)


def lyrics_inside(text, start, duration):
    """Рядки, які звучать у шматку (за часом LRC); без часу — увесь текст."""
    times, lines = lrc_times(text), (text or "").splitlines()
    if len(times) >= 3 and duration:
        near = [li for li, t in times.items() if start - 3 <= t <= start + duration]
        if near:
            return clean_lyrics_text("\n".join(lines[min(near):max(near) + 1]))
    return clean_lyrics_text(text)


# English recognition requires words, not just Latin letters: Polish,
# German, Spanish and French also use the Latin alphabet.
_EN_MARKERS = set("i you your yours me my mine we our they their them he she his her it its the and but when where what why how who which with without from into over under through never ever always still just can could would should will might must don't can't won't isn't aren't not am is was were are have has had been did does".split())
_CYR_RE = re.compile(r"[а-яіїєґё]", re.I)
_LAT_RE = re.compile(r"[a-z]", re.I)
CYR_LANGS = {"uk", "ru", "be", "bg", "sr", "mk", "kk"}


def mixed_lyrics(text):
    t = clean_lyrics_text(text)
    cyr, lat = len(_CYR_RE.findall(t)), len(_LAT_RE.findall(t))
    return min(cyr, lat) >= 8 and min(cyr, lat) >= .15 * (cyr + lat)


def lyrics_language(text):
    """Conservative language evidence in the lyric text, not a guess from its alphabet."""
    t = clean_lyrics_text(text).lower().replace("’", "'")
    cyr, lat = len(_CYR_RE.findall(t)), len(_LAT_RE.findall(t))
    if mixed_lyrics(t):
        return ""
    if cyr >= 12 and lat <= .08 * cyr:
        uk, ru = len(re.findall(r"[іїєґ]", t)), len(re.findall(r"[ыэъё]", t))
        return "uk" if uk >= 2 and uk > 4 * ru else "ru" if ru >= 2 and ru > 4 * uk else ""
    if lat >= 8 and cyr <= .08 * lat:
        tokens = re.findall(r"[a-z]+(?:'[a-z]+)?", t)
        hits = [w for w in tokens if w in _EN_MARKERS]
        distinct = set(hits)
        # Short lines (e.g. "I ... you") only count with English-specific
        # pronouns/contractions; never equate every Latin text with English.
        strong = distinct & {"you", "your", "my", "the", "with", "don't", "can't", "won't", "we", "they", "she", "he", "what", "where"}
        if len(distinct) >= 2 and strong and len(hits) >= max(2, len(tokens) * .19) and len(tokens) >= 3:
            return "en"
    return ""


def pick_language(chosen, inside):
    """A reliable sung-text language beats the global preference; ambiguous
    Latin texts fall back to detection rather than being declared English."""
    t = clean_lyrics_text(inside)
    own = lyrics_language(t)
    if mixed_lyrics(t):
        return ""
    if own:
        return own
    cyr, lat = len(_CYR_RE.findall(t)), len(_LAT_RE.findall(t))
    if not chosen or cyr + lat < 15:
        return chosen or ""
    if chosen in CYR_LANGS and lat > .2 * (cyr + lat):
        return ""
    if chosen not in CYR_LANGS and cyr > .2 * (cyr + lat):
        return ""
    return chosen


# Exact stock outro sentences that Whisper may insert into instrumental
# passages. Do not remove ordinary words or lines present in the reference.
_ASR_OUTROS = tuple(tuple(x.split()) for x in (
    "дякую за перегляд", "спасибо за просмотр", "thanks for watching",
    "thank you for watching", "дякуємо за перегляд"
))


def filter_asr_words(words, language="", reference=""):
    """Remove canned hallucinations and Cyrillic intrusions when English is
    explicitly selected or supported by the provided text. Preserve timings,
    user-supplied bilingual lyrics and actual matching outro lines."""
    ref = [norm(t["text"]) for t in parse_lyrics(reference or "")]
    refset = set(ref)
    en_only=language=="en" and not mixed_lyrics(reference)
    def in_reference(seq):
        return any(ref[j:j+len(seq)] == list(seq) for j in range(max(0, len(ref)-len(seq)+1)))
    out = []
    for w in words or []:
        text = w.get("text", "")
        token = norm(text)
        if not token:
            continue
        if en_only and _CYR_RE.search(text) and not _LAT_RE.search(text) and token not in refset:
            continue
        out.append(w)
    norms = [norm(w.get("text", "")) for w in out]
    kept, i = [], 0
    while i < len(out):
        drop = 0
        for seq in _ASR_OUTROS:
            if norms[i:i+len(seq)] != list(seq) or in_reference(seq):
                continue
            part = out[i:i+len(seq)]
            if all(float(b["s"]) - float(a["e"]) <= 1.5 for a,b in zip(part, part[1:])):
                drop = len(seq);break
        if drop:
            i += drop
        else:
            kept.append(out[i]);i += 1
    return kept


def lyrics_hint(text, start, duration):
    """Підказка для розпізнавання: рядки пісні ПЕРЕД шматком. Модель вважає підказку вже записаним текстом, тому
    самих рядків шматка в ній бути не повинно — інакше вона вирішує, що їх уже записано, і нічого не чує."""
    times, lines = lrc_times(text), (text or "").splitlines()
    clean = lambda ln: " ".join(clean_lyrics_text(ln).split())
    if len(times) >= 3:
        inside = {" ".join(map(norm, clean(lines[li]).split())) for li, t in times.items() if start - 3 <= t <= start + duration + 1}
        before = [clean(lines[li]) for li, t in sorted(times.items(), key=lambda x: x[1]) if t < start - 3]
        before = [ln for ln in before if " ".join(map(norm, ln.split())) not in inside]
        return " ".join(before[-4:])[-300:]
    return clean(text)[:350]


def silent_holes(words, env, duration, need=3.0):
    """Місця, де голос звучить, а жодного слова не записано: [(початок, кінець)]. Модель часом кидає пісню на пів дорозі
    або пропускає повтор приспіву."""
    segs = vocal_segments(env)[0] if env else []
    if not segs:
        return []
    marks = [(0.0, 0.0)] + sorted((float(w["s"]), min(float(w["e"]), float(w["s"]) + 1.5)) for w in words if norm(w["text"])) + [(float(duration), float(duration))]
    out = []
    for (_, a), (b, _) in zip(marks, marks[1:]):
        if b - a >= need and sum(max(0.0, min(b, y) - max(a, x)) for x, y in segs) >= need:
            out.append((a, b))
    return out


def heard_badly(words, env, duration):
    """Чи схоже, що розпізнавання збилося: голос звучить, а слів майже немає, або те саме слово повторюється без кінця."""
    good = [norm(w["text"]) for w in words or [] if norm(w["text"]) and len(norm(w["text"])) <= 30]
    segs = vocal_segments(env)[0] if env else []
    voiced = sum(b - a for a, b in segs) if segs else (0.0 if env else float(duration) * 0.5)
    if voiced < 3:
        return False
    if len(good) < max(2, 0.45 * voiced):
        return True
    ps = sorted(float(w.get("p", 1.0)) for w in words if norm(w["text"]))
    if len(ps) >= 6 and ps[int(len(ps) * 0.6)] < 0.12:       # модель сама не вірить більшості слів
        return True
    top = max(good.count(x) for x in set(good))
    return len(good) >= 12 and top > 0.6 * len(good)


def crammed(phrases):
    """Чи збито рядки в купу: кілька фраз поспіль миготять швидше, ніж можна заспівати. Повертає час такого місця або None."""
    run = 0
    for i, ph in enumerate(phrases):
        n = len([w for w in ph["words"] if norm(w.get("text", ""))])
        d = float(ph["end"]) - float(ph["start"])
        run = run + 1 if n >= 2 and d < 0.115 * n or d <= 0 else 0
        if d <= 0 or run >= 3:
            return float(phrases[i - run + 1 if run else i]["start"])
    return None


def _anchor_pairs(a, b, far=None):
    """Пари (i, j) однакових або схожих слів у двох списках, по порядку, з найбільшою загальною вагою. Слова поспіль
    важать більше за розкидані. far(i, j) — чи стоїть слово далеко від свого часу в базі: так однакові приспіви
    не плутаються між собою."""
    n, m = len(a), len(b)
    if not n or not m:
        return []
    if n * m > 1500000:                                   # дуже довга пісня: швидкий спосіб
        return [(q.a + k, q.b + k, 1.0) for q in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() for k in range(q.size)]
    ROW = 0.25                                            # надбавка, коли попереднє слово теж знайшлося поруч
    S = [[0.0] * (m + 1) for _ in range(n + 1)]
    M = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        ai, Si, Sn, Mi, Mn = a[i], S[i], S[i + 1], M[i], M[i + 1]
        for j in range(m - 1, -1, -1):
            best = Sn[j] if Sn[j] >= Si[j + 1] else Si[j + 1]
            sim = _alike(ai, b[j])
            if sim:
                v = sim * (1 + 0.05 * len(b[j])) * (0.4 if far and far(i, j) else 1.0)
                v += max(Sn[j + 1], Mn[j + 1] + ROW if Mn[j + 1] else 0.0)
                Mi[j] = v
                if v > best:
                    best = v
            Si[j] = best
    out, i, j, run = [], 0, 0, False
    while i < n and j < m:
        if M[i][j] and (run or M[i][j] >= S[i][j] - 1e-9):
            out.append((i, j, _alike(a[i], b[j])))
            i, j = i + 1, j + 1
            run = i < n and j < m and M[i][j] and M[i][j] + ROW >= S[i][j]
        elif S[i + 1][j] >= S[i][j + 1]:
            i, run = i + 1, False
        else:
            j, run = j + 1, False
    return out


def align_lyrics(recognized, lyrics, log=print, rel=None, total=None):
    """Час кожного слова тексту. rel — {рядок: час початку в шматку} з бази текстів (LRC), якщо він відомий:
    на нього стають рядки, початку яких розпізнавання не почуло."""
    a = [norm(w["text"]) for w in recognized]
    b = [norm(w["text"]) for w in lyrics]
    times = [None] * len(lyrics)
    conf = [0.3] * len(lyrics)                  # слово тексту, яке не знайшлось у співі, — під питанням
    miss = [True] * len(lyrics)

    def take(i, j, sim=1.0):
        times[j] = (recognized[i]["s"], recognized[i]["e"])
        p_ = float(recognized[i].get("p", 1.0))
        conf[j] = p_ if sim == 1 else min(0.6, p_)       # схоже слово: час справжній, літери почуто з помилкою
        miss[j] = False
    # де кожне слово має звучати за базою: рядок — від свого часу, слова всередині — приблизно
    due = [None] * len(b)
    if rel:
        k_ = 0
        for j, w in enumerate(lyrics):
            k_ = 0 if j == 0 or lyrics[j - 1]["line"] != w["line"] else k_ + 1
            if w["line"] in rel:
                due[j] = rel[w["line"]] + 0.3 * k_
    pairs = _anchor_pairs(a, b, (lambda i, j: due[j] is not None and abs(recognized[i]["s"] - due[j]) > 4.5) if rel else None)
    for i, j, sim in pairs:
        take(i, j, sim)
    matched = len(pairs)
    # між знайденими словами: якщо слів приблизно порівну, почуте — це вони ж, лише перекручені
    cuts = [(-1, -1)] + [(i, j) for i, j, _ in pairs] + [(len(a), len(b))]
    for (ia, ja), (ib, jb) in zip(cuts, cuts[1:]):
        ni, nj = ib - ia - 1, jb - ja - 1
        if not ni or not nj or nj > 2.5 * ni + 1:
            continue
        s, e = recognized[ia + 1]["s"], recognized[ib - 1]["e"]
        like = difflib.SequenceMatcher(None, "".join(a[ia + 1:ib]), "".join(b[ja + 1:jb]), autojunk=False).ratio()
        if rel and like < 0.4 and nj >= 4:                # почуто зовсім інше: час рядків із бази надійніший за такі здогадки
            continue
        if like >= 0.75:
            miss[ja + 1] = False                          # «хворіли» замість «хворі ми»: принаймні початок почуто там
            conf[ja + 1] = 0.55
        weights = [max(len(x), 1) for x in b[ja + 1:jb]]
        t = s
        for k, wgt in enumerate(weights):
            d = (e - s) * wgt / sum(weights)
            times[ja + 1 + k] = (t, t + d)
            t += d
    ratio = matched / max(len(lyrics), 1)
    if not any(times) or ratio < 0.25:
        log(f"Текст пісні погано збігається зі співом ({ratio:.0%}) — беру розпізнаний текст.")
        return recognized
    log(f"Збіг тексту пісні зі співом: {ratio:.0%}")
    heads = {}
    for j, w in enumerate(lyrics):
        heads.setdefault(w["line"], j)
    N = len(lyrics)
    base = {}
    if rel:                                               # час рядків із бази, з поправкою на спільний зсув
        ds = sorted(rel[li] - times[j][0] for li, j in heads.items() if li in rel and times[j] and not miss[j])
        ds = [d for d in ds if abs(d) < 3]
        shift = ds[len(ds) // 2] if len(ds) >= 2 else 0.0
        spread = sorted(abs(d - shift) for d in ds)[len(ds) // 2] if len(ds) >= 2 else 0.3
        if spread < 0.6 and abs(shift) < 2:
            base = {li: rel[li] - shift for li in heads if li in rel and (total is None or -0.2 <= rel[li] - shift < total - 0.6)}
    for li, t in sorted(base.items(), key=lambda x: x[1]):
        j = heads[li]
        if times[j] and not miss[j]:
            continue
        before = next((times[k][0] for k in range(j - 1, -1, -1) if times[k] and not miss[k]), -1.0)
        after = next((times[k][0] for k in range(j + 1, N) if times[k] and not miss[k]), 1e9)
        if before < t < after:
            times[j] = (max(0.0, t), max(0.0, t) + 0.12)
            for k in range(j - 1, -1, -1):                # приблизно розставлені слова попереднього рядка сюди не залазять
                if times[k] and miss[k] and times[k][0] >= t:
                    times[k] = None
                elif times[k]:
                    break
    # темп співу в цій пісні: с на літеру (плюс дві умовні на паузу між словами)
    pace = sorted((times[j + 1][0] - times[j][0]) / (len(b[j]) + 2) for j in range(N - 1)
                  if times[j] and times[j + 1] and not miss[j] and not miss[j + 1] and lyrics[j]["line"] == lyrics[j + 1]["line"])
    pace = max(0.03, min(0.12, pace[len(pace) // 2])) if len(pace) >= 4 else 0.06
    need = lambda j: pace * (len(b[j]) + 2)
    known = [j for j in range(N) if times[j]]
    first, last = known[0], known[-1]
    # початок першого й кінець останнього рядка, яких розпізнавання не розчуло: слова мають бути на екрані
    k = first
    while k > 0 and lyrics[k - 1]["line"] == lyrics[first]["line"] and first - k < 10:
        k -= 1
    room = times[first][0]
    if k < first and room > 0.1 * (first - k):
        q = min(1.0, room / sum(need(j) for j in range(k, first)))
        for j in range(first - 1, k - 1, -1):
            times[j] = (max(0.0, times[j + 1][0] - q * need(j)), times[j + 1][0])
        first = k
    while last + 1 < N and lyrics[last + 1]["line"] == lyrics[last]["line"]:
        t0 = max(times[last][1], times[last][0] + need(last)) if miss[last] else times[last][1]
        if total is not None and t0 > total - 0.15:
            break
        times[last + 1] = (t0, t0 + need(last + 1))
        last += 1
    out = []
    for i in range(first, last + 1):
        if times[i] is None:
            j = i
            while times[j] is None:
                j += 1
            prev_s, prev_e, next_s = times[i - 1][0], times[i - 1][1], times[j][0]
            nat = sum(need(k) for k in range(i, j))
            h0 = prev_s + need(i - 1) if miss[i - 1] else min(prev_e, prev_s + 2.5 * need(i - 1))
            gap = next_s - h0
            if gap > 1.5 * nat:                           # місця забагато: слова йдуть звичайним темпом, а не розтягуються на програш
                head = [k for k in range(i, j) if lyrics[k]["line"] == lyrics[i - 1]["line"]]
                tail = [k for k in range(i, j) if k not in head]
                if head and tail or not tail:
                    if not tail and j < N and lyrics[j]["line"] == lyrics[i - 1]["line"]:
                        q = gap / nat                      # усе в одному рядку між двома почутими словами — рівномірно
                    else:
                        q = min(1.5, gap / nat)
                    t = h0
                    for k in head:
                        times[k] = (t, t + q * need(k))
                        t += q * need(k)
                t = next_s
                for k in reversed(tail):
                    times[k] = (t - 1.15 * need(k), t)
                    t -= 1.15 * need(k)
            else:
                t = h0 if gap >= 0.6 * nat else prev_s + (next_s - prev_s) * need(i - 1) / (need(i - 1) + nat)
                q = max(0.05 * (j - i), next_s - t) / nat
                if t != h0:
                    times[i - 1] = (prev_s, t)
                for k in range(i, j):
                    times[k] = (t, t + q * need(k))
                    t += q * need(k)
        s, e = times[i]
        out.append({"text": lyrics[i]["text"], "s": s, "e": e, "line": lyrics[i]["line"], "p": conf[i],
                    **({"brk": True} if lyrics[i].get("brk") else {}),
                    **({"miss": True} if miss[i] else {}), **({"back": True} if lyrics[i].get("back") else {}),
                    **({"icon": lyrics[i]["icon"]} if lyrics[i].get("icon") else {})})
    return out


# ------------------------------------------------------------ точний початок слів --
ENV_HOP = 0.01           # крок огинаючої гучності голосу, с


def voice_envelope(wav_path, hop=ENV_HOP):
    """Гучність голосу (дБ) кожні 10 мс — щоб знати, де слово справді починає звучати."""
    import wave
    import numpy as np
    with wave.open(str(wav_path), "rb") as w:
        sr, n, ch, sw = w.getframerate(), w.getnframes(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(n)
    if sw != 2:
        return []
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    h = max(1, int(sr * hop))
    m = len(x) // h
    if m < 3:
        return []
    fr = (x[:m * h].reshape(m, h) ** 2).mean(axis=1)
    fr = np.convolve(fr, np.ones(2) / 2, mode="same")          # вікно ~20 мс
    db = 10 * np.log10(fr + 1e-10)
    return [round(float(v), 1) for v in db]


def vocal_segments(env, hop=ENV_HOP):
    """Де саме звучить голос: відрізки [початок, кінець] у секундах.
    env — гучність ВІДОКРЕМЛЕНОГО голосу (без музики), тому в програшах там тиша."""
    if not env or len(env) < 20:
        return [], None
    srt = sorted(env)
    floor = srt[int(len(srt) * 0.10)]
    loud = srt[int(len(srt) * 0.95)]
    if loud - floor < 10:                                       # голос не відрізнити від тиші
        return [], None
    on = floor + max(9.0, 0.32 * (loud - floor))               # поріг «голос почався»
    off = on - 4.0                                              # поріг «голос закінчився» (гістерезис)
    segs, cur, voiced = [], None, False
    for i, v in enumerate(env):
        if not voiced and v >= on:
            voiced, cur = True, i
        elif voiced and v < off:
            voiced = False
            segs.append([cur, i])
    if voiced:
        segs.append([cur, len(env)])
    merged = []
    for a, b in segs:                                           # зливаємо дрібні розриви між складами
        if merged and a - merged[-1][1] <= 15:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    merged = [[a * hop, b * hop] for a, b in merged if (b - a) >= 6]
    return merged, {"on": on, "off": off}


LINE_LEAD = -0.04         # рядок на екрані — на мить раніше за голос: так його встигають прочитати


def borrow_repeats(words, env, hop=ENV_HOP):
    """Рядок, що повторюється (приспів), співають майже однаково. Якщо в одному з повторів слова почуто погано,
    їхній час береться з того повтору, який почуто чітко: знаходимо, наскільки зсунута та сама мелодія голосу,
    і переносимо звідти лише невпевнені слова. Чітко почуті слова не чіпаємо."""
    if not env or not words:
        return words
    lines = {}
    for i, w in enumerate(words):
        if w.get("line") is not None:
            lines.setdefault(w["line"], []).append(i)
    groups = {}
    for ln, idx in lines.items():
        key = tuple(norm(words[i]["text"]) for i in idx)
        if len(key) >= 3:
            groups.setdefault(key, []).append(idx)
    sure = lambda w: not w.get("miss") and float(w.get("p") or 1.0) >= 0.5
    out = [dict(w) for w in words]
    for g in groups.values():
        if len(g) < 2:
            continue
        rate = lambda idx: sum(sure(words[i]) for i in idx) / len(idx)
        src = max(g, key=rate)
        if rate(src) < 0.75:
            continue
        for idx in g:
            weak = [k for k, i in enumerate(idx) if not sure(words[i])]
            if idx is src or not weak or rate(idx) > rate(src) - 0.2:
                continue
            a0, a1 = float(words[src[0]]["s"]), float(words[src[-1]]["e"])
            k0, k1 = int(a0 / hop), min(len(env), int(a1 / hop))
            A = env[k0:k1]
            if len(A) < 40:
                continue
            lo = float(words[idx[0] - 1]["e"]) if idx[0] else 0.0
            hi = float(words[idx[-1] + 1]["s"]) if idx[-1] + 1 < len(words) else len(env) * hop
            guess = [float(words[i]["s"]) - float(words[j]["s"]) for i, j in zip(idx, src) if sure(words[i]) and sure(words[j])]
            mid = sorted(guess)[len(guess) // 2] if guess else float(words[idx[0]]["s"]) - a0
            span = 0.35 if guess else 1.2
            ma = sum(A) / len(A)
            da = [x - ma for x in A]
            na = sum(x * x for x in da) ** 0.5 or 1.0
            best = (-1.0, 0.0)
            for st in range(int((a0 + mid - span) / hop), int((a0 + mid + span) / hop) + 1):
                if st < max(0, int((lo - 0.25) / hop)) or st + len(A) > min(len(env), int((hi + 0.4) / hop) + 1):
                    continue
                B = env[st: st + len(A)]
                mb = sum(B) / len(B)
                nb = sum((y - mb) ** 2 for y in B) ** 0.5 or 1.0
                c = sum(x * (y - mb) for x, y in zip(da, B)) / (na * nb)
                best = max(best, (c, st * hop - a0))
            if best[0] < 0.75:                             # співають інакше — не вигадуємо
                continue
            d = best[1]
            for k in weak:
                i, j = idx[k], src[k]
                if not sure(words[j]):
                    continue
                s_, e_ = float(words[j]["s"]) + d, float(words[j]["e"]) + d
                left = float(out[i - 1]["s"]) + 0.08 if i else 0.0
                right = float(out[i + 1]["e"]) - 0.05 if i + 1 < len(out) else len(env) * hop
                s_ = max(left, s_)
                if s_ >= right - 0.05:
                    continue
                if i and float(out[i - 1]["e"]) > s_:
                    out[i - 1]["e"] = round(s_, 3)
                if i + 1 < len(out) and float(out[i + 1]["s"]) < e_ and k + 1 not in weak:
                    e_ = max(s_ + 0.06, float(out[i + 1]["s"]))
                out[i].update(s=round(s_, 3), e=round(max(e_, s_ + 0.06), 3), borrowed=True)
    return out


def line_onsets(words, env, hop=ENV_HOP, lead=0.0):
    """Розпізнавання ставить початок слова впритул до кінця попереднього, навіть коли між рядками є вдих: «You» нібито
    звучить пів секунди. Кінець слова надійний, тож шукаємо всередині такого задовгого слова паузу й справжній вступ
    голосу після неї. lead — звичка людини ставити рядок трохи раніше чи пізніше вступу."""
    if not env or not words:
        return words
    n, out = len(env), [dict(w) for w in words]
    for i, w in enumerate(out):
        if not i or w.get("miss"):
            continue
        prev, s, e = out[i - 1], float(w["s"]), float(w["e"])
        first = w.get("line") is None or w.get("line") != prev.get("line")
        if not first and float(w.get("p") or 1) >= 0.5:   # посеред рядка чіпаємо лише невпевнено почуте: «wri…ting» буває з паузою всередині
            continue
        exp = 0.12 + 0.055 * len(norm(w["text"]))        # скільки слово звучить зазвичай
        # ціле перше слово рядка стоїть у тиші, а голос вступає аж під його кінець
        early = env[max(0, int(s / hop)): max(1, int((e - 0.06) / hop))]
        soon = env[int(e / hop): int((e + 0.35) / hop)]
        hush = first and w.get("line") is not None and len(early) >= 8 and soon and max(soon) - max(early) >= 11
        if not hush and ((s - float(prev["e"]) > 0.06 and not first) or e - s < exp + (0.12 if w.get("line") is not None else 0.35)):
            continue
        a, b = max(0, int(s / hop)), min(n, int((e - 0.05) / hop))
        # буває, що й кінець слова поставлено ще в тишу перед рядком («try … [вдих] … I guess»): тоді голос вступає
        # аж після нього — шукаємо далі, до кінця наступного слова
        nx = out[i + 1] if i + 1 < len(out) and not out[i + 1].get("miss") else None
        tail = env[max(a, int((e - 0.1) / hop)): min(n, int((e + 0.05) / hop))]
        late = bool(nx and tail and max(env[a: b + 1] or [-99]) - max(tail) > 12)
        if late:
            b = min(n, int((float(nx["e"]) - 0.05) / hop))
        if b - a < 12:
            continue
        lo = min(range(a, b), key=lambda k: (env[k], -k))
        peak = max(env[lo: (b if late else min(n, int((e + 0.15) / hop)))])
        before = max(env[max(0, a - 15): lo + 1])
        # посеред рядка вимагаємо справжньої тиші: слово, що тягнеться, теж буває тихішим усередині
        if peak - env[lo] < (9 if first else 16) or before - env[lo] < (7 if first else 12):
            continue
        k = lo
        while k < b and env[k] < env[lo] + 0.35 * (peak - env[lo]):
            k += 1
        if late:
            if k >= b:
                continue
            e = w["e"] = round(max(e, k * hop + 0.12), 3)
            nx["s"] = round(max(float(nx["s"]), e), 3)
            nx["e"] = round(max(float(nx["e"]), nx["s"] + 0.08), 3)
        on = max(s, min(e - 0.08, k * hop + LINE_LEAD + lead))
        if on - s < 0.08:
            continue
        prev["e"] = round(max(float(prev["s"]) + 0.08, min(float(prev["e"]), on)), 3)
        w["s"], w["on"] = round(on, 3), round(k * hop, 3)
    return out


_HISS = re.compile(r"^(s|sh|ch|f|h|th|ph|с|ш|щ|ч|ц|ф|х|sch|cz|sz)", re.I)


def soft_start(text, a, env, hop, raw):
    """Слово на «с», «ш», «ф», «х»… починається шипінням — воно тихіше за голосну, і поріг гучності його пропускав:
    «Scratch» з'являлось на 0,15 с пізніше. Відступаємо назад до провалу перед шипінням (не далі 0,2 с)."""
    if not _HISS.match(norm(str(text)) or str(text)):
        return a
    k1, k0 = int(a / hop), max(0, int((a - 0.2) / hop), int((raw - 0.05) / hop) if raw < a else 0)
    if k1 - k0 < 5 or k1 >= len(env):
        return a
    lo = min(range(k0, k1 - 2), key=lambda k: env[k])
    hiss = max(env[lo: k1 - 2])
    if hiss - env[lo] < 6 or env[k1] - hiss > 25:            # шипіння там немає
        return a
    k = lo
    while k < k1 and env[k] < env[lo] + max(4.0, 0.2 * (hiss - env[lo])):
        k += 1
    return min(a, k * hop)


def refine_timings(words, env, hop=ENV_HOP):
    """Точний початок і кінець кожного слова за відокремленим голосом:
    • слово не може починатися, поки голос не зазвучав (у програші слів немає);
    • слово закінчується тоді, коли голос стих;
    • межу між сусідніми словами ставимо в найтихішу точку між ними (провал між складами)."""
    segs, thr = vocal_segments(env, hop)
    if not segs or not words:
        return words
    n = len(env)
    # тихе, але впевнено почуте слово («And you…» пошепки перед гучним рядком) не дотягує до порога гучності, і раніше
    # його переносило на наступний гучний спів, на пів секунди далі. Якщо там справді є голос — це окремий відрізок
    quiet = []
    for w in words:
        s, e = float(w["s"]), float(w["e"])
        if w.get("miss") or float(w.get("p") or 0) < 0.6 or any(a - 0.12 <= s < b for a, b in segs):
            continue
        i0, i1 = max(0, int((s - 0.1) / hop)), min(n, int((e + 0.05) / hop))
        if i1 - i0 < 6:
            continue
        k = max(range(i0, i1), key=lambda q: env[q])
        lo = min(env[max(0, i0 - 25): k + 1])
        if env[k] < thr["off"] - 9 or env[k] - lo < 6:
            continue
        st = k
        while st > i0 and env[st - 1] > lo + 0.4 * (env[k] - lo):
            st -= 1
        nxt = min((a for a, b in segs if a > s), default=n * hop)
        if nxt - st * hop > 0.12:
            quiet.append([st * hop, min(max(e, st * hop + 0.1), nxt)])
    if quiet:
        merged = []
        for a, b in sorted(segs + quiet):
            if merged and a < merged[-1][1]:
                a = merged[-1][1]
            if b - a > 0.03:
                merged.append([a, b])
        segs = merged

    def after_breath(w, a):
        """Вдих перед словом теж звучить, а між ним і словом — провал. Слово починається після провалу."""
        s = float(w["s"])
        if s - a < 0.2 or float(w.get("p") or 0) < 0.6:
            return a
        i0, i1 = int(a / hop), min(n, int((s + 0.12) / hop))
        top = max(env[i0: min(n, int((float(w["e"])) / hop) + 1)] or [-99])
        k = min(range(i0, i1), key=lambda q: (env[q], -q))
        if k - i0 < 4 or top - env[k] < 18 or top - max(env[i0:k]) < 7:
            return a
        while k < i1 and env[k] < top - 14:
            k += 1
        return max(a, min(s + 0.05, k * hop))

    # 1) кожне слово — у відрізок голосу; слово в програші переноситься на найближчий спів далі
    placed = []
    for w in words:
        s, e = float(w["s"]), float(w["e"])
        idx = next((i for i, (a, b) in enumerate(segs) if a - 0.03 <= s < b), None)
        if idx is None:
            idx = next((i for i, (a, b) in enumerate(segs) if a > s), None)
            if idx is None:                                     # після останнього співу — слово «вигадане»
                continue
            s = segs[idx][0]
        if placed and idx < placed[-1][0]:                      # порядок слів не порушуємо
            idx = placed[-1][0]
        placed.append([idx, {**w, "s": s, "e": e}])
    # 2) у кожному відрізку голосу: перше слово — з моменту, коли голос зазвучав;
    #    межі між словами — у провалах гучності (між складами), кінець останнього — коли голос стих
    dips_all = []
    for i in range(8, n - 8):
        v = env[i]
        if v <= env[i - 1] and v <= env[i + 1] and max(env[i - 8], env[i + 8]) - v >= 3.0:
            dips_all.append(i * hop)
    out = []
    groups = {}
    for idx, w in placed:
        groups.setdefault(idx, []).append(w)
    for idx in sorted(groups):
        a, b = segs[idx]
        G = groups[idx]
        if G[0].get("on") is None and G[0]["s"] - a < 0.6:
            a1 = after_breath(G[0], a)
            G[0]["s"] = soft_start(G[0]["text"], a1, env, hop, float(G[0]["s"])) if a1 == a else a1
        starts = [G[0]["s"]]
        # очікувані початки: від розпізнавання, а якщо слова «злиплись» — пропорційно довжині слів
        exp = [max(starts[0], min(b - 0.05, float(w["s"]))) for w in G]
        # розводимо лише ті слова, що злиплись, — у межах до наступного слова. Раніше через одну таку пару наново
        # розкладався весь рядок, і добре розпізнані слова з'їжджали на пів секунди
        i = 0
        while i < len(exp) - 1:
            if exp[i + 1] - exp[i] >= 0.05:
                i += 1
                continue
            j = i + 1
            while j < len(exp) - 1 and exp[j + 1] - exp[j] < 0.05:
                j += 1
            right = exp[j + 1] if j + 1 < len(exp) else b
            lens, acc = [max(1, len(str(w["text"]))) for w in G[i: j + 1]], 0
            left = exp[i]
            for q, L_ in enumerate(lens):
                exp[i + q] = left + max(0.0, right - left) * acc / sum(lens)
                acc += L_
            i = j + 1
        dips = [d for d in dips_all if a + 0.08 < d < b - 0.08]
        used = set()
        for i in range(1, len(G)):
            target = exp[i]
            # впевнено розпізнане слово стоїть майже точно — далеких провалів не беремо; невпевнене шукаємо ширше
            tol = 0.1 if any(w.get("on") is not None for w in G[max(0, i - 3): i + 1]) else 0.14 if float(G[i].get("p") or 0) >= 0.6 else 0.3
            cand = [d for d in dips if d not in used and d > starts[-1] + 0.08 and abs(d - target) <= tol]
            t = min(cand, key=lambda d: abs(d - target)) if cand else max(target, starts[-1] + 0.08)
            used.add(t)
            starts.append(t)
        for i, w in enumerate(G):                         # знайдений вступ рядка сильніший за найближчий провал гучності
            if w.get("on") is not None and i and starts[i - 1] + 0.08 < w["s"] and (i + 1 == len(G) or w["s"] < starts[i + 1] - 0.05):
                starts[i] = w["s"]
        for i, w in enumerate(G):
            st_ = starts[i]
            en = starts[i + 1] if i + 1 < len(G) else b
            out.append({**w, "s": round(st_, 3), "e": round(max(en, st_ + 0.1), 3)})
    return out


def snap_onsets(words, env, hop=ENV_HOP):
    """Сумісність: тепер усю роботу робить refine_timings."""
    return refine_timings(words, env, hop)


def order_words(words, gap=0.02):
    """Чіткий порядок: кожне наступне слово з'являється не раніше за попереднє."""
    out, prev = [], -1.0
    for w in words:
        s = max(float(w["s"]), prev + gap if prev >= 0 else 0.0)
        e = max(float(w["e"]), s + 0.08)
        out.append({**w, "s": round(s, 3), "e": round(e, 3)})
        prev = s
    return out


def build_chunks(words, max_words, max_chars):
    groups, cur = [], []
    for w in words:
        if cur:
            new_line = w.get("line") is not None and w.get("line") != cur[-1].get("line")
            back_edge = bool(w.get("back")) != bool(cur[-1].get("back"))       # підпевка — окремою фразою
            if new_line or back_edge or w["s"] - cur[-1]["e"] > 0.7:
                groups.append(cur)
                cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    chunks = []
    for g in groups:
        chunks += split_line(g, max_words, max_chars)
    return chunks


# після цих слів рядок не рвуть: вони тримаються за наступне
WEAK = set("""a an the to of in on at by for from with and or but if as is are was be i'm it's my your his her our their this that i you we he she
they it let so no not don't і й та а але що як не ні в у на до з із зі за по від для без під над про мій моя моє твій твоя твоє я ти ми ви він
вона то це бо чи б би ж же и в с к о но я ты мы он она не за от для мой твой что как too just very more gonna wanna дуже ще лише так""".split())


def split_line(g, max_words, max_chars):
    """Рядок пісні → фрази. Рядок, трохи довший за вибране число слів, лишається цілим; довгий ділиться там, де це
    природно: після коми, на вдиху, але не після «the», «let», «і», «на»."""
    n, size = len(g), lambda a, b: sum(len(x["text"]) + 1 for x in g[a:b]) - 1
    whole = max_words if max_words < 3 else max_words + max_words // 2
    if n <= whole and (n <= max_words and size(0, n) <= max_chars or max_words >= 3 and size(0, n) <= max_chars * 1.15
                       and not any(x.get("brk") for x in g[:-1])):
        return [g]
    cap = max(max_words, 1) + (1 if max_words >= 3 else 0)
    want = n / max(int(n / max(max_words, 1) + (0.4 if max_words >= 3 else 0.999)), -(-size(0, n) // max_chars), 1)
    best = [(0.0, 0)] + [(1e9, 0)] * n
    for b in range(1, n + 1):
        for a in range(max(0, b - cap), b):
            c = best[a][0] + 1.0 + 0.25 * (b - a - want) ** 2 + (1.0 if b - a > max_words else 0)
            if size(a, b) > max_chars and b - a > 1:
                c += 6
            if b < n:
                x, y = g[b - 1], g[b]
                c -= 1.6 if x.get("brk") else 0
                c -= min(1.2, max(0.0, float(y["s"]) - float(x["e"])) * 4)
                c += 1.0 if x["text"].lower().replace("’", "'") in WEAK and not x.get("brk") else 0
            if c < best[b][0]:
                best[b] = (c, a)
    cuts, b = [], n
    while b:
        cuts.append((best[b][1], b))
        b = best[b][1]
    return [g[a:b] for a, b in reversed(cuts)]


def resplit(phrases, max_words, max_chars=26):
    """Змінилась кількість слів у фразі: ділимо рядки заново, час і вигляд слів не чіпаємо."""
    words = []
    for ph in phrases:
        for i, w in enumerate(ph.get("words") or []):
            w = dict(w)
            if not i:                                     # рядок міг бути зсунутий цілою фразою
                w["s"] = max(float(w["s"]), float(ph["start"]))
                w["e"] = max(float(w["e"]), w["s"] + 0.05)
            words.append({**w, "_p": ph})
    out = []
    chunks = build_chunks(words, max_words, max_chars)
    for i, ch in enumerate(chunks):
        a, z = ch[0]["_p"], ch[-1]["_p"]
        end = float(z["end"]) if ch[-1]["text"] == z["words"][-1]["text"] and float(ch[-1]["s"]) >= float(z["words"][-1]["s"]) else float(ch[-1]["e"])
        if i + 1 < len(chunks):
            nxt = float(chunks[i + 1][0]["s"])
            end = nxt if nxt - end < 0.35 else end
        out.append({**{k: v for k, v in a.items() if k not in ("start", "end", "words")}, "start": round(float(ch[0]["s"]), 3), "end": round(end, 3),
                    "words": [{k: v for k, v in w.items() if k != "_p"} for w in ch]})
    return out


def voice_onsets(env, hop=ENV_HOP):
    """Моменти, коли голос вступає після справжньої тиші (подих, пауза, програш)."""
    if not env or len(env) < 40:
        return []
    loud = sorted(env)[int(len(env) * 0.9)]
    out, k = [], 6
    while k < len(env) - 6:
        if env[k] >= loud - 13 and max(env[k - 6:k]) < env[k] and sum(env[k - 6:k - 2]) / 4 <= loud - 13.5 and min(env[k - 6:k]) <= env[k + 2] - 11 and sum(env[k:k + 6]) / 6 >= loud - 14:
            out.append(k * hop)
            k += 15
        else:
            k += 1
    return out


def snap_heads(words, env, total):
    """Початок рядка — рівно на вступ голосу. Якщо рядок стоїть не на вступі, а поруч із його часом у базі (exp) вступ є,
    переносимо туди. Слова за ним, які опинилися раніше, зсуваються слідом."""
    ons = voice_onsets(env)
    for i, w in enumerate(words):
        t, wide = w.pop("exp", None), w.pop("expw", 0.5)
        if t is None or not ons:
            continue
        s0 = float(w["s"])
        if not w.get("miss") and not w.get("placed") and abs(s0 - t) <= 0.3:
            continue                                       # почуто чітко, і база не заперечує
        if any(-0.1 <= o - s0 <= 0.13 for o in ons):
            continue
        c = [o for o in ons if -0.25 <= o - t <= wide and abs(o - s0) <= 1.3]
        if not c:
            continue
        o = max(0.0, min(c, key=lambda x: abs(x - t)) + LINE_LEAD)
        if i and o < words[i - 1]["s"] + 0.12:
            continue
        j = i + 1                                          # слова цього рядка, що стоять до вступу, стискаємо одразу за ним
        while j < len(words) and words[j].get("line") == w.get("line") and words[j]["s"] < o + 0.1 * (j - i):
            j += 1
        nx = words[j]["s"] if j < len(words) else float(total)
        if nx - o < 0.08 * (j - i):
            continue
        d = min((nx - o) / (j - i), 0.35)
        if i and words[i - 1]["e"] > o:
            words[i - 1]["e"] = round(o, 3)
        for k in range(i, j):
            words[k]["s"] = round(o + d * (k - i), 3)
            words[k]["e"] = round(o + d * (k - i + 1), 3)
    return words


def lrc_repair(words, text, song_start, total, seen=None, log=print):
    """Рядки, які розпізнавання почуло не там (або майже наосліп), ставимо на час із бази текстів. Спершу міряємо
    на добре почутих рядках, наскільки база зсунута відносно голосу; якщо вона з голосом не дружить — не чіпаємо нічого.
    Слова рядка розкладаються до початку наступного; точні початки далі знаходить refine_timings за голосом."""
    times = lrc_times(text)
    if len(times) < 3 or not words:
        return words
    G = {}
    for w in words:
        if w.get("line") is not None:
            G.setdefault(w["line"], []).append(w)
    st = {li: ws[0]["s"] for li, ws in G.items()}         # де рядок починається за голосом (seen — ті самі слова після уточнення)
    for w in reversed(seen or []):
        if w.get("line") in st:
            st[w["line"]] = float(w["s"])
    good = lambda ws: sum(1 for w in ws if not w.get("miss") and float(w.get("p", 1.0)) >= 0.3) / len(ws)
    rel = {li: times[li] - song_start for li in G if li in times}
    if len(rel) < 3:
        return words
    ds = sorted(rel[li] - st[li] for li in rel if good(G[li]) >= 0.6 and abs(rel[li] - st[li]) < 3)
    if len(ds) < 2:
        shift, spread = 0.0, 0.3 if not ds else 1.0
    else:
        shift = ds[len(ds) // 2]
        spread = sorted(abs(d - shift) for d in ds)[len(ds) // 2]
    if spread > 0.45 or abs(shift) > 2:
        return words
    lost = {}                                             # рядки, яких розпізнавання не почуло зовсім
    for t in parse_lyrics(text):
        if t["line"] in times and t["line"] not in G:
            lost.setdefault(t["line"], []).append(t)
    for li, ts in lost.items():
        r = times[li] - song_start
        if -0.1 <= r - shift <= total - 0.8:
            G[li] = [{**t, "s": r - shift, "e": r - shift + 0.1, "p": 0.3} for t in ts]
            rel[li], st[li] = r, r - shift + 99
            words = list(words) + G[li]
    for li in rel:
        G[li][0]["exp"] = rel[li] - shift
        G[li][0]["expw"] = max(0.25, min(0.6, 0.12 + 2.5 * spread))      # чим точніша база в цій пісні, тим вужче шукаємо вступ
    order = sorted(rel, key=lambda li: rel[li])
    bad = [li for li in order if abs(rel[li] - shift - st[li]) > (0.2 if G[li][0].get("miss") else 0.45 if good(G[li]) < 0.4 else max(0.5, min(0.9, 4 * spread)))]
    if not bad or len(bad) > 0.7 * len(order):
        return words
    pace = sorted((ws[-1]["e"] - ws[0]["s"]) / sum(len(norm(w["text"])) + 2 for w in ws) for li, ws in G.items() if li not in bad)
    pace = pace[len(pace) // 2] if pace else 0.07
    for li in bad:
        k, ws = order.index(li), G[li]
        a = max(0.0, rel[li] - shift)
        nxt = order[k + 1] if k + 1 < len(order) else None
        b = total - 0.05 if nxt is None else (rel[nxt] - shift if nxt in bad else min(rel[nxt] - shift + 0.3, st[nxt]))
        wt = [len(norm(w["text"])) + 2 for w in ws]
        b = max(a + 0.12 * len(ws), min(b, a + 1.3 * pace * sum(wt)))
        t = a
        for w, x in zip(ws, wt):
            d = (b - a) * x / sum(wt)
            w["s"], w["e"] = round(t, 3), round(t + d, 3)
            w["p"] = max(0.3, min(0.49, float(w.get("p", 1.0))))
            t += d
        ws[0]["at"] = round(a, 3)
        ws[0]["placed"] = True
    out = sorted(words, key=lambda w: (w["line"] if w.get("line") is not None else -1, 0)) if all(w.get("line") is not None for w in words) else words
    for x, y in zip(out, out[1:]):                        # сусідні рядки не налазять один на одного
        if x["e"] > y["s"]:
            x["e"] = round(max(x["s"] + 0.05, y["s"]), 3)
    log(f"За часом рядків із бази поставлено рядків: {len(bad)} (розпізнавання почуло їх не там).")
    return out


def tidy_words(words, total, gap=0.02):
    """Останній запобіжник: слова йдуть по порядку, вміщаються в ролик і кожне хоч якусь мить видно. Слова, з якими
    все гаразд, не змінюються."""
    lim = total - 0.1
    for w in reversed(words):                             # слово не може починатися пізніше за наступне
        if w["s"] > lim:
            w["s"] = round(max(0.0, lim), 3)
        lim = w["s"] - gap
    t = 0.0
    for w in words:
        if w["s"] < t:
            w["s"] = round(t, 3)
        t = w["s"] + gap
    for w, nx in zip(words, [*words[1:], None]):
        if w["e"] < w["s"] + 0.05:
            w["e"] = round(min(w["s"] + 0.1, max(w["s"] + gap, nx["s"] if nx else total)), 3)
    return words


def words_to_phrases(words, total, max_words=3, max_chars=24, lyrics="", env=None, refine=True, lead=0.0, song_start=None):
    """Слова з розпізнавання -> список фраз для редагування."""
    # з точною гучністю голосу (env) довгі слова не підрізаємо навмання — межі уточнить refine_timings
    ml = 30.0 if env else 1.2
    words = clean_words(words, ml)
    raw, lead0 = [(float(w["s"]), float(w["e"])) for w in words], None
    if lyrics.strip() and words:
        rel = {li: t - float(song_start) for li, t in lrc_times(lyrics).items()} if song_start is not None else {}
        words = clean_words(align_lyrics(words, parse_lyrics(lyrics), rel=rel if len(rel) >= 3 else None, total=float(total)), ml)
        lead0 = float(words[0]["s"]) if words and not words[0].get("miss") else None
        if song_start is not None:
            seen = refine_timings(line_onsets(words, env, lead=lead), env or []) if refine else words
            words = lrc_repair(words, lyrics, float(song_start), float(total), seen)
    # після точного вирівнювання час слів уже точний — не «підправляємо» його за гучністю
    words = order_words(refine_timings(borrow_repeats(line_onsets(words, env, lead=lead), env), env or []) if refine else words)
    # перед першим словом звучить хвіст попереднього рядка (його на екрані немає): слово не має починатися на ньому
    if lyrics.strip() and words and lead0 is not None and words[0]["s"] < lead0 - 0.15 and any(a < lead0 - 0.1 for a, _ in raw):
        words[0]["s"] = round(max(0.0, lead0 + LINE_LEAD), 3)
        words[0]["e"] = round(max(words[0]["e"], words[0]["s"] + 0.08), 3)
    for i, w in enumerate(words):                         # рядок стоїть за базою: уточнення за гучністю може зсунути його лише трохи
        at = w.pop("at", None)
        if at is not None and abs(w["s"] - at) > 0.25:
            nx = words[i + 1]["s"] if i + 1 < len(words) else total
            w["s"] = round(min(at, max(0.0, nx - 0.1)), 3)
            w["e"] = round(max(w["s"] + 0.08, min(w["e"], nx)), 3)
            if i and words[i - 1]["e"] > w["s"]:
                words[i - 1]["e"] = round(max(words[i - 1]["s"] + 0.05, w["s"]), 3)
    words = snap_heads(words, env or [], total) if refine else words
    # слово перед паузою: короткий провал гучності всередині нього — ще не кінець, якщо далі голос тягне його ж
    on = (vocal_segments(env)[1] or {}).get("on") if env and refine else None
    for i, w in enumerate(words):
        nx = float(words[i + 1]["s"]) if i + 1 < len(words) else float(total)
        r = min(raw, key=lambda x: abs(x[0] - w["s"]), default=None)
        if on is None or r is None or w.get("miss") or abs(r[0] - w["s"]) > 0.25 or nx - w["e"] < 0.3 or r[1] - w["e"] < 0.2:
            continue
        end = min(r[1], nx, w["s"] + 2.5)
        if sum(v >= on for v in env[int(w["e"] / ENV_HOP):int(end / ENV_HOP)]) * ENV_HOP > 0.2:
            w["e"] = round(end, 3)
    for w in words:
        w.pop("placed", None)
        w.pop("exp", None)
        w.pop("expw", None)
    tidy_words(words, float(total))
    chunks = build_chunks(words, max_words, max_chars)
    phrases = []
    for ci, ch in enumerate(chunks):
        nxt = chunks[ci + 1][0]["s"] if ci + 1 < len(chunks) else total
        end = min(ch[-1]["e"] + 0.25, nxt)
        if nxt - end < 0.35:
            end = nxt
        phrases.append({"start": round(ch[0]["s"], 3), "end": round(min(end, total), 3),
                        "words": [{"text": w["text"], "s": round(w["s"], 3), "e": round(w["e"], 3),
                                   **({"p": w["p"]} if w.get("p", 1.0) < 0.5 else {}),
                                   **({"miss": True} if w.get("miss") else {}),
                                   **({"back": True} if w.get("back") else {}),
                                   **({"brk": True} if w.get("brk") else {}),
                                   **({"line": w["line"]} if w.get("line") is not None else {}),
                                   **({"icon": w["icon"]} if w.get("icon") else {})} for w in ch]})
    return phrases


def lyric_translations(text):
    """«рядок // переклад» → {номер рядка: переклад} (нумерація та сама, що в parse_lyrics)."""
    out = {}
    for li, line in enumerate((text or "").splitlines()):
        if "//" in line:
            tr = line.split("//", 1)[1].strip()
            if tr:
                out[li] = tr
    return out


def lrc_times(text):
    """Час рядків з LRC, якщо текст вставлено разом із ним: «[01:23.45] рядок» → {номер рядка: 83.45}."""
    out = {}
    for li, line in enumerate((text or "").splitlines()):
        m = re.match(r"^\s*\[(\d{1,2}):(\d{2}(?:[.:]\d{1,3})?)\]", line)
        if m and re.sub(r"^(\s*\[[^\]]*\])+", "", line).strip():
            out[li] = int(m[1]) * 60 + float(m[2].replace(":", "."))
    return out


def clean_lyrics_text(text):
    """Текст пісні без службового: часу LRC, [позначок], перекладу після «//»."""
    lines = []
    for line in (text or "").splitlines():
        line = re.sub(r"\[[^\]]*\]", "", line.split("//", 1)[0]).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def apply_lrc(phrases, text, song_start, total):
    """Якщо в тексті є час рядків (LRC), рядок, що «з'їхав» від свого часу більш ніж на 0,6 с,
    повертається на нього: усі фрази цього рядка зсуваються разом, не залазячи на сусідні.
    Повертає скільки рядків виправлено."""
    times = lrc_times(text)
    if not times:
        return 0
    # групи: підряд фрази, що починаються з одного рядка тексту
    groups = []
    for i, ph in enumerate(phrases):
        li = next((w.get("line") for w in ph["words"] if w.get("line") is not None), None)
        if groups and li is not None and groups[-1][0] == li:
            groups[-1][1].append(i)
        else:
            groups.append([li, [i]])
    # час у базі буває зсунутий увесь однаково (інший реліз): міряємо цей зсув і виправляємо лише те, що випадає з нього
    ds = sorted(times[li] - song_start - float(phrases[idx[0]]["words"][0]["s"]) for li, idx in groups if li in times)
    ds = [d for d in ds if abs(d) < 3.0]
    shift = ds[len(ds) // 2] if len(ds) >= 3 else 0.0
    dev = sorted(abs(d - shift) for d in ds)
    tight = len(ds) >= 4 and dev[len(dev) // 2] < 0.35    # база збігається з голосом майже всюди: їй можна вірити й там, де розпізнавання схибило
    fixed = 0
    for gi, (li, idx) in enumerate(groups):
        if li not in times:
            continue
        first = phrases[idx[0]]
        t = times[li] - song_start - shift
        sure = not (first["words"][0].get("miss") or float(first["words"][0].get("p", 1.0)) < 0.5)
        if sure and len(ds) >= 3 and abs(t - float(first["words"][0]["s"])) < (0.9 if tight else 9):
            continue                                     # початок рядка почуто чітко — голосу віримо більше, ніж базі
        if not (0 <= t < total):
            continue
        d = t - float(first["words"][0]["s"])
        if abs(d) <= 0.6:
            continue
        g0, g1 = first["start"], phrases[idx[-1]]["end"]
        lo = phrases[idx[0] - 1]["end"] if idx[0] else 0.0
        hi = phrases[idx[-1] + 1]["start"] if idx[-1] + 1 < len(phrases) else total
        d = max(lo - g0, min(d, hi - g1))                # не залазимо на сусідні рядки
        if abs(d) < 0.15:
            continue
        for i in idx:
            ph = phrases[i]
            for w in ph["words"]:
                w["s"], w["e"] = round(w["s"] + d, 3), round(w["e"] + d, 3)
                w.pop("show", None)
                w.pop("hide", None)
            ph["start"], ph["end"] = round(ph["start"] + d, 3), round(ph["end"] + d, 3)
        fixed += 1
    return fixed


def phrase_text(ph):
    return " ".join(w["text"] for w in ph["words"])


def set_phrase_text(ph, text):
    tokens = text.split()
    if not tokens:
        ph["words"] = []
        return
    if len(tokens) == len(ph["words"]):
        for w, t in zip(ph["words"], tokens):
            w["text"] = t
        return
    s, e = ph["start"], ph["end"]
    weights = [len(t) + 1 for t in tokens]
    tot, t0, words = sum(weights), s, []
    span = (e - s) * 0.85
    for tok, wgt in zip(tokens, weights):
        d = span * wgt / tot
        words.append({"text": tok, "s": round(t0, 3), "e": round(t0 + d, 3)})
        t0 += d
    ph["words"] = words


def retime_phrase(ph, start, end):
    end = max(end, start + 0.1)
    old_s, old_e = ph["start"], ph["end"]
    k = (end - start) / max(old_e - old_s, 1e-6)
    for w in ph["words"]:
        w["s"] = round(start + (w["s"] - old_s) * k, 3)
        w["e"] = round(start + (w["e"] - old_s) * k, 3)
    ph["start"], ph["end"] = round(start, 3), round(end, 3)


def split_phrase(ph):
    ws = ph["words"]
    if len(ws) < 2:
        return [ph]
    k = len(ws) // 2
    mid = ws[k]["s"]
    a = {**ph, "start": ph["start"], "end": mid, "words": ws[:k]}
    b = {**ph, "start": mid, "end": ph["end"], "words": ws[k:]}
    return [a, b]


def merge_phrases(a, b):
    return {**a, "start": a["start"], "end": max(a["end"], b["end"]), "words": a["words"] + b["words"]}


def split_lines(texts, max_chars):
    """Індекси слів, з яких починається другий рядок (якщо фраза задовга для одного)."""
    total = sum(len(t) for t in texts) + len(texts) - 1
    if total <= max_chars or len(texts) < 2:
        return None
    best, best_k, acc = 1e9, 1, 0
    for k in range(1, len(texts)):
        acc += len(texts[k - 1]) + 1
        diff = abs(acc - (total - acc))
        if diff < best:
            best, best_k = diff, k
    return best_k


# ================================================================ style/ASS ==
def font_px(style, W, H):
    return max(8, round(min(W, H) * 0.065 * style["size"]))


def max_line_chars(style, W, H):
    px = font_px(style, W, H)
    per_char = px * (0.72 + style["spacing"])
    return max(6, int(W * 0.84 / per_char))


def ass_time(t):
    cs = int(round(max(t, 0) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def bgr(hex_color):
    h = hex_color.lstrip("#")
    return f"{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def _esc(t, upper):
    t = t.replace("\\", "").replace("{", "(").replace("}", ")")
    return t.upper() if upper else t


def phrase_style(style, ph):
    st = dict(DEFAULT_STYLE)
    st.update(style or {})
    st.update(ph.get("style") or {})
    return st


def watermark_event(st, W, H, total):
    text = (st.get("wm_text") or "").strip().replace("\\", "").replace("{", "(").replace("}", ")")
    if not st.get("wm_on") or not text or total <= 0:
        return []
    size = max(8, round(min(W, H) * 0.04 * float(st.get("wm_size", 1.0))))
    a = f"{round(255 * (1 - max(0.05, min(1.0, float(st.get('wm_opacity', 0.5)))))):02X}"
    y = round(H - max(size * 1.6, H * 0.06))
    sa = f"{min(255, 255 - int((255 - int(a, 16)) * 0.35)):02X}"     # тінь ледь помітна, пропорційно видимості
    tags = (f"\\an2\\pos({W // 2},{y})\\fn{st['font']}\\fs{size}\\fsp{round(size * 0.15, 1)}"
            f"\\b0\\i0\\1c&HFFFFFF&\\1a&H{a}&\\3c&H000000&\\3a&H{sa}&\\bord{max(1, size // 12)}\\shad0\\blur{max(1, size // 8)}")
    return [f"Dialogue: 2,{ass_time(0)},{ass_time(total + 1)},Main,,0,0,0,,{{{tags}}}{text}"]


def write_ass(phrases, style, W, H, path, total=0.0):
    base = phrase_style(style, {})
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Main,{base['font']},{font_px(base, W, H)},&H00FFFFFF,&H000000FF,&H00000000,"
        f"&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for ph in phrases:
        if ph["words"] and ph["end"] > ph["start"]:
            lines += phrase_events(ph, phrase_style(style, ph), W, H)
    lines += watermark_event(base, W, H, total)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


# Phase transitions are independent of word timings and the global template.
MOTION_KINDS = ("auto", "none", "fade", "blur", "zoom")


def phrase_motion(ph):
    raw = ph.get("motion")
    if not isinstance(raw, dict):
        return {}
    out = {}
    for side in ("enter", "exit"):
        kind = raw.get(side)
        if kind not in MOTION_KINDS or kind == "auto":
            continue
        out[side] = kind
        if kind != "none":
            try:
                ms = int(float(raw.get(side + "_ms", 300)))
            except (ValueError, TypeError, OverflowError):
                ms = 300
            out[side + "_ms"] = min(1500, max(50, ms))
    return out


def motion_duration(motion, side, start, end):
    if motion.get(side) not in ("fade", "blur", "zoom"):
        return 0
    # The two phases never overlap; retain at least a third for the text.
    return min(motion[side + "_ms"], max(0, round((end - start) * 1000) // 3))


def _static_tags(head):
    """Exclude nested ASS transforms when finding the initial scale/blur."""
    out, i = [], 0
    while i < len(head):
        if head.startswith(r"\t(", i):
            i += 3
            depth = 1
            while i < len(head) and depth:
                depth += (head[i] == "(") - (head[i] == ")")
                i += 1
        else:
            out.append(head[i])
            i += 1
    return "".join(out)


def motion_body(body, a, b, ph_a, ph_b, motion):
    """Apply phrase transition to an ASS text event, even if the template
    subdivides the phrase into many word events. Absolute envelope is clipped
    to the event, not restarted at every word. Leave legacy events untouched."""
    if not motion or not body.startswith("{") or "}" not in body:
        return body
    event_ms = max(1, round((b - a) * 1000))
    in_ms = motion_duration(motion, "enter", ph_a, ph_b)
    out_ms = motion_duration(motion, "exit", ph_a, ph_b)
    # A zero-duration override means no whole-phrase fade at that boundary.
    enter = "enter" in motion and a <= ph_a + max(in_ms / 1000, .011) and b > ph_a - .011
    exit_ = "exit" in motion and b >= ph_b - max(out_ms / 1000, .011) and a < ph_b + .011
    if not (enter or exit_):
        return body
    i = body.index("}")
    head, tail = body[1:i], body[i + 1:]
    old = re.search(r"\\fad\(\s*(\d+)\s*,\s*(\d+)\s*\)", head)
    old_in, old_out = (int(old[1]), int(old[2])) if old else (0, 0)
    head = re.sub(r"\\fad\([^)]*\)", "", head)
    def bounds(s, e):
        return max(0, min(event_ms, round((s - a) * 1000))), max(0, min(event_ms, round((e - a) * 1000)))
    def approach(t, s, e):
        return max(0., min(1., (t - s) / max(.000001, e - s)))
    i1, i2 = 0, min(event_ms, old_in)
    o1, o2 = max(i2, event_ms - old_out), event_ms
    aa, mm, zz = (255 if old_in else 0), 0, (255 if old_out else 0)
    tags = ""
    static = _static_tags(head)
    def value(k, default):
        m = re.findall(r"\\" + k + r"(-?[\d.]+)", static)
        try:
            return float(m[-1]) if m else default
        except ValueError:
            return default
    # Supplement the opacity envelope with scalable blur/zoom. Respect the
    # template's original x/y proportions and baseline blur.
    def extra(kind, first, last, start, finish):
        if kind == "blur":
            base = value("blur", 0.)
            v1, v2 = base + 12 * first, base + 12 * last
            return f"\\blur{v1:.2f}\\t({start},{max(start + 1,finish)},\\blur{v2:.2f})"
        if kind == "zoom":
            sx, sy = value("fscx", 100.), value("fscy", 100.)
            k1, k2 = 1 - .32 * first, 1 - .32 * last
            return f"\\fscx{sx*k1:.2f}\\fscy{sy*k1:.2f}\\t({start},{max(start+1,finish)},\\fscx{sx*k2:.2f}\\fscy{sy*k2:.2f})"
        return ""
    if enter:
        aa = mm = 0
        i1 = i2 = 0
        if in_ms:
            end = ph_a + in_ms / 1000
            i1, i2 = bounds(ph_a, end)
            f0, f1 = 1-approach(a, ph_a, end), 1-approach(b, ph_a, end)
            aa, mm = round(255*f0), round(255*f1)
            tags += extra(motion["enter"], f0, f1, i1, i2)
            # If this short word event ends mid-entrance, no sudden jump to
            # opaque; the next event resumes at the same global opacity.
            if not exit_ and b < end:
                zz, o1, o2 = mm, event_ms, event_ms
    if exit_:
        o1 = o2 = event_ms
        zz = mm
        if out_ms:
            start = ph_b - out_ms / 1000
            o1, o2 = bounds(start, ph_b)
            f0, f1 = approach(a, start, ph_b), approach(b, start, ph_b)
            if not enter and a >= start:
                aa = mm = round(255*f0)
                i1 = i2 = 0
            zz = round(255*f1)
            # Do not overwrite entrance scale or blur before its transform.
            # An exit transform starts from current (normal) style.
            ext = extra(motion["exit"], f0, f1, o1, o2)
            if enter and f0 == 0:
                ext = ext[ext.index(r"\t("):] if ext else ""
            tags += ext
    o1 = max(i2, o1)
    o2 = max(o1, o2)
    if aa or mm or zz:
        tags += f"\\fade({aa},{mm},{zz},{i1},{i2},{o1},{o2})"
    return "{" + head + tags + "}" + tail


def phrase_events(ph, st, W, H):
    ph = {**ph, "words": [w for w in ph["words"] if str(w.get("text", "")).strip()]}   # порожні місця не показуємо
    if not ph["words"]:
        return []
    s, e = ph["start"], ph["end"]
    dur_ms = int((e - s) * 1000)
    A = max(0, min(int(st["anim_ms"]), dur_ms // 3))
    F = min(200, dur_ms // 4)
    size = font_px(st, W, H)
    x, y = W // 2, round(H * st["position"])
    glow = max(1, round(size * 0.45 * st["glow_size"]))
    blur = round(glow * 1.3)
    ga = f"{round(255 * (1 - max(0.0, min(1.0, st['glow'])))):02X}"
    col, hl, gcol = bgr(st["color"]), bgr(st["highlight"]), bgr(st["glow_color"])
    anim = st["animation"]

    common = (f"\\fn{st['font']}\\fs{size}\\fsp{round(size * st['spacing'], 1)}"
              f"\\b{1 if st['bold'] else 0}\\i{1 if st['italic'] else 0}")
    if anim == "slide":
        pos = f"\\move({x},{y + round(size * 0.7)},{x},{y},0,{A})"
    else:
        pos = f"\\pos({x},{y})"
    head = f"\\an5{pos}{common}"
    if anim == "none":
        fad = ""
    elif anim in ("typewriter", "words"):
        fad = f"\\fad(0,{F})"
    else:
        fad = f"\\fad({A},{F})"
    if anim == "zoom":
        head += "\\fscx70\\fscy70\\t(0,%d,\\fscx100\\fscy100)" % A
    head += fad

    texts = [_esc(w["text"], st["uppercase"]) for w in ph["words"]]
    brk = split_lines(texts, max_line_chars(st, W, H))

    def join(parts):
        out = []
        for i, p in enumerate(parts):
            if i:
                out.append("\\N" if i == brk else " ")
            out.append(p)
        return "".join(out)

    glow_parts, text_parts = list(texts), list(texts)
    if anim == "typewriter":
        n_chars = sum(len(t) for t in texts)
        step = max(15, min(60, int(dur_ms * 0.6 / max(n_chars, 1))))
        k = 0
        for i, t in enumerate(texts):
            g, tx = [], []
            for ch in t:
                t1 = k * step
                g.append(f"{{\\3a&HFF&\\t({t1},{t1 + 1},\\3a&H{ga}&)}}{ch}")
                tx.append(f"{{\\1a&HFF&\\t({t1},{t1 + 1},\\1a&H00&)}}{ch}")
                k += 1
            glow_parts[i], text_parts[i] = "".join(g), "".join(tx)
    elif anim == "words":
        for i, (w, t) in enumerate(zip(ph["words"], texts)):
            t1 = max(0, int((w["s"] - s) * 1000))
            glow_parts[i] = f"{{\\3a&HFF&\\t({t1},{t1 + 150},\\3a&H{ga}&)}}{t}"
            text_parts[i] = f"{{\\1a&HFF&\\t({t1},{t1 + 150},\\1a&H00&)}}{t}"
    elif anim == "karaoke":
        for i, (w, t) in enumerate(zip(ph["words"], texts)):
            t1 = max(0, int((w["s"] - s) * 1000))
            t2 = max(t1 + 100, int((w["e"] - s) * 1000))
            text_parts[i] = (f"{{\\1a&H99&\\t({t1},{t1 + 80},\\1a&H00&\\1c&H{hl}&)"
                             f"\\t({t2},{t2 + 120},\\1c&H{col}&)}}{t}")

    # слова зі своїм часом появи/зникнення (задані вручну в редакторі)
    for i, (w, tx) in enumerate(zip(ph["words"], texts)):
        show, hide = w.get("show"), w.get("hide")
        t1 = int((show - s) * 1000) if show is not None and show > s + 0.03 else None
        t2 = int((hide - s) * 1000) if hide is not None and hide < e - 0.03 else None
        if t1 is None and t2 is None:
            continue
        ta, gaa = "", ""
        if t1 is not None:
            ta += f"\\1a&HFF&\\t({t1},{t1 + 120},\\1a&H00&)"
            gaa += f"\\3a&HFF&\\t({t1},{t1 + 120},\\3a&H{ga}&)"
        if t2 is not None:
            ta += f"\\t({max(0, t2 - 100)},{t2},\\1a&HFF&)"
            gaa += f"\\t({max(0, t2 - 100)},{t2},\\3a&HFF&)"
        extra = ""
        if anim == "karaoke":                              # підсвітку слова зберігаємо
            k1 = max(0, int((w["s"] - s) * 1000))
            k2 = max(k1 + 100, int((w["e"] - s) * 1000))
            extra = f"\\t({k1},{k1 + 80},\\1c&H{hl}&)\\t({k2},{k2 + 120},\\1c&H{col}&)"
        text_parts[i] = f"{{{ta}{extra}}}{tx}{{\\1a&H00&}}"
        glow_parts[i] = f"{{{gaa}}}{tx}{{\\3a&H{ga}&}}"

    glow_head = f"{{{head}\\1a&HFF&\\3c&H{gcol}&\\3a&H{ga}&\\bord{glow}\\blur{blur}}}"
    if anim == "blur":
        tb = f"\\blur{max(4, size // 4)}\\t(0,{A},\\blur0.6)"
    else:
        tb = "\\blur0.6"
    text_head = f"{{{head}\\1c&H{col}&\\bord0\\shad0{tb}}}"
    ts, te = ass_time(s), ass_time(e)
    evs = []
    motion = phrase_motion(ph)
    if st["glow"] > 0:
        evs.append(f"Dialogue: 0,{ts},{te},Main,,0,0,0,,{motion_body(glow_head + join(glow_parts), s, e, s, e, motion)}")
    evs.append(f"Dialogue: 1,{ts},{te},Main,,0,0,0,,{motion_body(text_head + join(text_parts), s, e, s, e, motion)}")
    return evs


# ==================================================================== montage ==
def video_size(path):
    """Розмір кадру з урахуванням повороту (відео з телефона)."""
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height:stream_tags=rotate:stream_side_data=rotation",
                          "-of", "json", str(path)], capture_output=True, text=True,
                         creationflags=NO_WINDOW).stdout
    st = json.loads(out)["streams"][0]
    w, h = int(st["width"]), int(st["height"])
    rot = 0
    try:
        rot = int(float(st.get("tags", {}).get("rotate", 0)))
    except ValueError:
        pass
    for sd in st.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    if abs(rot) % 180 == 90:
        w, h = h, w
    return w, h


def frame_size(project):
    fmt = project.get("format", "vertical")
    if fmt in FORMATS:
        return FORMATS[fmt][0], FORMATS[fmt][1]
    w, h = video_size(project["clips"][0]["path"])
    k = min(1.0, 1920 / max(w, h))                        # не більше Full HD
    return int(w * k) // 2 * 2, int(h * k) // 2 * 2


def thumbnail(video, out_jpg, width=360):
    d = media_duration(video)
    run([FFMPEG, "-y", "-v", "error", "-ss", f"{min(1.0, d / 3):.2f}", "-i", str(video),
         "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(out_jpg)])


def _song_features(song, data=None):
    """Гучність і «гармонія» (12 нот) кожні 0,5 с — для пошуку приспіву."""
    import numpy as np
    key = ("feat", str(song), Path(song).stat().st_mtime)
    if key in _dur_cache:
        return _dur_cache[key]
    import hashlib
    disk = CACHE_DIR / "peaks" / ("feat_" + hashlib.sha1(repr(key).encode()).hexdigest()[:16] + ".npz")
    try:                                                  # пораховане минулого разу: пісню не треба декодувати знову
        with np.load(disk) as z:
            _dur_cache[key] = (z["rms"].astype(np.float64), z["chroma"].astype(np.float64))
        return _dur_cache[key]
    except Exception:
        pass
    data = load_pcm(song, 8000, 1)[0] if data is None else data
    hop = 4000
    n = data.size // hop
    if n < 4:
        _dur_cache[key] = (np.zeros(max(n, 1)), np.zeros((max(n, 1), 12)))
        return _dur_cache[key]
    fr = data[: n * hop].reshape(n, hop)
    rms = np.sqrt((fr ** 2).mean(axis=1))
    spec = np.abs(np.fft.rfft(fr * np.hanning(hop), axis=1))
    freqs = np.fft.rfftfreq(hop, 1 / 8000)
    ok = (freqs > 80) & (freqs < 3500)
    pc = np.round(12 * np.log2(freqs[ok] / 440.0)).astype(int) % 12
    chroma = np.zeros((n, 12))
    for k in range(12):
        chroma[:, k] = spec[:, ok][:, pc == k].sum(axis=1)
    chroma /= np.linalg.norm(chroma, axis=1, keepdims=True) + 1e-9
    _dur_cache[key] = (rms, chroma)
    try:
        disk.parent.mkdir(parents=True, exist_ok=True)
        np.savez(disk, rms=rms, chroma=chroma)
    except OSError:
        pass
    return rms, chroma


def segment_scores(song, length):
    """Оцінка кожного можливого початку: гучність + скільки разів ця музика повторюється (приспів повторюється)."""
    import numpy as np
    rms, chroma = _song_features(song)
    n = rms.size
    win = max(1, int(length * 2))
    if win >= n:
        return np.zeros(1), win
    csum = np.concatenate([[0], np.cumsum(rms)])
    loud = (csum[win:] - csum[:-win]) / win
    sim = chroma @ chroma.T                               # схожість кожної пів-секунди з кожною
    m = loud.size
    rep = np.zeros(m)
    # повтор — це ділянка вздовж діагоналі «зараз ↔ через d»: середнє по вікну береться різницею накопичених сум
    for d in range(win + win % 2, m, 2):
        c = np.concatenate([[0.0], np.cumsum(np.diagonal(sim, d))])
        v = ((c[win:] - c[:-win]) / win)[:m - d:2]        # початки через 1 с — швидко навіть для довгих пісень
        i = np.arange(v.size) * 2
        rep[i] = np.maximum(rep[i], v)
        rep[i + d] = np.maximum(rep[i + d], v)
    rep[1::2] = rep[0:m - 1:2][:rep[1::2].size]
    norm = lambda x: (x - x.min()) / (x.max() - x.min() + 1e-9)
    return 0.55 * norm(loud) + 0.45 * norm(rep), win


def best_segment(song, length, lead=0.0):
    """Початок приспіву: найгучніший шматок, що повторюється в пісні."""
    import numpy as np
    score, win = segment_scores(song, length)
    if score.size <= 1:
        return 0.0
    rms, _ = _song_features(song)
    i = int(score.argmax())
    j = max(0, i - 4)                                     # трохи раніше, якщо перед цим тихіше — з початку фрази
    i = j + int(np.argmin(rms[j:i + 1])) if i > j else i
    return round(max(0.0, i * 0.5 - float(lead or 0)), 1)       # «з запасом»: вступ перед приспівом


def line_range(text, a, b, total, chorus=False):
    """Шматок пісні по межах рядків (коли в тексті є час LRC): не починається й не закінчується посеред фрази.
    chorus — спершу шукаємо в тексті блок рядків, що повторюється (приспів), найближчий до знайденого за гучністю."""
    times = lrc_times(text)
    a, b, total = float(a), float(b), float(total or 0) or float(b)
    if len(times) < 4:
        return None
    raw = (text or "").splitlines()
    L = sorted((t, " ".join(norm(w) for w in clean_lyrics_text(raw[li]).split()), len(clean_lyrics_text(raw[li]).split())) for li, t in times.items())
    L = [x for x in L if x[1]]
    n, want = len(L), max(3.0, b - a)
    if n < 4 or L[-1][0] > total + 3:                     # час від іншої пісні
        return None
    # кінець рядка: початок наступного, але не далі, ніж його можна доспівати (потім програш)
    pace = sorted((L[i + 1][0] - L[i][0]) / L[i][2] for i in range(n - 1))      # с на слово саме в цій пісні
    pace = max(0.2, min(1.5, pace[len(pace) // 2]))
    end = [min(L[i + 1][0] if i + 1 < n else total, L[i][0] + max(1.8, 0.6 + 1.05 * pace * L[i][2])) for i in range(n)]
    for i in range(n):                                    # такий самий рядок в іншому місці показує, скільки він триває насправді
        twin = [L[j + 1][0] - L[j][0] for j in range(n - 1) if L[j][1] == L[i][1] and L[j + 1][0] - L[j][0] >= 0.8]
        if twin:
            end[i] = min(end[i], L[i][0] + min(twin) * 1.1 + 0.2)
    i0, stop = min(range(n), key=lambda i: abs(L[i][0] - a)), None
    if chorus:
        best = None
        same = lambda x, y: x == y or (min(len(x), len(y)) >= 8 and difflib.SequenceMatcher(None, x, y, autojunk=False).ratio() >= 0.8)
        for i in range(n):
            for j in range(i + 1, n):
                k = 0
                while j + k < n and i + k < j and same(L[i + k][1], L[j + k][1]) and k < 8:
                    k += 1
                if k >= 2 and not (i and j and same(L[i - 1][1], L[j - 1][1])):
                    for s0 in (i, j):
                        key = (min(k, 4), -abs(L[s0][0] - a))
                        if best is None or key > best[0]:
                            best = (key, s0, s0 + k - 1)
        if best:
            i0, stop = best[1:]
    i1 = i0
    gap = lambda i: L[i + 1][0] - end[i] > 3.0              # далі довгий програш: у короткому ролику це порожній екран
    while stop is not None and i1 < stop and not gap(i1) and end[i1 + 1] - L[i0][0] <= want * 1.35:      # приспів — цілий, якщо влазить
        i1 += 1
    while i1 + 1 < n and not gap(i1) and end[i1] - L[i0][0] < want * 0.8 and end[i1 + 1] - L[i0][0] <= want * 1.3:
        i1 += 1
    if i1 + 1 < n and not gap(i1) and i1 != stop and abs(end[i1 + 1] - L[i0][0] - want) < abs(end[i1] - L[i0][0] - want) and end[i1 + 1] - L[i0][0] <= want * 1.3:
        i1 += 1
    lead = 0.6                                            # запас: база часу буває неточна, а перше слово втрачати не можна
    if i0 and L[i0][0] - end[i0 - 1] < 0.3:
        lead = 0.35
    s, e = max(0.0, L[i0][0] - lead), min(total, end[i1] - (0.12 if i1 + 1 < n and end[i1] >= L[i1 + 1][0] - 0.01 else -0.4))
    return [round(s, 2), round(e, 2)] if e - s >= 3 else None


def best_range(song, length, text="", total=0.0, lead=0.0):
    """Найкращий шматок потрібної довжини: за звуком, а якщо відомий час рядків — рівно по них."""
    a = best_segment(song, length, lead)
    b = min(float(total or a + length), a + float(length))
    return line_range(text, a, b, total, chorus=True) or [a, b]


def best_segments(song, length, count):
    """Кілька найкращих шматків, що не перетинаються (для кількох роликів з однієї пісні)."""
    score, win = segment_scores(song, length)
    if score.size <= 1:
        return [0.0]
    order = sorted(range(score.size), key=lambda i: -score[i])
    picked = []
    for i in order:
        if all(abs(i - p) >= win for p in picked):
            picked.append(i)
            if len(picked) >= count:
                break
    return sorted(round(i * 0.5, 1) for i in picked)


def song_mood(song, start, end, lyrics=""):
    """«Здивуй мене»: темп, енергія, яскравість і лад шматка пісні + настрій тексту → настрій ролика."""
    import numpy as np
    start = max(0.0, float(start)); end = max(start + 6.0, float(end))
    sr = 8000
    x = load_pcm(song, sr, 1, start, min(60.0, end - start))[0]
    if x.size < sr * 6 and start > 0:                   # шматок за кінцем пісні — беремо з початку
        start, end = 0.0, end - start
        x = load_pcm(song, sr, 1, 0.0, min(60.0, end))[0]
    if x.size < sr * 3:
        raise ValueError("Шматок пісні закороткий")
    # темп
    bpm = 0
    try:
        b = beat_grid(song, start, min(end, start + 40))
        if len(b) >= 4:
            bpm = round(60 / ((b[-1] - b[0]) / (len(b) - 1)))
    except Exception:
        pass
    # енергія (гучність і «щільність» ударів) і яскравість (центр спектра)
    hop = sr // 2
    n = x.size // hop
    fr = x[: n * hop].reshape(n, hop)
    rms = np.sqrt((fr ** 2).mean(axis=1)) + 1e-9
    db = 20 * np.log10(rms)
    loud = float(np.clip((np.median(db) + 30) / 22, 0, 1))          # ≈ -30 дБ → 0, ≈ -8 дБ → 1
    spec = np.abs(np.fft.rfft(fr * np.hanning(hop), axis=1))
    freqs = np.fft.rfftfreq(hop, 1 / sr)
    cent = float((spec * freqs).sum() / max(spec.sum(), 1e-9))
    bright = float(np.clip((cent - 500) / 1300, 0, 1))
    # лад: мажор чи мінор (профілі Крумгансля)
    ok = (freqs > 80) & (freqs < 2000)
    pc = np.round(12 * np.log2(freqs[ok] / 440.0)).astype(int) % 12
    ch = np.array([spec[:, ok][:, pc == k].sum() for k in range(12)])
    ch = np.roll(ch, -3)                                             # від «до»
    maj = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    mnr = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    cm = max(np.corrcoef(ch, np.roll(maj, k))[0, 1] for k in range(12))
    cn = max(np.corrcoef(ch, np.roll(mnr, k))[0, 1] for k in range(12))
    minor = bool(cn > cm)
    # текст
    t = (lyrics or "").lower()
    love = sum(t.count(w) for w in ("кохан", "любл", "любов", "серц", "цілу", "обійм", "ніжн", "мила", "милий", "love", "heart"))
    sad = sum(t.count(w) for w in ("сльоз", "плак", "сум", "біль", "болить", "самот", "прощ", "розлук", "сам ", "сама ", "темряв", "холод"))
    party = sum(t.count(w) for w in ("танц", "вечірк", "гуля", "драйв", "кайф", "вогонь", "party", "dance"))
    # «ударність»: скільки різких атак за секунду (барабани — багато, балада — мало)
    h2 = 160                                            # 20 мс
    m = x.size // h2
    e = np.sqrt((x[: m * h2].reshape(m, h2) ** 2).mean(axis=1)); e = e + max(1e-4, 0.1 * float(np.median(e)))   # тиша не дає «атак»
    e = np.convolve(e, np.ones(3) / 3, mode="same")    # биття нот між собою — не атака
    le = np.log(e)
    fl = np.maximum(0, le - np.concatenate([le[:2], le[:-2]]))   # приріст за 40 мс
    peaks, last = 0, -99
    for i in np.flatnonzero(fl > 0.3):
        if i - last >= 6:                               # не частіше ніж раз на 120 мс
            peaks += 1; last = i
    dens = float(np.clip((peaks / (m * 0.02) - 0.8) / 3.5, 0, 1))
    fast = bpm >= 118
    slow = 0 < bpm < 92
    tempo = min(max(bpm - 70, 0), 80) / 80 if bpm else 0.5
    energy = round(0.35 * loud + 0.35 * dens + 0.30 * tempo, 2)
    if party >= 3:
        mood = "dance"
    elif energy >= 0.68 or (fast and energy > 0.55):
        mood = "energetic"
    elif fast or (energy >= 0.55 and not minor) or (energy >= 0.45 and loud > 0.65 and not minor):
        mood = "dance"
    elif love >= 3 and not (sad > love):
        mood = "romantic"
    elif (minor and (slow or energy < 0.45)) or sad >= 3:
        mood = "sad"
    elif slow or energy < 0.4:
        mood = "calm"
    else:
        mood = "dreamy" if minor or bright < 0.4 else "calm"
    return {"bpm": bpm, "energy": energy, "bright": round(bright, 2), "minor": minor, "loud": round(loud, 2), "dens": round(dens, 2),
            "love": love, "sad": sad, "party": party, "mood": mood}


_beat_cache = {}


def beat_grid(song, start, end):
    """Удари (долі такту) в пісні. Темп спершу оцінюється на всьому шматку, а далі удари ведуться один за одним
    (динамічне програмування), тож сітка не «відпливає» від музики навіть на повній пісні чи коли темп трохи гуляє."""
    import numpy as np
    try:
        key = (str(song), Path(song).stat().st_mtime, round(float(start), 2), round(float(end), 2))
    except OSError:
        key = None
    if key in _beat_cache:
        return list(_beat_cache[key])
    sr, hop = 8000, 80                                    # 10 мс
    off = max(0.0, start - 8)
    x = load_pcm(song, sr, 1, off, (end - start) + 16)[0]
    n = x.size // hop
    if n < 200:
        return []
    e = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(axis=1))
    flux = np.maximum(0, np.diff(np.log(e + 1e-4 * float(e.max() or 1)), prepend=0))
    flux[0] = 0
    flux -= np.convolve(flux, np.ones(20) / 20, mode="same")
    flux = np.maximum(flux, 0)
    size = 1 << int(np.ceil(np.log2(2 * n)))              # автокореляція через FFT: повна пісня — за частки секунди
    f = np.fft.rfft(flux, size)
    ac = np.fft.irfft(f * np.conj(f), size)[:n]
    lo, hi = int(60 / 180 / 0.01), int(60 / 70 / 0.01)    # 70–180 ударів на хвилину
    k = lo + int(np.argmax(ac[lo:hi]))
    y0, y1, y2 = ac[k - 1], ac[k], ac[k + 1]
    d = y0 - 2 * y1 + y2
    per = k + (0.5 * (y0 - y2) / d if d < 0 else 0.0)     # точніше за 10 мс
    fl = np.convolve(flux, [0.25, 0.5, 0.25], mode="same")
    fl = fl / (float(fl.std()) or 1.0)
    score, prev = fl.copy(), np.full(n, -1)
    w0, w1 = int(round(per * 0.6)), int(round(per * 1.6))
    lag = np.arange(w0, w1 + 1)
    pen = -60.0 * np.log(lag / per) ** 2
    for t in range(w1, n):
        c = score[t - lag] + pen
        i = int(np.argmax(c))
        if c[i] > 0:
            score[t] = fl[t] + c[i]
            prev[t] = t - lag[i]
    t = n - int(per) + int(np.argmax(score[-int(per):]))
    out = []
    while t >= 0:
        out.append(t)
        t = prev[t]
    b = np.array(out[::-1], float)
    if len(b) >= 8:                                       # легке згладжування: поодинокі «стрибки» на 1–3 кадри прибираються
        i = np.arange(len(b))
        s_ = b.copy()
        for q in range(len(b)):
            u, v = max(0, q - 6), min(len(b), q + 7)
            c1, c0 = np.polyfit(i[u:v], b[u:v], 1)
            s_[q] = c1 * q + c0
        b = s_
    while len(b) and b[0] - per >= 0:                     # тихий початок: сітка продовжується назад рівним кроком
        b = np.concatenate([[b[0] - per], b])
    res = [round(float(off + v * 0.01), 3) for v in b]
    if key:
        if len(_beat_cache) > 40:
            _beat_cache.clear()
        _beat_cache[key] = res
    return list(res)


def bar_phase(song, start, beats):
    """Який із чотирьох ударів — «раз»: там зазвичай найсильніший бас. Повертає 0–3 (номер удару в списку)."""
    import numpy as np
    if len(beats) < 8:
        return 0
    sr = 4000
    x = load_pcm(song, sr, 1, max(0.0, beats[0]), beats[-1] - beats[0] + 0.5)[0]
    low = np.convolve(x, np.ones(16) / 16, mode="same")   # лишаються низькі частоти (бочка, бас)
    en = []
    for t in beats:
        i = int((t - max(0.0, beats[0])) * sr)
        seg = low[i: i + int(0.14 * sr)]
        en.append(float(np.sqrt((seg ** 2).mean())) if seg.size else 0.0)
    en = np.array(en)
    med = np.median(en) or 1.0
    en = np.minimum(en / med, 3.0)
    return int(np.argmax([en[k::4].mean() for k in range(4)]))


def cover_colors(img):
    """Темний і світлий кольори з обкладинки — для власної теми."""
    import numpy as np
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(img), "-vf", "scale=24:24", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, creationflags=NO_WINDOW).stdout
    px = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(float)
    if px.size == 0:
        raise ValueError("Не вдалось прочитати обкладинку")
    w = np.array([0.299, 0.587, 0.114])
    lum = px @ w
    sat = px.max(axis=1) - px.min(axis=1)
    dark_pool = px[lum <= np.percentile(lum, 35)]
    light_pool = px[lum >= np.percentile(lum, 65)]

    def vivid(pool):                                      # найнасиченіша третина кольорів
        sp = pool.max(axis=1) - pool.min(axis=1)
        return pool[np.argsort(-sp)[: max(1, len(pool) // 3)]].mean(axis=0)
    d, l = vivid(dark_pool), vivid(light_pool)
    # чіткий контраст: темний — глибоко темний, світлий — майже білий, але з відтінком обкладинки
    d = d * (38.0 / max(1.0, float(d @ w))) if float(d @ w) > 38 else d
    l = l + (255 - l) * 0.8
    hx = lambda c: "#" + "".join(f"{int(max(0, min(255, v))):02x}" for v in c)
    return hx(d), hx(l)


def environment_check():
    """Що з потрібного є на комп'ютері — для попереджень у програмі."""
    import shutil as _sh
    issues = []
    for exe, name in ((FFMPEG, "FFmpeg"), (FFPROBE, "ffprobe")):
        if not (Path(exe).exists() or _sh.which(str(exe))):
            issues.append(f"Не знайдено {name} — без нього відео не зробити. {FIX_HINT}")
    try:
        free = _sh.disk_usage(str(DATA_DIR if DATA_DIR.exists() else Path.home())).free / 2 ** 30
        if free < 2:
            issues.append(f"На диску лишилось {free:.1f} ГБ — звільни місце, інакше ролики можуть не зберегтись.")
    except OSError:
        pass
    ram = free_ram_gb()
    if ram is not None and ram < 1.5:
        issues.append(f"Вільної пам'яті лише {ram:.1f} ГБ — закрий зайві програми, розпізнавання може бути повільним.")
    return issues


def total_ram_gb():
    return free_ram_gb(total=True) or 0


def free_ram_gb(total=False):
    try:
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return (m.ullTotalPhys if total else m.ullAvailPhys) / 2 ** 30
        return os.sysconf("SC_PHYS_PAGES" if total else "SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2 ** 30
    except Exception:
        return None


def fit_clips(clips, length, td=0.4):
    """Підганяє тривалість кліпів під вибраний шматок пісні.
    Довші — пропорційно підрізаються, коротші — пропорційно подовжуються (кліп повторюється)."""
    n = len(clips)
    if not n:
        return clips
    durs = [float(c["duration"]) for c in clips]
    need = length + td * (n - 1)
    k = need / max(1e-6, sum(durs))
    for c, d in zip(clips, durs):
        c["source_duration"] = d
        c["duration"] = round(max(0.5, d * k), 3)
    return clips


def video_total(clips, td=0.4):
    durs = [float(c["duration"]) for c in clips]
    return max(0.5, sum(durs) - td * max(0, len(durs) - 1))


def font_family(path):
    """Назва шрифту з .ttf/.otf (таблиця name), щоб передати її в libass."""
    import struct
    try:
        with open(path, "rb") as fh:                      # лише таблиця назв, а не весь файл — у Windows сотні шрифтів
            head = fh.read(12)
            num = struct.unpack(">H", head[4:6])[0]
            tabs = fh.read(16 * num)
            for i in range(num):
                tag, _, off, ln = struct.unpack(">4sIII", tabs[16 * i: 16 + 16 * i])
                if tag != b"name":
                    continue
                fh.seek(off)
                data = fh.read(ln)
                fmt_, count, sto = struct.unpack(">HHH", data[:6])
                best = None
                for k in range(count):
                    pid, eid, lid, nid, l2, o2 = struct.unpack(">6H", data[6 + 12 * k: 18 + 12 * k])
                    if nid in (1, 16) and pid == 3:
                        s = data[sto + o2: sto + o2 + l2].decode("utf-16-be", "ignore")
                        if nid == 16 or best is None:
                            best = s
                return best
    except Exception:
        return None
    return None


def custom_fonts():
    out = []
    if FONTS_DIR.is_dir():
        for f in sorted(FONTS_DIR.iterdir()):
            if f.suffix.lower() in (".ttf", ".otf"):
                name = font_family(f)
                if name and name not in out:
                    out.append(name)
    return out


def song_span(project):
    song = project["song"]
    start = float(project.get("song_start", 0))
    full = media_duration(song)
    dur = float(project.get("song_duration", 0)) or (full - start)
    return start, max(0.5, min(dur, full - start))


def layout_clips(clips, total):
    """Розкладає кліпи на часовій шкалі. Останній кліп завжди тягнеться до кінця пісні."""
    out, t = [], 0.0
    n = len(clips)
    for i, c in enumerate(clips):
        remaining = total - t
        if remaining <= 0.05:
            break
        last = i == n - 1
        dur = remaining if last else min(max(float(c.get("duration", 3)), 0.3), remaining)
        item = {"path": c["path"], "src_start": float(c.get("src_start", 0)),
                "focus": float(c.get("focus", 0.5)), "t": t, "dur": dur,
                "trans": "cut", "td": 0.0, "index": i}
        out.append(item)
        if last or dur >= remaining - 1e-6:
            break
        trans = c.get("transition", "cut")
        if trans != "cut":
            nxt = float(clips[i + 1].get("duration", 3)) if i + 1 < n - 1 else 1e9
            td = min(float(c.get("trans_dur", 0.5)), dur * 0.45, nxt * 0.45)
            if td >= 0.04:
                item["trans"], item["td"] = trans, td
        t += dur - item["td"]
    if out:
        last = out[-1]
        last["trans"], last["td"] = "cut", 0.0
        last["dur"] = total - last["t"]
        if len(out) > 1:
            prev = out[-2]
            rest = total - prev["t"] - prev["dur"]
            if prev["td"] > 9 * rest:
                prev["td"] = 9 * rest
                if prev["td"] < 0.04:
                    prev["trans"], prev["td"] = "cut", 0.0
                last["t"] = prev["t"] + prev["dur"] - prev["td"]
                last["dur"] = total - last["t"]
    return out


def clip_at(layout, t):
    for c in reversed(layout):
        if t >= c["t"]:
            return c
    return layout[0]


def _clip_filter(i, c, W, H, fps):
    fx = min(max(c["focus"], 0.0), 1.0)
    return (f"[{i}:v]setpts=PTS-STARTPTS,fps={fps},trim=duration={c['dur']:.3f},setpts=PTS-STARTPTS,"
            f"scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H}:(iw-{W})*{fx:.3f}:(ih-{H})/2,setsar=1,format=yuv420p,settb=AVTB[v{i}]")


# ---- якість готового відео: рівень стиснення, розмір кадру, кадрів за секунду
VQ = {
    "normal": {"name": "Звичайна", "preset": "veryfast", "crf": 19, "ab": "192k", "qsv": True,
               "hint": "швидко, добре для чернеток і перегляду"},
    "high":   {"name": "Висока", "preset": "fast", "crf": 15, "ab": "256k", "qsv": False,
               "hint": "майже без втрат на око, монтаж трохи довший"},
    "max":    {"name": "Найвища", "preset": "fast", "crf": 11, "ab": "320k", "qsv": False,
               "hint": "без видимих втрат, найбільший файл, монтаж ~1,5× довший"},
}
VRES = {"1080": 1.0, "1440": 4 / 3, "2160": 2.0}
VRES_NAMES = {"1080": "Full HD (1080p)", "1440": "2K (1440p)", "2160": "4K (2160p)"}
VFPS = (30, 60)
VQ_DEFAULT = {"q": "normal", "res": "1080", "fps": 30}


def vq_clean(v):
    v = v if isinstance(v, dict) else {}
    q = v.get("q") if v.get("q") in VQ else VQ_DEFAULT["q"]
    res = str(v.get("res")) if str(v.get("res")) in VRES else VQ_DEFAULT["res"]
    try:
        fps = int(v.get("fps") or 30)
    except (TypeError, ValueError):
        fps = 30
    return {"q": q, "res": res, "fps": fps if fps in VFPS else 30}


def vq_of(project):
    """Якість ролика. Чернетка завжди звичайна, 1080p-половинка, 30 к/с."""
    v = vq_clean(project.get("vq"))
    if project.get("draft"):
        v = {**VQ_DEFAULT}
    return v


def vq_scale(project, W, H):
    k = VRES[vq_of(project)["res"]]
    return int(round(W * k / 2)) * 2, int(round(H * k / 2)) * 2


def vq_allows_qsv(project):
    return VQ[vq_of(project)["q"]]["qsv"]


def video_enc_args(project, encoder="x264", tune=None):
    """Аргументи кодувальника для фінального відео (ті самі для кожного шматка — щоб склеювалось без перекодування)."""
    v = vq_of(project)
    q = VQ[v["q"]]
    if encoder == "qsv" and q["qsv"]:
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "21", "-pix_fmt", "nv12"]
    a = ["-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]), "-profile:v", "high", "-pix_fmt", "yuv420p"]
    if v["q"] == "normal":
        if tune:
            a += ["-tune", tune]
    else:                       # aq-mode 3 — менше «сходинок» на темних плавних градієнтах
        a += ["-x264-params", "aq-mode=3:aq-strength=0.9"]
    return a


def audio_bitrate(project):
    return VQ[vq_of(project)["q"]]["ab"]


def vq_label(project):
    v = vq_of(project)
    return f"{VQ[v['q']]['name']} · {VRES_NAMES[v['res']]} · {v['fps']} к/с"


def build_render_cmd(project, out_path, workdir, preview=False, progress=True, encoder="x264", hwaccel=False):
    """Готує команду FFmpeg для прев'ю (без тексту, мала якість) або фінального експорту."""
    W, H = frame_size(project)
    fps = 30
    if not preview:
        W, H = vq_scale(project, W, H)
        fps = vq_of(project)["fps"]
    if preview:
        k = 540 / max(W, H) if max(W, H) > 540 else 1
        W, H = int(W * k) // 2 * 2, int(H * k) // 2 * 2
        fps = 25
    start, total = song_span(project)
    lay = layout_clips(project["clips"], total)
    if not lay:
        raise ValueError("Додай хоча б одне відео")
    cmd = [FFMPEG, "-y", "-v", "error", "-nostats"]
    if progress:
        cmd += ["-progress", "pipe:1"]
    for c in lay:
        if hwaccel:                                   # декодування відео відеокартою (якщо вміє)
            cmd += ["-hwaccel", "auto"]
        cmd += ["-stream_loop", "-1", "-ss", f"{c['src_start']:.3f}", "-i", str(c["path"])]
    cmd += ["-ss", f"{start:.3f}", "-t", f"{total:.3f}", "-i", str(project["song"])]
    parts = [_clip_filter(i, c, W, H, fps) for i, c in enumerate(lay)]
    cur = "v0"
    for i in range(1, len(lay)):
        prev = lay[i - 1]
        if prev["trans"] == "cut":
            parts.append(f"[{cur}][v{i}]concat=n=2:v=1:a=0[x{i}]")
        else:
            parts.append(f"[{cur}][v{i}]xfade=transition={prev['trans']}:"
                         f"duration={prev['td']:.3f}:offset={lay[i]['t']:.3f}[x{i}]")
        cur = f"x{i}"
    wm = phrase_style(project.get("style"), {})
    if not preview and (project.get("phrases") or (wm.get("wm_on") and wm.get("wm_text"))):
        write_ass(project.get("phrases", []), project.get("style", {}), W, H, Path(workdir) / "subs.ass", total)
        fonts = ":fontsdir=fonts" if _copy_fonts(workdir) else ""
        parts.append(f"[{cur}]subtitles=filename=subs.ass{fonts}[vout]")
    else:
        parts.append(f"[{cur}]null[vout]")
    na = len(lay)
    fade_st = max(0.0, total - 0.5)
    parts.append(f"[{na}:a]{audio_chain(project, total)}[aout]")
    graph = ";".join(parts)
    # для журналу/діагностики; сам граф передаємо прямо в команді —
    # -filter_complex_script прибрали в нових версіях FFmpeg
    (Path(workdir) / ("graph_preview.txt" if preview else "graph.txt")).write_text(graph, encoding="utf-8")
    cmd += ["-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
            "-t", f"{total:.3f}"]
    if preview:
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-g", "10",
                "-c:a", "aac", "-b:a", "128k"]
    else:                                          # якість — з налаштування ролика (Quick Sync лише для «Звичайної»)
        cmd += [*video_enc_args(project, encoder), "-c:a", "aac", "-b:a", audio_bitrate(project), "-movflags", "+faststart"]
    if preview:
        cmd += ["-pix_fmt", "yuv420p"]
    cmd += [str(Path(out_path).resolve())]
    return [str(c) for c in cmd], total


LOOP_X = 0.8             # зациклений ролик: стільки секунд кінця плавно «заходить» у початок


def is_loop(project):
    return bool(project.get("loop") or (project.get("lyric") or {}).get("loop"))


# Н86: характер звуку (до вирівнювання гучності)
AUDIO_EQ = {
    "bass": "bass=g=5:f=100:w=0.7,",
    "voice": "equalizer=f=2800:t=q:w=1.1:g=3.5,equalizer=f=250:t=q:w=1:g=-2,",
    "warm": "bass=g=2.5:f=150,treble=g=-2.5:f=6000,",
    "bright": "treble=g=3:f=7000,",
    "radio": "highpass=f=320,lowpass=f=3600,acompressor=threshold=0.12:ratio=4,",
}
AUDIO_EQ_NAMES = {"": "Як у пісні", "bass": "Більше басу", "voice": "Ясніший голос", "warm": "Тепліше", "bright": "Яскравіше",
                  "radio": "Старе радіо"}


def audio_chain(project, total, fades=True):
    vol = float(project.get("volume", 1.0) or 1.0)
    chain = AUDIO_EQ.get((project.get("lyric") or {}).get("audio_eq") or project.get("audio_eq") or "", "")
    li = project.get("loud_i", -14)
    if project.get("loudnorm", True) and li not in (None, "off"):
        # гучність як у соцмережах (−14 LUFS): ролик не тихіший і не гучніший за інші в стрічці.
        # Раніше цей рядок замінював ланцюжок — і вибраний «тембр» (більше басу, ясніший голос…) губився
        chain += f"loudnorm=I={float(li):g}:TP=-1.5:LRA=11,aresample=44100,"
    if fades and not is_loop(project):
        if project.get("echo_tail") or (project.get("lyric") or {}).get("echo_tail"):
            # відлуння в кінці: останні 1,8 с звук «розчиняється» з луною, а не обривається
            t0 = max(0.0, total - 1.8)
            chain += (f"asplit[et0][et1];[et1]atrim={t0:.3f},asetpts=PTS-STARTPTS,aecho=0.8:0.7:220|440:0.45|0.3,"
                      f"adelay={int(t0 * 1000)}|{int(t0 * 1000)},volume=0.7[et2];[et0][et2]amix=inputs=2:duration=first:normalize=0,")
        chain += f"afade=t=in:d=0.3,afade=t=out:st={max(0.0, total - 1.0):.3f}:d=1.0"
    else:
        chain += "anull"
    if abs(vol - 1.0) > 0.01:
        chain += f",volume={vol:.2f}"
        if vol > 1.0:
            chain += ",alimiter=limit=0.97:level=false"
    return chain


def audio_args(project, start, total, idx):
    """Звук для ролика: шматок пісні (+ трохи відділеного голосу, якщо ввімкнено «Підсилити голос»).
    Зациклений ролик: те, що звучить одразу після кінця шматка, тихо вплітається в його початок —
    коли TikTok крутить ролик по колу, стику не чути. idx — номер першого аудіовходу в команді FFmpeg."""
    loop = is_loop(project)
    ext = LOOP_X if loop else 0.0
    args = ["-ss", f"{start:.3f}", "-t", f"{total + ext:.3f}", "-i", str(project["song"])]
    vb = float((project.get("lyric") or {}).get("vboost") or project.get("vboost") or 0)
    voc = project.get("vocals_wav")
    parts = [f"[{idx}:a]aresample=44100[mx]"]
    cur = "mx"
    if vb > 0 and voc and Path(voc).exists():
        args += ["-i", str(voc)]                          # голос уже відділено при розпізнаванні — додаємо його поверх
        parts.append(f"[{idx + 1}:a]aresample=44100,volume={0.15 + 0.5 * min(1.0, vb):.2f}[vb]")
        parts.append(f"[{cur}][vb]amix=inputs=2:duration=first:normalize=0[mv]")
        cur = "mv"
    if loop:
        parts.append(f"[{cur}]asplit[h][t]")
        parts.append(f"[h]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={ext:.2f}[h2]")
        parts.append(f"[t]atrim={total:.3f}:{total + ext:.3f},asetpts=PTS-STARTPTS,afade=t=out:d={ext:.2f}[t2]")
        parts.append("[h2][t2]amix=inputs=2:duration=first:normalize=0[lp]")
        cur = "lp"
    parts.append(f"[{cur}]{audio_chain(project, total)},atrim=0:{total:.3f}[aout]")
    return args + ["-filter_complex", ";".join(parts), "-map", "0:v", "-map", "[aout]"]


def build_audio_remux_cmd(project, src_video, out):
    """Лише новий звук (інша гучність) до вже змонтованого відео — без перекодування картинки."""
    start, total = song_span(project)
    return [FFMPEG, "-y", "-v", "error", "-i", str(src_video), *audio_args(project, start, total, 1), "-c:v", "copy", "-c:a", "aac", "-b:a", audio_bitrate(project), "-t", f"{total:.3f}",
            "-movflags", "+faststart", str(out)]


def _copy_fonts(workdir):
    if FONTS_DIR.is_dir() and any(FONTS_DIR.iterdir()):
        dst = Path(workdir) / "fonts"
        dst.mkdir(parents=True, exist_ok=True)
        for f in FONTS_DIR.iterdir():                    # шрифт міг оновитись, поки ролик лежав у роботі
            d = dst / f.name
            if f.is_file() and (not d.exists() or d.stat().st_size != f.stat().st_size):
                shutil.copy2(f, d)
        return True
    return False


def preview_key(project):
    W, H = frame_size(project)
    start, total = song_span(project)
    data = [W, H, str(project["song"]), start, total,
            [(str(c["path"]), Path(c["path"]).stat().st_mtime) for c in project["clips"]],
            layout_clips(project["clips"], total)]
    return hashlib.md5(json.dumps(data, default=str).encode()).hexdigest()


def render_frame(project, t, out_png, workdir):
    """Точний кадр у повній якості (з текстом) — для перевірки, як буде у фінальному відео."""
    W, H = frame_size(project)
    _, total = song_span(project)
    lay = layout_clips(project["clips"], total)
    c = clip_at(lay, t)
    src_len = media_duration(c["path"]) or 1
    src_t = (c["src_start"] + (t - c["t"])) % src_len
    write_ass(project.get("phrases", []), project.get("style", {}), W, H, Path(workdir) / "frame.ass", total)
    fonts = ":fontsdir=fonts" if _copy_fonts(workdir) else ""
    fx = min(max(c["focus"], 0.0), 1.0)
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}:(iw-{W})*{fx:.3f}:(ih-{H})/2,"
          f"setsar=1,setpts=PTS-STARTPTS+{t:.3f}/TB,subtitles=filename=frame.ass{fonts}")
    run([FFMPEG, "-y", "-v", "error", "-ss", f"{src_t:.3f}", "-i", c["path"],
         "-vf", vf, "-frames:v", "1", Path(out_png).resolve()], cwd=workdir)


def parse_progress(line, total):
    """Рядок з ffmpeg -progress -> частка 0..1 або None."""
    if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
        try:
            us = int(line.split("=", 1)[1])
            return max(0.0, min(1.0, us / 1e6 / total))
        except ValueError:
            return None
    if line.strip() == "progress=end":
        return 1.0
    return None


# ==================================================================== project ==
def new_project():
    return {"version": 1, "song": "", "song_start": 0.0, "song_duration": 30.0, "lyrics": "",
            "format": "vertical", "clips": [], "phrases": [], "style": dict(DEFAULT_STYLE),
            "model": "medium", "language": "uk", "separate": True}


def save_project(project, path):
    Path(path).write_text(json.dumps(project, ensure_ascii=False, indent=1), encoding="utf-8")


def load_project(path):
    p = new_project()
    p.update(json.loads(Path(path).read_text(encoding="utf-8")))
    st = dict(DEFAULT_STYLE)
    st.update(p.get("style") or {})
    p["style"] = st
    return p


# ======================================================================= 8D ==
# hz — швидкість обертання (кіл за секунду), amount — наскільки звук іде в одне вухо (1 = повністю),
# crossfeed — скільки звуку «перетікає» в інше вухо (менше тиску), echo — простір/зала
EIGHT_D_PRESETS = {
    "soft":    {"name": "М'який", "hz": 0.07, "amount": 0.65, "crossfeed": 0.30,
                "echo": "aecho=0.8:0.7:30|55:0.18|0.10"},
    "classic": {"name": "Класичний", "hz": 0.10, "amount": 0.82, "crossfeed": 0.15,
                "echo": "aecho=0.8:0.75:35|65:0.20|0.12"},
    "hall":    {"name": "Концертна зала", "hz": 0.06, "amount": 0.70, "crossfeed": 0.25,
                "echo": "aecho=0.8:0.6:60|110|170:0.30|0.22|0.15"},
    "slow":    {"name": "Повільне коло", "hz": 0.035, "amount": 0.75, "crossfeed": 0.20,
                "echo": "aecho=0.8:0.7:40|75:0.18|0.10"},
    "strong":  {"name": "Сильний (повний перехід)", "hz": 0.10, "amount": 0.90, "crossfeed": 0.0,
                "echo": "aecho=0.8:0.8:40|70:0.22|0.14"},
    "pendulum": {"name": "Маятник (швидко)", "hz": 0.16, "amount": 0.60, "crossfeed": 0.25,
                 "echo": "aecho=0.8:0.7:30|55:0.16|0.09"},
    "dream":   {"name": "Мрійливий (глибоке відлуння)", "hz": 0.05, "amount": 0.72, "crossfeed": 0.22,
                "echo": "aecho=0.8:0.55:90|160|240:0.34|0.24|0.16"},
}

# Інші версії звуку: уповільнена з відлунням і пришвидшена (відео підлаштовується під темп)
SPEED_VARIANTS = {
    "slowed": {"name": "slowed + reverb", "k": 0.85, "fx": ",aecho=0.8:0.6:70|130:0.35|0.22"},
    "spedup": {"name": "sped up", "k": 1.18, "fx": ""},
}


def build_speed_copy(src_mp4, out_mp4, variant, ab="192k"):
    """Те саме, але кадри не перекодовуються — міняється лише їхній час: 1 с замість пів хвилини і без втрати якості."""
    v = SPEED_VARIANTS[variant]
    k = v["k"]
    return [FFMPEG, "-y", "-v", "error", "-i", str(src_mp4),
            "-filter_complex", f"[0:a]aresample=44100,asetrate=44100*{k},aresample=44100{v['fx']},alimiter=limit=0.95:level=false[a]",
            "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-bsf:v", f"setts=pts=PTS/{k}:dts=DTS/{k}:duration=DURATION/{k}",
            "-c:a", "aac", "-b:a", ab, "-movflags", "+faststart", str(out_mp4)]


def build_speed_cmd(src_mp4, out_mp4, variant, encoder_args, ab="192k"):
    v = SPEED_VARIANTS[variant]
    k = v["k"]
    return [FFMPEG, "-y", "-v", "error", "-i", str(src_mp4),
            "-filter_complex", f"[0:v]setpts=PTS/{k}[v];[0:a]aresample=44100,asetrate=44100*{k},aresample=44100{v['fx']},"
                               f"alimiter=limit=0.95:level=false[a]",
            "-map", "[v]", "-map", "[a]", *encoder_args, "-c:a", "aac", "-b:a", ab,
            "-movflags", "+faststart", str(out_mp4)]


def eight_d_filter(preset="soft", gain_db=0.0):
    pr = EIGHT_D_PRESETS.get(preset, EIGHT_D_PRESETS["soft"])
    f = ("aformat=channel_layouts=stereo,"                                      # моно -> два однакові канали
         "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1,"                       # зводимо в центр
         f"apulsator=hz={pr['hz']}:amount={pr['amount']}")                     # «обертання» L↔R
    if pr["crossfeed"] > 0:
        f += f",crossfeed=strength={pr['crossfeed']}:range=0.5"
    return f + f",{pr['echo']},volume={gain_db:.2f}dB,alimiter=limit=0.95:level=false"


def mean_volume(path, af=None):
    """Середня гучність доріжки в дБ (для вирівнювання 8D з основною версією)."""
    chain = (af + "," if af else "") + "volumedetect"
    r = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", chain, "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", r.stderr)
    return float(m.group(1)) if m else None


def eight_d_gain(src, preset):
    """Скільки дБ додати, щоб 8D звучало так само гучно, як основне відео."""
    a, b = mean_volume(src), mean_volume(src, eight_d_filter(preset))
    if a is None or b is None:
        return 2.0
    return max(0.0, min(15.0, a - b))


def build_8d_cmd(src_mp4, out_mp4, preset="soft", gain_db=None, ab="192k"):
    """Та сама картинка (без перекодування), звук — у 8D. Гучність уже врахована в src."""
    if gain_db is None:
        gain_db = eight_d_gain(src_mp4, preset)
    return [FFMPEG, "-y", "-v", "error", "-i", str(src_mp4), "-map", "0:v:0", "-map", "0:a:0",
            "-c:v", "copy", "-af", eight_d_filter(preset, gain_db), "-c:a", "aac", "-b:a", ab,
            "-movflags", "+faststart", str(out_mp4)]


def build_mp3_cmd(src_mp4, out_mp3):
    return [FFMPEG, "-y", "-v", "error", "-i", str(src_mp4), "-vn", "-map", "0:a:0",
            "-c:a", "libmp3lame", "-b:a", "320k", str(out_mp3)]


def eight_d_path(out):
    out = Path(out)
    return out.with_name(out.stem + " (8D)" + out.suffix)


# ================================================================== batch ==
def plan_batch(videos, songs, per_song, start_mode, td=0.4):
    """videos: [{id, duration}], songs: [{id, duration, path, range?: [start, end]}].
    Відео по черзі ділимо на групи по per_song; кожна група — свій ролик під наступну пісню (по колу).
    Якщо для пісні вибрано шматок вручну — ролик триває рівно цей шматок, відео підганяються під нього."""
    per_song = max(1, int(per_song))
    groups = [videos[i:i + per_song] for i in range(0, len(videos), per_song)]
    offsets, plan = {}, []
    for gi, g in enumerate(groups):
        song = songs[gi % len(songs)]
        rng = song.get("range")
        if rng and rng[1] - rng[0] >= 1:
            s0, s1 = max(0.0, float(rng[0])), min(song["duration"], float(rng[1]))
            plan.append({"index": gi, "videos": [v["id"] for v in g], "song": song["id"],
                         "start": round(s0, 2), "end": round(s1, 2), "length": round(s1 - s0, 2)})
            continue
        length = min(video_total([{"duration": v["duration"]} for v in g], td), song["duration"])
        if start_mode == "chorus":
            start = best_segment(song["path"], length) if song.get("path") else 0.0
        elif start_mode == "seq":
            off = offsets.get(song["id"], 0.0)
            if off + length > song["duration"] + 0.05:
                off = 0.0
            start, offsets[song["id"]] = off, off + length
        else:
            start = 0.0
        plan.append({"index": gi, "videos": [v["id"] for v in g], "song": song["id"],
                     "start": round(start, 2), "length": round(length, 2)})
    return plan


def compare_timings(ref, pred):
    """Точність: ref і pred — списки (слово, час появи, с). Слова зіставляються за текстом.
    Повертає середню/медіанну похибку (мс), частку слів у межах 100 і 250 мс і скільки слів не знайдено."""
    a = [norm(t) for t, _ in ref]
    b = [norm(t) for t, _ in pred]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    errs = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            errs += [round(abs(ref[i1 + k][1] - pred[j1 + k][1]) * 1000) for k in range(i2 - i1)]
    n = len(ref)
    if not errs:
        return {"words": n, "matched": 0, "mean": None, "median": None, "in100": 0, "in250": 0, "missed": n}
    errs.sort()
    return {"words": n, "matched": len(errs), "mean": round(sum(errs) / len(errs)), "median": round(errs[len(errs) // 2]),
            "in100": round(100 * sum(e <= 100 for e in errs) / len(errs)), "in250": round(100 * sum(e <= 250 for e in errs) / len(errs)),
            "missed": n - len(errs)}
