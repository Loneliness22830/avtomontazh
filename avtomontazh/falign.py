# -*- coding: utf-8 -*-
"""
Точне вирівнювання тексту пісні за голосом (forced alignment).

Коли текст пісні відомий, його не треба «вгадувати»: модель MMS (torchaudio) прикладає кожну літеру
готового тексту до відділеного голосу і дає час кожного слова з точністю до сотих секунди.
Експериментально: якщо щось не так (немає torchaudio, текст не збігається зі співом, шматок задовгий) —
лишається звичайне розпізнавання.
"""
MODULE_VERSION = "118"
import re

# українська / російська → латиниця (модель MMS знає лише латинські літери)
_TR = {"а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": "ye", "ж": "zh", "з": "z",
       "и": "y", "і": "i", "ї": "yi", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
       "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh",
       "щ": "shch", "ь": "", "ю": "yu", "я": "ya", "ы": "y", "э": "e", "ъ": "", "ё": "yo",
       "ą": "a", "ę": "e", "ł": "l", "ń": "n", "ó": "o", "ś": "s", "ź": "z", "ż": "z", "ć": "c",
       "ä": "a", "ö": "o", "ü": "u", "ß": "ss", "é": "e", "è": "e", "ê": "e", "à": "a", "á": "a",
       "í": "i", "ñ": "n", "ç": "c", "ú": "u"}
_DIG = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six", "7": "seven",
        "8": "eight", "9": "nine"}
MAX_SECONDS = 150          # довші шматки — звичайне розпізнавання (пам'ять на слабкому ноутбуці)
MIN_MATCH = 0.45           # якщо розпізнаний спів збігається з текстом менше — текст, мабуть, не від цієї пісні


def romanize(word):
    w = word.lower().replace("’", "'").replace("ʼ", "'")
    out = []
    for ch in w:
        if "a" <= ch <= "z":
            out.append(ch)
        elif ch in _TR:
            out.append(_TR[ch])
        elif ch in _DIG:
            out.append(_DIG[ch])
    return re.sub(r"[^a-z]", "", "".join(out))


def align_words(words, aligner, total):
    """words — слова тексту (рядки); aligner(list_of_romanized) → список (s, e, score) у секундах для кожного.
    Слова без латинських літер після транслітерації (емодзі, символи) ставляться між сусідами.
    Повертає [{"text", "s", "e", "p"}]."""
    rom = [romanize(w) for w in words]
    keep = [i for i, r in enumerate(rom) if r]
    if not keep:
        return None
    spans = aligner([rom[i] for i in keep])
    if not spans or len(spans) != len(keep):
        return None
    times = [None] * len(words)
    for i, (s, e, sc) in zip(keep, spans):
        times[i] = (max(0.0, s), min(total, max(e, s + 0.05)), sc)
    for i in range(len(words)):                   # дірки — між сусідами
        if times[i] is None:
            prev = next((times[j] for j in range(i - 1, -1, -1) if times[j]), None)
            nxt = next((times[j] for j in range(i + 1, len(words)) if times[j]), None)
            s = prev[1] if prev else (nxt[0] - 0.2 if nxt else 0.0)
            e = nxt[0] if nxt else s + 0.2
            times[i] = (s, max(e, s + 0.05), 0.3)
    return [{"text": w, "s": round(t[0], 3), "e": round(t[1], 3), "p": round(float(t[2]), 2)} for w, t in zip(words, times)]


_MODEL = {}


def mms_aligner(audio16k, on_stage=None):
    """Справжній вирівнювач на моделі MMS (torchaudio). audio16k — numpy float32 моно 16 кГц."""
    import torch
    from torchaudio.pipelines import MMS_FA as bundle
    if "m" not in _MODEL:
        if on_stage:
            on_stage("Завантажую модель точного вирівнювання (перший раз качається ~1,2 ГБ)…")
        m = bundle.get_model(with_star=False)
        m.eval()
        _MODEL.update(m=m, tok=bundle.get_tokenizer(), al=bundle.get_aligner(), sr=bundle.sample_rate)
    m, tok, al, sr = _MODEL["m"], _MODEL["tok"], _MODEL["al"], _MODEL["sr"]
    wav = torch.from_numpy(audio16k.reshape(1, -1).copy())
    with torch.inference_mode():
        emission, _ = m(wav)

    def run(rom_words):
        spans = al(emission[0], tok(rom_words))
        ratio = wav.size(1) / emission.size(1) / sr
        out = []
        for sp in spans:
            n = sum(len(x) for x in sp) or 1
            score = sum(float(x.score) * len(x) for x in sp) / n
            out.append((sp[0].start * ratio, sp[-1].end * ratio, score))
        return out
    return run
