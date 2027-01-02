"""Шаблони за надісланими роликами: коло, смуга, поділений кадр, рвані й хвилясті літери, шлейф, друк по літерах…

Тут лише малювання подій тексту; кольори, шрифти й набір прийомів кожного шаблону — у lyric.TEMPLATES.
Фон за можливості віддається у info["boxes"] (його малює сам FFmpeg — це в рази швидше), решта — графіка ASS."""
import math
import random

import engine as E

MODULE_VERSION = "122"


def cuts(phrases):
    """Кожне слово — окремий «кадр»: з якого по який час воно головне на екрані."""
    res = []
    for k, ph in enumerate(phrases):
        ws = ph["words"]
        texts = [str(w["text"]).strip() for w in ws]
        for i, w in enumerate(ws):
            t0 = w["_t"]
            t1 = ws[i + 1]["_t"] if i + 1 < len(ws) else ph["_end"]
            if t1 - t0 >= 0.03:
                res.append({"k": k, "i": i, "t0": t0, "t1": t1, "texts": texts, "w": w, "n": len(ws), "end": ph["_end"]})
    return res


def rect(x0, y0, x1, y1):
    return f"m {x0:.0f} {y0:.0f} l {x1:.0f} {y0:.0f} {x1:.0f} {y1:.0f} {x0:.0f} {y1:.0f}"


def star4(R):
    """Чотирипроменева зірка з увігнутими боками, центр у (0,0) — для заставки й колірного «вікна»."""
    k = R * 0.24
    return (f"m 0 {-R:.1f} b {k * .7:.1f} {-k * 1.5:.1f} {k * 1.5:.1f} {-k * .7:.1f} {R:.1f} 0 "
            f"b {k * 1.5:.1f} {k * .7:.1f} {k * .7:.1f} {k * 1.5:.1f} 0 {R:.1f} "
            f"b {-k * .7:.1f} {k * 1.5:.1f} {-k * 1.5:.1f} {k * .7:.1f} {-R:.1f} 0 "
            f"b {-k * 1.5:.1f} {-k * .7:.1f} {-k * .7:.1f} {-k * 1.5:.1f} 0 {-R:.1f}")


def flower(R):
    pts = []
    for i in range(48):
        a = i * math.pi / 24
        r = R * (0.80 + 0.20 * math.cos(8 * a))
        pts.append(f"{R + r * math.cos(a):.1f} {R + r * math.sin(a):.1f}")
    return "m " + pts[0] + " l " + " ".join(pts[1:])


class Pen:
    """Спільне для всіх шаблонів цього файлу: кольори, розміри, малювання слова великим і дрібним."""

    def __init__(self, L, info, W, H, st, T, dark, light, seed):
        import lyric as X
        self.X, self.L, self.info, self.W, self.H, self.st, self.T = X, L, info, W, H, st, T
        self.dark, self.light, self.seed = dark, light, seed
        self.S = min(W, H)
        self.cx, self.cy = W / 2, H / 2 + float(st.get("y_off") or 0) * H
        self.k = float(st.get("size", 1.0))
        self.fs, self.fb = st.get("font_small") or T.get("small", "Avt Round"), st.get("font_big") or T.get("big", "Avt Cond")
        self.ms, self.mb = X.metrics_for(self.fs), X.metrics_for(self.fb)
        self.sx = T.get("big_sx", 100)
        self.bgfix = bool(st.get("bg_media") or st.get("bg_anim") == "gradient")
        self.col = X.col
        if self.bgfix:                                    # на фото темно-червоний чи фіолетовий текст губиться — висвітлюємо
            for _ in range(8):
                r, g, b = [int(self.light[i:i + 2], 16) / 255 for i in (1, 3, 5)]
                if 0.30 * r + 0.59 * g + 0.11 * b >= 0.62:
                    break
                self.light = X.mix(self.light, "#ffffff", 0.2)

    def w_small(self, s, size):
        return self.ms.width(s, size) if self.ms else len(s) * size * 0.5

    def w_big(self, s, size):
        return (self.mb.width(s, size) if self.mb else len(s) * size * 0.5) * self.sx / 100

    def ev(self, layer, a, b, txt, owner=None):
        if b - a > 0.015:
            self.L.append(self.X.ev(layer, a, b, txt, owner=owner))

    def shape(self, layer, a, b, color, path, x=0, y=0, tags=""):
        self.ev(layer, a, b, f"{{\\an7\\pos({x:.0f},{y:.0f})\\bord0\\shad0\\1c{self.col(color)}{tags}\\p1}}{path}{{\\p0}}")

    def bg(self, a, b, color):
        """Однотонний фон на проміжок часу (базовий темний малювати не треба)."""
        if not self.bgfix and color != self.dark and b > a:
            self.info["boxes"].setdefault(color, []).append((a, b))

    def big_size(self, word, max_w=0.82, max_cap=0.46):
        w100 = max(1.0, self.w_big(word, 100))
        cap = self.mb.cap if self.mb else 0.6
        return min(100 * self.W * max_w / w100, max_cap * min(self.H, self.W * 1.25) / cap) * min(1.0, self.k), cap

    # ---- велике слово
    def big(self, a, b, word, fg, rnd, first=True, bgc=None, **kw):
        T, st = self.T, self.st
        size, cap = self.big_size(word, kw.get("max_w", T.get("big_w", 0.82)), kw.get("max_cap", T.get("big_cap", 0.46)))
        x, y, ms = kw.get("x", self.cx), kw.get("y", self.cy), int((b - a) * 1000)
        c = self.col(fg)
        pop = ""
        an = st.get("anim", "auto")
        if first and an != "none":
            pop = ("\\fad(140,0)" if an == "fade" else "\\blur14\\t(0,180,\\blur0)" if an == "blur"
                   else f"\\fscx{self.sx * T.get('pop', 1.05):.1f}\\fscy{100 * T.get('pop', 1.05):.1f}\\t(0,140,0.5,\\fscx{self.sx}\\fscy100)")
        dim = f"\\t(130,330,\\1c{self.col(kw['dim'])})" if kw.get("dim") else ""
        base = f"\\fn{self.fb}\\fs{size:.0f}\\fscx{self.sx}\\bord0\\shad0\\1c{c}"
        wpx, hpx = self.w_big(word, size), size * cap
        if T.get("halo") and not self.bgfix:              # м'яке світіння довкола літер
            self.ev(4, a, b, f"{{\\an5\\pos({x:.0f},{y:.0f}){base}\\1a&H90&\\blur{self.S * 0.012:.1f}}}{E._esc(word, False)}")
        if T.get("wonky"):
            self.wonky(a, b, word, x, y, size, c, rnd, T["wonky"], dim, first)
        elif T.get("tear") and first and b - a > 0.16:
            t = self.tear(a, b, word, x, y, size, cap, base, rnd)
            self.ev(5, t, b, f"{{\\an5\\pos({x:.0f},{y:.0f}){base}{dim}}}{E._esc(word, False)}")
        else:
            j = f"\\frz{rnd.uniform(-1, 1):.1f}" if T.get("tilt") else ""
            self.ev(5, a, b, f"{{\\an5\\pos({x:.0f},{y:.0f}){base}{j}{pop}{dim}}}{E._esc(word, False)}")
        if T.get("shards"):
            self.shards(a, b, x, y, wpx, hpx, fg, bgc, rnd)
        if st.get("grunge") and bgc and not self.bgfix:
            self.worn(a, b, x, y, wpx, hpx, size, bgc, rnd)
        return size, wpx, hpx

    def wonky(self, a, b, word, x, y, size, c, rnd, amt, dim, first):
        """Хвилясті, ніби вирізані ножицями літери: кожна зі своїм нахилом і висотою, і ледь ворушиться."""
        wid = [self.w_big(ch, size) for ch in word]
        cur, ms = x - sum(wid) / 2, int((b - a) * 1000)
        fx = 0.0
        for i, (ch, wv) in enumerate(zip(word, wid)):
            xc = cur + wv / 2
            cur += wv
            xc = x + (xc - x) * .975                         # трохи щільніше, як витинанка
            if ch == " ":
                continue
            r = [rnd.uniform(-1, 1) for _ in range(6)]
            fx = -fx * 0.4 + r[0] * 0.05 * amt               # сусідні літери хиляться в різні боки — тому не злипаються
            sy, r1 = 100 + r[1] * 3.2 * amt, r[2] * 1.1 * amt
            go = f"\\t(0,{ms},\\frz{r1 + r[3] * 0.7 * amt:.2f}\\fax{fx + r[4] * 0.02 * amt:.3f}\\fscy{sy + r[5] * 1.6:.1f})" if ms > 250 else ""
            pop = "\\1a&H70&\\t(0,70,\\1a&H00&)" if first else ""
            self.ev(5, a, b, f"{{\\an5\\pos({xc:.1f},{y:.1f})\\fn{self.fb}\\fs{size:.0f}\\fscx{self.sx * 1.01:.1f}\\fscy{sy:.1f}\\frz{r1:.2f}"
                             f"\\fax{fx:.3f}\\bord0\\shad0\\1c{c}{pop}{go}{dim}}}{E._esc(ch, False)}")

    def tear(self, a, b, word, x, y, size, cap, base, rnd, text=None, an=5, layer=5, top=None, bot=None):
        """Слово на мить «рветься» горизонтальними смугами, як збій плівки. Повертає час, коли воно стає цілим."""
        top = y - size * cap * 0.62 if top is None else top
        bot = y + size * cap * 0.62 if bot is None else bot
        t = a
        for _ in range(3 if b - a > 0.34 else 2):
            t2 = min(b, t + rnd.uniform(0.045, 0.075))
            ys = sorted([top, bot] + [rnd.uniform(top, bot) for _ in range(rnd.randint(3, 6))])
            for y0, y1 in zip(ys, ys[1:]):
                if y1 - y0 < 2:
                    continue
                dx = rnd.choice((0, 0, rnd.uniform(-1, 1) * self.S * 0.035, rnd.uniform(-1, 1) * self.S * 0.012))
                self.ev(layer, t, t2, f"{{\\an{an}\\pos({x + dx:.0f},{y:.0f})\\clip(0,{y0:.0f},{self.W},{y1:.0f}){base}}}{text or E._esc(word, False)}")
            t = t2
        return t

    def shards(self, a, b, x, y, w, h, fg, bgc, rnd):
        """Гострі скалки вздовж літер: світлі стирчать за край, темні прорізають."""
        t = a
        while t < b - 0.02:
            t2 = min(b, t + (0.10 if t - a < 0.3 else 0.24))
            if b - t2 < 0.06:
                t2 = b
            n = 3 if t - a < 0.3 else 2
            for c, m, far in ((fg, n, 0.62), (bgc, n + 1, 0.50)):
                if not c:
                    continue
                P = []
                for _ in range(m):
                    sx_, y0 = x + rnd.uniform(-0.5, 0.5) * w, y + rnd.uniform(-far, 0.1) * h
                    ln, wd = rnd.uniform(0.25, 0.75) * h, rnd.uniform(0.6, 2.2) * self.S / 540
                    y1 = min(y0 + ln, y + far * h)
                    b1, b2 = rnd.uniform(-1, 1) * self.S * 0.012, rnd.uniform(-1, 1) * self.S * 0.012
                    P.append(f"m {sx_:.1f} {y0:.1f} l {sx_ + b1 + wd:.1f} {(y0 * 2 + y1) / 3:.1f} {sx_ + b2 + wd * .7:.1f} {(y0 + y1 * 2) / 3:.1f} "
                             f"{sx_ + b2:.1f} {y1:.1f} {sx_ + b2 - wd * .5:.1f} {(y0 + y1 * 2) / 3:.1f} {sx_ + b1 - wd * .4:.1f} {(y0 * 2 + y1) / 3:.1f}")
                self.shape(6, t, t2, c, " ".join(P))
            t = t2

    def worn(self, a, b, x, y, w, h, size, bgc, rnd):
        X, bx, by = self.X, x - w / 2, y - h / 2
        P = [X.blob_path(rnd.uniform(bx, bx + w), rnd.uniform(by, by + h), rnd.uniform(0.5, 1.7) * size / 160, rnd) for _ in range(int(w / size * 34))]
        P += [X.scratch_path(rnd.uniform(bx, bx + w), rnd.uniform(by, by + h * .6), rnd.uniform(.15, .5) * h, rnd.uniform(.5, 1.1) * size / 160, rnd)
              for _ in range(int(w / size * 2) + 1)]
        self.shape(6, a, b, bgc, " ".join(P))

    # ---- дрібний рядок, що росте по слову
    def small(self, a, b, shown, all_words, fg, rnd=None, first=False, **kw):
        T = self.T
        size = self.S * T.get("small_k", 0.056) * self.k * kw.get("scale", 1.0) * (1.22 if self.H > self.W * 1.3 else 1)
        x, y, an = kw.get("x", self.cx), kw.get("y", self.cy), kw.get("an", 5)
        fam = kw.get("font", self.fs)
        fm = self.X.metrics_for(fam)
        lines = self.X._wrap_balanced(all_words, fm, size, kw.get("max_w", self.W * 0.8)) if fm else [all_words]
        out, cnt = [], 0
        for ln in lines:
            part = ln[:max(0, len(shown) - cnt)]
            cnt += len(ln)
            if part:
                out.append(" ".join(part))
        txt = "\\N".join(E._esc(o, False) for o in out)
        dim = f"\\t(130,330,\\1c{self.col(kw['dim'])})" if kw.get("dim") else ""
        base = f"\\fn{fam}\\fs{size:.0f}\\bord0\\shad0\\q2\\1c{self.col(fg)}{kw.get('tags', '')}"
        if T.get("halo") and not self.bgfix:
            self.ev(4, a, b, f"{{\\an{an}\\pos({x:.0f},{y:.0f}){base}\\1a&HA0&\\blur{self.S * 0.007:.1f}}}{txt}")
        if kw.get("shadow"):                              # м'яка тінь праворуч униз (ролик «Рожевий захід»)
            self.ev(4, a, b, f"{{\\an{an}\\pos({x + self.S * .014:.0f},{y + self.S * .010:.0f}){base}\\1c{self.col(kw['shadow'])}\\1a&H50&\\blur{self.S * 0.010:.1f}}}{txt}")
        if T.get("tear") and rnd and rnd.random() < 0.35 and b - a > 0.2:
            h = size * 0.6 * len(out)
            a = self.tear(a, b, "", x, y, size, 1, base, rnd, text=txt, an=an, top=y - h, bot=y + h)
        self.ev(5, a, b, f"{{\\an{an}\\pos({x:.0f},{y:.0f}){base}{dim}}}{txt}")
        w = max((fm.width(o, size) if fm else len(o) * size * .5) for o in out) if out else 0
        return size, w, size * 1.0 * len(out)


def _subs(sc, T, st, b1):
    """Довге слово ділиться на «удари»: на кожному фон блимає або колір спалахує."""
    step = T.get("rehit")
    a, b = sc["t0"], b1
    if not step or b - a < step * 1.7:
        return [(a, b)]
    bs = [x for x in (st.get("_beats") or []) if a + 0.16 < x < b - 0.14]
    if not bs:
        n = int((b - a) / step)
        bs = [a + (b - a) * j / n for j in range(1, n)]
    pts = [a]
    for x in bs[:24]:
        if x - pts[-1] >= step * 0.8:
            pts.append(x)
    pts.append(b)
    return list(zip(pts, pts[1:]))


def mix_phrases(L, info, phrases, total, W, H, st, T, dark, light, seed, intro):
    """Головний рушій цих шаблонів: фрази по черзі показуються різними прийомами зі списку T["cycle"]."""
    P = Pen(L, info, W, H, st, T, dark, light, seed)
    X, light = P.X, P.light
    S_, cx, cy = P.S, P.cx, P.cy
    seq = cuts(phrases)
    cyc = T.get("cycle") or ["small", "big"]
    lm = st.get("layout_mode")
    if lm in ("small", "big"):
        cyc = [lm]
    elif lm == "alt":
        cyc = ["small", "big"]
    upper = st.get("uppercase")
    switch = st.get("switch_bg", True) and not P.bgfix
    kinds = []
    for k, ph in enumerate(phrases):
        m = cyc[k % len(cyc)]
        if m == "splitR" and (not kinds or kinds[-1] != "split"):
            m = "small"
        if m == "split" and (k + 1 >= len(phrases) or lm):
            m = "small"
        if m in ("circle", "two") and len(ph["words"]) > 5:
            m = "small"
        kinds.append(m)
    # --- фони: темний/світлий на кожному слові (і ще раз на «ударах» довгого слова)
    flat, lt = [], bool(T.get("start_light"))
    pulse = T.get("pulse")
    for n, sc in enumerate(seq):
        nb = seq[n + 1]["t0"] if n + 1 < len(seq) else total + 0.1
        kind = kinds[sc["k"]]
        if kind in ("split", "splitR"):
            flat.append({**sc, "a": sc["t0"], "b": nb, "vis": sc["t1"], "light": False, "first": True, "kind": kind})
            continue
        for j, (a, b) in enumerate(_subs(sc, T, st, sc["t1"])):
            if switch and (j == 0 or not pulse) and (T.get("flip") != "phrase" or (sc["i"] == 0 and j == 0)):
                lt = not lt
            last = b >= sc["t1"] - 1e-6
            flat.append({**sc, "a": a, "b": nb if last else b, "vis": b, "light": lt and switch, "first": j == 0, "kind": kind})
    if pulse:
        ldim, lmid = X.mix(light, "#000000", pulse), X.mix(light, "#000000", pulse * 0.5)
        ddim = X.mix(dark, "#000000", 0.25)
    if switch and T.get("start_light") and seq and seq[0]["t0"] > intro and not T.get("opener"):
        P.bg(intro, seq[0]["t0"], light)
    if T.get("opener") == "star" and not P.bgfix and seq and seq[0]["t0"] - intro > 0.7:       # зірка росте й заливає кадр світлим
        a, b = intro, min(seq[0]["t0"], intro + 1.1)
        R, need = S_ * 0.08, math.hypot(W, H) * 1.7 / (S_ * 0.08) * 100
        P.ev(1, a, b, f"{{\\an7\\pos({cx:.0f},{cy:.0f})\\bord0\\shad0\\1c{X.col(light)}\\fscx0\\fscy0\\t(0,{int((b - a) * 1000)},2.4,\\fscx{need:.0f}\\fscy{need:.0f})\\p1}}{star4(R)}{{\\p0}}")
        P.bg(b, seq[0]["t0"], light)
    ink = X.mix(dark, "#000000", T["ink"]) if T.get("ink") else dark   # темний текст на світлому — темніший за темний фон
    if T.get("opener") == "dot" and seq and seq[0]["t0"] - intro > 0.7:        # крапка перед першим словом
        a, b, R = intro + .15, seq[0]["t0"], S_ * .012
        P.ev(5, a, b, f"{{\\an7\\pos({cx:.0f},{cy:.0f})\\bord0\\shad0\\1c{X.col(light)}\\fscx0\\fscy0\\t(0,300,.5,\\fscx100\\fscy100)"
                      f"\\t({int((b - a) * 1000) - 160},{int((b - a) * 1000)},\\fscx260\\fscy260)\\p1}}{X.ellipse_path(0, 0, R, R)}{{\\p0}}")
    first_of = {}
    for f in flat:
        first_of.setdefault(f["k"], f["a"])
    for n, f in enumerate(flat):
        a, b, vis, kind = f["a"], f["b"], f["vis"], f["kind"]
        bgc, fg = (light, ink) if f["light"] else (dark, light)
        rnd = random.Random(f"{seed}|{a:.2f}|{' '.join(f['texts'])}")
        w = f["w"]
        texts = [t.upper() for t in f["texts"]] if upper else f["texts"]
        fg0 = w.get("color") or fg
        kw = {}
        if pulse and f["light"]:
            P.bg(a, min(b, a + .16), light)
            P.bg(min(b, a + .16), min(b, a + .25), lmid)
            P.bg(min(b, a + .25), b, ldim)
        elif f["light"]:
            P.bg(a, b, light)
        elif pulse and T.get("breathe"):                  # темний фон теж пригасає після спалаху
            P.bg(min(b, a + .22), b, ddim)
        if pulse and not f["light"] and not w.get("color"):
            kw["dim"] = ldim
        big_one = w.get("big") is True or w.get("accent") or (kind == "big" and w.get("big") is not False and not w.get("back"))
        if big_one and kind not in ("split", "splitR"):
            word = texts[f["i"]]
            word = word.upper() if T.get("big_upper", True) else word
            word = word.strip(".,!?;:…") or word
            dur = f["t1"] - f["t0"]
            if T.get("syll") and len(word) >= 5 and dur > 0.6 and f["first"] and vis - a > 0.3:   # «REA-» → «REALLY»
                m = a + min(dur * 0.42, vis - a - 0.1)
                P.big(a, m, word[:math.ceil(len(word) / 2)] + "-", fg0, rnd, True, bgc, **kw)
                P.big(m, vis, word, fg0, rnd, False, bgc, **kw)
            else:
                P.big(a, vis, word, fg0, rnd, f["first"], bgc, **kw)
        elif kind == "two":                                 # два рядки сходинкою, слова різного розміру
            two(P, f, texts, fg0, a, vis, rnd, n + 1 < len(flat) and flat[n + 1]["k"] != f["k"])
        elif kind == "circle":                              # фраза в колі, що росте з кожним словом
            r0, r1 = [S_ * (0.15 + 0.47 * ((f["i"] + d) / max(1, f["n"])) ** 1.15) for d in (0.0, 1.0)]
            rr = math.hypot(W, H) * 0.2
            r1 = max(r1, P.w_small(" ".join(texts[:f["i"] + 1]), S_ * T.get("small_k", .056) * P.k) / 2 + S_ * 0.05)
            r0 = min(r0, r1 * .92)
            t_ms = int(min(0.55, vis - a) * 1000)
            if not P.bgfix:
                P.ev(2, a, b if n + 1 < len(flat) and flat[n + 1]["k"] == f["k"] else vis,
                     f"{{\\an7\\pos({cx:.0f},{cy:.0f})\\bord0\\shad0\\1c{X.col(fg)}\\fscx{r0 / rr * 100:.1f}\\fscy{r0 / rr * 100:.1f}"
                     f"\\t(0,{t_ms},0.45,\\fscx{r1 / rr * 100:.1f}\\fscy{r1 / rr * 100:.1f})\\p1}}{X.ellipse_path(0, 0, rr, rr)}{{\\p0}}")
                P.small(a, vis, texts[:f["i"] + 1], texts, bgc, None)
            else:
                P.small(a, vis, texts[:f["i"] + 1], texts, fg0, None)
        elif kind == "strip":                               # горизонтальна смуга за рядком
            size = S_ * T.get("small_k", 0.056) * P.k * 1.5
            fm = X.metrics_for(T.get("strip_font", P.fs))
            nl = len(X._wrap_balanced(texts, fm, size, W * .62)) if fm else 1
            hh = size * (0.62 * nl + 0.75)
            if not P.bgfix:
                g = f"\\clip(0,{cy:.0f},{W},{cy:.0f})\\t(0,160,0.5,\\clip(0,{cy - hh:.0f},{W},{cy + hh:.0f}))" if f["i"] == 0 and f["first"] else ""
                P.shape(2, a, b, fg, rect(0, cy - hh, W, cy + hh), tags=g)
            P.small(a, vis, texts[:f["i"] + 1], texts, bgc if not P.bgfix else fg0, rnd, scale=1.5, max_w=W * .62, font=T.get("strip_font", P.fs))
        elif kind == "ghost":                               # дрібне слово поверх величезного блідого
            word = texts[f["i"]].strip(".,!?;:…").upper() or texts[f["i"]]
            size, cap = P.big_size(word)
            c = X.mix(bgc, fg, 0.20)
            if not P.bgfix:
                P.ev(3, a, vis, f"{{\\an5\\pos({cx:.0f},{cy:.0f})\\fn{P.fb}\\fs{size:.0f}\\fscx{P.sx}\\bord0\\shad0\\1c{X.col(c)}\\fad(60,0)}}{E._esc(word, False)}")
            fam = T.get("script")
            P.small(a, vis, [texts[f["i"]]], [texts[f["i"]]], fg0, None, scale=1.9 if fam else 1.0, **({"font": fam} if fam else {}))
        elif kind in ("split", "splitR"):                   # пів кадру — одна фраза, пів — інша
            k0 = f["k"] if kind == "split" else f["k"] - 1
            a0 = first_of[k0]
            nk = k0 + 2
            endb = first_of.get(nk, total + 0.1)
            vert = H > W
            if f["i"] == 0 and f["first"] and kind == "split" and not P.bgfix:
                mid = first_of.get(k0 + 1, endb)
                P.bg(a0, mid, light)
                P.bg(mid, endb, light)
                pr = rect(0, H / 2, W, H) if vert else rect(W / 2, 0, W, H)
                mv = f"\\move(0,{H / 2:.0f},0,0,0,190)" if vert else f"\\move({W / 2:.0f},0,0,0,0,190)"
                P.ev(2, mid, endb, f"{{\\an7{mv}\\bord0\\shad0\\1c{X.col(dark)}\\p1}}{pr}{{\\p0}}")
            stay = endb if f["i"] == f["n"] - 1 else f["t1"]
            stay = min(stay, endb - 0.02) if kind == "splitR" or f["i"] == f["n"] - 1 else stay
            if kind == "split":
                pos = dict(x=W * .5, y=H * .27, an=5, max_w=W * .8) if vert else dict(x=W * .06, y=cy, an=4, max_w=W * .38)
                P.small(a, stay, texts[:f["i"] + 1], texts, dark if not P.bgfix else light, None, scale=1.15, shadow=None if P.bgfix else X.mix(light, "#000000", .55), **pos)
            else:
                pos = dict(x=W * .5, y=H * .74, an=5, max_w=W * .8) if vert else dict(x=W * .94, y=cy - H * .06, an=6, max_w=W * .38)
                fam = T.get("script")
                P.small(a, stay, texts[:f["i"] + 1], texts, light, None, scale=1.7 if fam else 1.2, **({"font": fam} if fam else {}), **pos)
        else:
            P.small(a, vis, texts[:f["i"] + 1], texts, fg0, rnd, **kw)
        icon_tr(P, f, phrases, fg, a, vis)
        if T.get("dots") and vis >= f["end"] - .01 and b - vis > 0.9 and b < total:   # пауза між фразами — «…»
            dots(P, vis + .15, b - .05, fg)
    wins, prev = [], intro
    for f in flat:
        if f["a"] > prev + .01:
            wins.append((prev, f["a"], bool(T.get("start_light")) and switch and prev <= intro))
        wins.append((f["a"], f["b"], f["light"]))
        prev = f["b"]
    if prev < total:
        wins.append((prev, total + .1, False))
    deco(P, wins)
    info["bg_at"] = wins
    info["fx"] = {k: T[k] for k in ("vignette", "spot", "grain", "ramp") if T.get(k)}


def dots(P, a, b, fg):
    R, st3 = P.S * .017, min(.4, (b - a) / 4)
    for j in range(3):
        P.ev(5, a + st3 * j, b, f"{{\\an7\\pos({P.cx + (j - 1) * R * 3.6:.0f},{P.cy:.0f})\\bord0\\shad0\\1c{P.col(fg)}\\fad(120,120)\\p1}}{P.X.ellipse_path(0, 0, R, R)}{{\\p0}}")


def minimal_phrases(L, info, phrases, total, W, H, st, T, dark, light, seed, intro):
    """Одне-два слова по центру; коротке слово чекає на сусіда («THE» → «THE NIGHT»)."""
    P = Pen(L, info, W, H, st, T, dark, light, seed)
    X, S_, seq = P.X, P.S, cuts(phrases)
    chunk = {}
    for k, ph in enumerate(phrases):                          # ділимо фразу на шматки по 1–2 слова
        ws, i, c = [str(w["text"]).strip() for w in ph["words"]], 0, 0
        rnd = random.Random(f"{seed}|{k}|{' '.join(ws)}")
        while i < len(ws):
            n = 2 if i + 1 < len(ws) and len(ws[i]) <= 4 and len(ws[i]) + len(ws[i + 1]) <= 11 and rnd.random() < .75 else 1
            big = rnd.random() < .28
            for j in range(n):
                chunk[(k, i + j)] = (i, n, big)
            i, c = i + n, c + 1
    wins = flips(P, phrases, seq, total, intro, "phrase", pattern=lambda sc: sc["k"] % 3 == 1)
    prev = None
    for sc in seq:
        i0, n, big = chunk[(sc["k"], sc["i"])]
        w = sc["w"]
        big = w.get("big") is True or w.get("accent") or (big and w.get("big") is not False)
        lm = st.get("layout_mode")
        big = True if lm == "big" else False if lm == "small" else big
        ws = sc["texts"][i0:sc["i"] + 1]
        s = " ".join(ws)
        s = s.upper() if big or st.get("uppercase") else s
        size = S_ * T.get("small_k", .07) * P.k * (1.22 if big else 1) * (1.2 if H > W * 1.3 else 1)
        while P.w_small(s, size) > W * .86 and size > 8:
            size *= .93
        fg = w.get("color") or (P.dark if sc["light"] else P.light)
        a, b = sc["t0"], sc["t1"]
        base = f"\\an5\\pos({P.cx:.0f},{P.cy:.0f})\\fn{P.fs}\\fs{size:.0f}\\q2\\bord0\\shad0"
        new = prev != (sc["k"], i0)
        prev = (sc["k"], i0)
        an = st.get("anim", "auto")
        pop = ("" if not new or an == "none" else "\\fad(120,0)" if an == "fade" else "\\blur10\\t(0,160,\\blur0)" if an == "blur"
               else "\\fscx96\\fscy96\\t(0,120,.5,\\fscx100\\fscy100)")
        if not P.bgfix:                                      # сяйво: на білому — біліше, на чорному — чорніше за фон
            hc = "#ffffff" if sc["light"] else "#000000"
            P.ev(3, a, b, f"{{{base}\\1c{X.col(hc)}\\3c{X.col(hc)}\\1a&H30&\\3a&H30&\\bord{S_ * .03:.0f}\\blur{S_ * .06:.0f}}}{E._esc(s, False)}")
        P.ev(5, a, b, f"{{{base}\\1c{X.col(fg)}{pop}}}{E._esc(s, False)}")
        icon_tr(P, sc, phrases, fg, a, b)
    deco(P, wins)


def softlight_phrases(L, info, phrases, total, W, H, st, T, dark, light, seed, intro):
    """Фон плавно світлішає і гасне; слова приходять із горизонтального розмиття, рядки вирівняні по обох краях."""
    P = Pen(L, info, W, H, st, T, dark, light, seed)
    X, S_, seq = P.X, P.S, cuts(phrases)
    sw = st.get("switch_bg", True) and not P.bgfix
    full = rect(0, 0, W, H)
    # чергуються відрізки по 2–3 слова: темно → світло → темно
    segs, cur, lt = [], intro, False
    for n, sc in enumerate(seq):
        if sw and (n % 3 == 2 or (sc["i"] == 0 and n)) and sc["t0"] - cur > .7:
            segs.append((cur, sc["t0"], lt))
            cur, lt = sc["t0"], not lt
    segs.append((cur, total + .1, lt))
    wins = []
    for a, b, l in segs:
        wins.append((a, b, l))
        if l:
            up = int(min(.55, (b - a) * .5) * 1000)
            dn = .35 if b < total else 0
            ms = int((b - a) * 1000)
            P.ev(0, a, b + dn, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{X.col(P.light)}\\1a&HA0&\\t(0,{up},.7,\\1a&H00&)"
                               + (f"\\t({ms},{ms + int(dn * 1000)},\\1a&HFF&)" if dn else "") + f"\\p1}}{full}{{\\p0}}")
    light_at = lambda t: next((l for a, b, l in segs if a <= t < b), False)
    up_, auto = st.get("uppercase"), st.get("anim", "auto") != "none"
    for k, ph in enumerate(phrases):
        ws = [str(w["text"]).strip() for w in ph["words"]]
        ws = [w.upper() for w in ws] if up_ else ws
        size = S_ * T.get("small_k", .08) * P.k * (1.2 if H > W * 1.3 else 1)
        sp = P.w_small(" ", size)
        tgt = max(max(P.w_small(w, size) for w in ws), P.w_small(" ".join(ws), size) / math.ceil(len(ws) / 3) * (1.1 if len(ws) > 3 else 1))
        while tgt > W * .84:
            size, tgt, sp = size * .93, tgt * .93, sp * .93
        lines = X._wrap_balanced(ws, P.ms, size, tgt * 1.02) if P.ms else [ws]
        bw = max(P.w_small(" ".join(l), size) for l in lines)
        lh, idx, pos = size * 1.04, 0, []
        for li, ln in enumerate(lines):
            y = P.cy + (li - (len(lines) - 1) / 2) * lh
            wid = [P.w_small(w, size) for w in ln]
            gap = min(sp * 6, (bw - sum(wid)) / (len(ln) - 1)) if len(ln) > 1 and li < len(lines) - 1 else sp   # рівно по обох краях
            x = P.cx - bw / 2
            for w, wv in zip(ln, wid):
                pos.append((x, y))
                x += wv + gap
        for i, w in enumerate(ph["words"]):
            a, b = w["_t"], ph["_end"]
            if b - a < .03:
                continue
            x, y = pos[i]
            # слово живе до кінця фрази, але колір міняється разом із фоном
            cut = sorted({a, b} | {s0 for s0, _, _ in segs if a < s0 < b})
            for n, (u, v) in enumerate(zip(cut, cut[1:])):
                l = light_at(u + .001)
                fg = w.get("color") or (P.dark if l else P.light)
                base = f"\\fn{P.fs}\\fs{size:.0f}\\bord0\\shad0\\1c{X.col(fg)}"
                sharp = u
                if auto and v - u > .12:                     # розмиття вбік: кілька блідих копій сходяться в одну
                    ln_ = min(.24, (v - u) * .6)
                    sharp = u + ln_ * .55
                    for q in range(-3, 4):
                        dx = q * size * .13
                        P.ev(4, u, u + ln_, f"{{\\an4\\move({x + dx:.0f},{y:.0f},{x:.0f},{y:.0f}){base}\\1a&HB4&\\blur{S_ * .003:.1f}\\t(\\blur0)}}{E._esc(ws[i], False)}")
                P.ev(5, sharp, v, f"{{\\an4\\pos({x:.0f},{y:.0f}){base}{chr(92) + 'fad(90,0)' if sharp > u else ''}}}{E._esc(ws[i], False)}")
            icon_tr(P, {"w": w, "k": k, "i": i}, phrases, P.dark if light_at(a) else P.light, a, b if i == len(ws) - 1 else ph["words"][i + 1]["_t"])
    info["bg_at"] = wins
    info["fx"] = {k: T[k] for k in ("vignette", "spot", "grain", "ramp") if T.get(k)}
    deco(P, wins)


def notes_phrases(L, info, phrases, total, W, H, st, T, dark, light, seed, intro):
    """Ряд нот: по одній на слово (не більше шести). Нота, на якій зараз слово, заповнюється; фон дихає в такт словам."""
    P = Pen(L, info, W, H, st, T, dark, light, seed)
    X, S_, seq = P.X, P.S, cuts(phrases)
    small_v = 1.25 if H > W * 1.3 else 1
    first = seq[0]["t0"] if seq else total
    op = first - intro > .8
    wins = [(intro, first, op and not P.bgfix), (first, total + .1, False)] if first > intro + .01 else [(intro, total + .1, False)]
    if op:                                                   # світла заставка з маленькою зіркою
        P.bg(intro, first, P.light)
        R, c = S_ * .03 * small_v, (P.light if P.bgfix else "#140000")
        ms = int((first - intro) * 1000)
        P.ev(5, intro, first, f"{{\\an7\\pos({P.cx - R:.0f},{P.cy - R:.0f})\\org({P.cx:.0f},{P.cy:.0f})\\bord0\\shad0\\1c{X.col(c)}\\fscx20\\fscy20\\frz-40"
                              f"\\t(0,350,.5,\\fscx100\\fscy100\\frz0)\\t({max(350, ms - 260)},{ms},2,\\fscx0\\fscy0\\frz60)\\p1}}{X._star5_path(R)}{{\\p0}}")
    # фон: на кожному слові спалахує й плавно темнішає — вісьмома сходинками, які на око зливаються
    if not P.bgfix:
        shades = [X.mix(P.dark, "#000000", .08 + .80 * q / 7) for q in range(8)]
        for n, sc in enumerate(seq):
            a, end = sc["t0"], seq[n + 1]["t0"] if n + 1 < len(seq) else total + .1
            for q, c in enumerate(shades):
                b = min(end, a + .085 * (1 + q * .22)) if q < 7 else end
                if b > a:
                    P.bg(a, b, c)
                a = b
                if a >= end - .001:
                    break
    ns = S_ * .105 * P.k * small_v
    off = X.mix(P.light, "#5a0000", .35) if not P.bgfix else P.light
    for k, ph in enumerate(phrases):
        ws, t1 = ph["words"], ph["_end"]
        n = max(1, min(6, len(ws)))
        step, y = ns * 1.02, P.cy - ns * .62
        while step * n > W * .86:
            ns, step = ns * .93, step * .93
        x0 = P.cx - step * (n - 1) / 2 - ns * .55
        a0 = ph["start"]
        for i in range(n):
            j = i if len(ws) <= 6 else round(i * (len(ws) - 1) / 5)
            t = ws[j]["_t"]
            nx = ws[min(len(ws) - 1, j + 1)]["_t"] if j + 1 < len(ws) else t1
            path, x = X._note_path(ns), x0 + i * step
            hop = -ns * (.06 if i % 2 else -.02)
            P.ev(5, a0, t1, f"{{\\an7\\pos({x:.0f},{y + hop:.0f})\\1a&HFF&\\bord{max(1.2, S_ * .0024):.1f}\\shad0\\3c{X.col(off)}\\fad(60,0)\\p1}}{path}{{\\p0}}")
            dur = max(120, int(min(.7, (nx - t) * .85) * 1000))
            # заповнення знизу вгору
            P.ev(6, t, t1, f"{{\\an7\\pos({x:.0f},{y + hop:.0f})\\bord0\\shad0\\1c{X.col(ws[j].get('color') or P.light)}"
                           f"\\clip(0,{y + hop + ns:.0f},{W},{H})\\t(0,{dur},.7,\\clip(0,{y + hop - ns * .1:.0f},{W},{H}))\\p1}}{path}{{\\p0}}")
        for sc in [c for c in seq if c["k"] == k]:
            tx = [t.upper() for t in sc["texts"]] if st.get("uppercase") else sc["texts"]
            P.small(sc["t0"], sc["t1"], tx[:sc["i"] + 1], tx, sc["w"].get("color") or P.light, None, y=P.cy + ns * .85)
            icon_tr(P, {**sc, "first": True}, phrases, P.light, sc["t0"], sc["t1"])
        nx = phrases[k + 1]["start"] if k + 1 < len(phrases) else total
        if nx - t1 > .9 and k + 1 < len(phrases):
            dots(P, t1 + .12, nx - .05, P.light)
    # ескізне колечко внизу, що повільно крутиться
    y, R = H * (.92 if H <= W else .9), S_ * .026
    rnd, pts = random.Random(seed), []
    for turn in range(3):
        rx, ry, ph0 = R * rnd.uniform(.86, 1.05), R * rnd.uniform(.55, .72), rnd.uniform(-.3, .3)
        pts.append("m " + " l ".join(f"{R * 1.2 + rx * math.cos(u * math.pi / 14) * math.cos(ph0) - ry * math.sin(u * math.pi / 14) * math.sin(ph0):.1f} "
                                     f"{R * 1.2 + rx * math.cos(u * math.pi / 14) * math.sin(ph0) + ry * math.sin(u * math.pi / 14) * math.cos(ph0):.1f}" for u in range(29)))
    a = first if op else intro
    if total - a > .1:
        P.ev(4, a, total, f"{{\\an7\\pos({P.cx - R * 1.2:.0f},{y - R * 1.2:.0f})\\org({P.cx:.0f},{y:.0f})\\1a&HFF&\\bord{max(1, S_ * .0013):.1f}\\shad0\\3c{X.col(P.light)}\\3a&H50&"
                          f"\\t(0,{int((total - a) * 1000)},\\frz{-(total - a) * 34:.0f})\\p1}}{' '.join(pts)}{{\\p0}}")
    cap = str(st.get("logo_text") or "").strip()
    if cap:
        for a, b, l in wins:
            P.ev(8, a, b, f"{{\\an8\\pos({P.cx:.0f},{y + R * 1.6:.0f})\\fn{P.fs}\\fs{max(10, round(S_ * .021))}\\bord0\\shad0\\1c{X.col('#140000' if l else P.light)}\\1a&H50&}}{E._esc(cap, False)}")
    info["bg_at"] = wins
    info["fx"] = {q: T[q] for q in ("vignette", "spot", "grain", "ramp") if T.get(q)}


def _rr(x0, y0, x1, y1, r):
    k = r * .45
    return (f"m {x0 + r:.0f} {y0:.0f} l {x1 - r:.0f} {y0:.0f} b {x1 - k:.0f} {y0:.0f} {x1:.0f} {y0 + k:.0f} {x1:.0f} {y0 + r:.0f} "
            f"l {x1:.0f} {y1 - r:.0f} b {x1:.0f} {y1 - k:.0f} {x1 - k:.0f} {y1:.0f} {x1 - r:.0f} {y1:.0f} "
            f"l {x0 + r:.0f} {y1:.0f} b {x0 + k:.0f} {y1:.0f} {x0:.0f} {y1 - k:.0f} {x0:.0f} {y1 - r:.0f} "
            f"l {x0:.0f} {y0 + r:.0f} b {x0:.0f} {y0 + k:.0f} {x0 + k:.0f} {y0:.0f} {x0 + r:.0f} {y0:.0f}")


def laptop_phrases(L, info, phrases, total, W, H, st, T, dark, light, seed, intro):
    """Рядки пісні на екрані ноутбука: гортаються вгору пружно, зі шлейфом у русі; той, що звучить, світиться,
    наступні сірі, попередній тане. Сам ноутбук — картинка (laptop.py), рядки лежать точно в площині його екрана."""
    import laptop as LT
    P = Pen(L, info, W, H, st, T, dark, light, seed)
    X, white = P.X, P.light
    V = LT.View(W, H)
    S = LT.Plane(V)
    ua, ub = LT.COL
    size = 0.080 * P.k * (0.92 if W > H else 1.0)
    fam, lh = P.fs, 1.10
    wid = lambda s: P.w_small(s, 1000) / 1000
    tx = [[(str(w["text"]).strip().upper() if st.get("uppercase") else str(w["text"]).strip()) for w in ph["words"]] for ph in phrases]
    for l in tx:                                            # найдовше слово має вміститись у колонку
        for w in l:
            size = min(size, (ub - ua) / max(.01, wid(w)))
    px = max(12, size * 0.72 * 1000 * V.k)                  # кегль, у якому малює libass (далі — масштаб площини)
    face = "#2b2927"
    T1 = total + .1

    # смужка програвання під обкладинкою
    bx, by = S.at(-0.02, .8655)
    q = 1000 * V.k * .6
    P.ev(3, 0, T1, f"{{\\an7\\pos({bx:.1f},{by - S.sy * .0035:.1f})\\bord0\\shad0\\1c{X.col('#e6e4e1')}\\fscx0.1\\fscy{100 * S.sy * .007 / 10:.2f}"
                   f"\\t(0,{int(total * 1000)},\\fscx{100 * S.sx * .64 / q:.2f}){S.rot}\\p1}}{rect(0, 0, q, 10)}{{\\p0}}")

    # рядки: де стоїть кожен на довгій стрічці тексту
    rows, y = [], 0.0
    for l in tx:
        ln = X._wrap_balanced(l, P.ms, 1000, (ub - ua) / size * 1000) if P.ms else [l]
        rows.append((y, ln))
        y += len(ln) * size * lh + size * .80
    top, fade0, fade1 = 0.235, 0.115, 0.93                 # поточний рядок стоїть тут; вище й нижче текст тане

    def look(v, d, n):
        """Прозорість і розмиття рядка: v — де він на екрані, d — на скільки рядків нижче поточного."""
        a = 1.0 if d == 0 else .34 if d < 0 else max(.30, .60 - .07 * d)
        a *= max(0.0, min(1.0, (v - fade0) / .07)) * max(0.0, min(1.0, (fade1 - v) / .16))
        bl = 0 if d == 0 else 1.0 if d < 0 else min(1.6, .30 * d)
        return a, bl * V.k * 1.15

    ease = lambda x: 1 - (1 - x) ** 3 * math.cos(x * 2.2)   # пружно: швидко рушає й м'яко стає
    has_motion = any(E.phrase_motion(ph) for ph in phrases)
    marks = [intro] + [ph["start"] for ph in phrases] + [T1]
    for m in range(len(marks) - 1):                         # відрізок m: поточний рядок m−1 (0 — ще до пісні)
        a, b, cur = marks[m], marks[m + 1], m - 1
        if b - a < .02 or not rows:
            continue
        off1 = rows[max(0, cur)][0] - (.10 if cur < 0 else 0)
        off0 = rows[cur - 1][0] if cur > 0 else rows[0][0] - .10
        go = min(.52, (b - a) * .9) if abs(off1 - off0) > 1e-4 else 0
        for j in range(max(0, cur - 3), min(len(rows), cur + 7)):
            motion = E.phrase_motion(phrases[j])
            if (j < cur and "exit" in motion) or (j > cur and "enter" in motion):
                continue
            y0, ln = rows[j]
            late = min(.16, max(0, j - cur) * .035) if go > .4 else 0      # нижні рядки рушають трохи пізніше
            n, on = 0, j == cur
            for i, part in enumerate(ln):
                v = lambda off: top + y0 + (i + .5) * size * lh - off
                (a0, l0), (a1, l1) = look(v(off0), j - cur + 1, i), look(v(off1), j - cur, i)
                words = part
                if a0 < .02 and a1 < .02:
                    n += len(words)
                    continue
                plain = E._esc(" ".join(words), False)
                if on:                                      # рядок світліє одразу, слова спалахують, коли їх співають
                    seg = []
                    for wd in words:
                        w = phrases[j]["words"][n] if n < len(phrases[j]["words"]) else {}
                        seg.append((E._esc(wd, False), max(0, int((float(w.get("_t", a)) - a) * 1000)), w.get("color") or white))
                        n += 1
                else:
                    n += len(words)

                def put(t0, t1, va, vb, aa, ab, ba, bb, ghost=1.0, layer=5):
                    """Один відрізок руху: рядок їде від va до vb, прозорість aa→ab."""
                    if "exit" in motion:
                        t1 = min(t1, phrases[j]["_end"])
                    if "enter" in motion and t0 < phrases[j]["start"] - .005:
                        return
                    if t1 - t0 < .008 or max(aa, ab) < .02:
                        return
                    (xa, ya), (xb, yb) = S.at(ua, va), S.at(ua, vb)
                    ms = int(round((t1 - t0) * 1000))
                    al = lambda q: f"\\1a&H{int(255 * (1 - max(0.0, min(1.0, q * ghost)))):02X}&"
                    pos = f"\\move({xa:.1f},{ya:.1f},{xb:.1f},{yb:.1f})" if abs(va - vb) > 1e-5 else f"\\pos({xb:.1f},{yb:.1f})"
                    chg = (al(ab) if al(ab) != al(aa) else "") + (f"\\blur{bb:.1f}" if abs(ba - bb) > .05 else "")
                    if on:
                        body = ""
                        for q_, (tw, at, c) in enumerate(seg):
                            dt = at - int((t0 - a) * 1000)
                            lo = X.mix(face, c, .66)
                            body += (" " if q_ else "") + (f"{{\\1c{X.col(c)}}}" if dt <= 0 else f"{{\\1c{X.col(lo)}" + (f"\\t({dt},{dt + 110},\\1c{X.col(c)})" if dt < ms else "") + "}") + tw
                    else:
                        body = plain
                    P.ev(layer, t0, t1, f"{{\\an4{pos}{S.rot}\\fn{fam}{S.font(size, px)}\\q2\\bord0\\shad0\\1c{X.col(white)}{al(aa)}\\blur{ba:.1f}"
                                        + (f"\\t({chg})" if chg else "") + f"}}{body}", owner=j if has_motion else None)
                if not go:
                    put(a, b, v(off1), v(off1), a1, a1, l1, l1)
                    continue
                t_go, dur = a + late, go - late
                steps = 6
                if late:
                    put(a, t_go, v(off0), v(off0), a0, a0, l0, l0)
                at = lambda x: off0 + (off1 - off0) * ease(x)
                mixv = lambda p_, q_, x: p_ + (q_ - p_) * min(1.0, x * 1.4)
                for k in range(steps):
                    x0, x1 = k / steps, (k + 1) / steps
                    o0, o1 = at(x0), at(x1)
                    put(t_go + dur * x0, t_go + dur * x1, v(o0), v(o1), mixv(a0, a1, x0), mixv(a0, a1, x1), mixv(l0, l1, x0), mixv(l0, l1, x1))
                    sp = abs(o1 - o0)
                    if sp > size * .10:                     # швидко їде — за літерами тягнеться слід, як на відео з рук
                        for g in (1, 2, 3):
                            sh = (o1 - o0) * .20 * g
                            put(t_go + dur * x0, t_go + dur * x1, v(o0 - sh), v(o1 - sh), mixv(a0, a1, x0), mixv(a0, a1, x1),
                                l0 + V.k * .6, l1 + V.k * .6, ghost=.40 - .10 * g, layer=4)
                put(a + go, b, v(off1), v(off1), a1, a1, l1, l1)
        if cur >= 0:
            icon_tr(P, {"w": {}, "k": cur, "i": 0}, phrases, white, a, min(b, phrases[cur]["_end"]))
    # світлова пляма повільно блукає екраном
    gx, gy = S.at(1.02, .93)
    for q in range(int(total // 9) + 1):
        t0, t1 = q * 9, min(T1, (q + 1) * 9)
        dx = 46 * V.k * (1 if q % 2 else -1)
        e0, e1 = (gx - dx / 2, gx + dx / 2)
        P.ev(2, t0, t1, f"{{\\an5\\move({e0:.0f},{gy:.0f},{e1:.0f},{gy - 16 * V.k:.0f},0,9000)\\clip({LT_clip(V)})\\bord0\\shad0\\1c{X.col('#d8c6b4')}\\1a&HE2&\\blur{38 * V.k:.0f}\\p1}}{X.ellipse_path(0, 0, 120 * V.k, 60 * V.k)}{{\\p0}}")
    cap = str(st.get("logo_text") or "").strip()
    if cap:
        x, y = S.at(1.22, .957)
        P.ev(4, 0, T1, f"{{\\an5\\pos({x:.1f},{y:.1f}){S.rot}\\fnAvt Swiss{S.font(.024, max(10, 17 * V.k))}\\bord0\\shad0\\1c&HFFFFFF&\\1a&H78&}}{E._esc(cap, False)}")
    info["bg_at"] = [(intro, total + .1, False)]
    info["fx"] = {q: T[q] for q in ("vignette", "spot", "grain", "ramp") if T.get(q)}


def LT_clip(V):
    """Екран ноутбука як область обрізання: світло не вилазить на клавіатуру."""
    import laptop as LT
    pts = [V.screen(u, v) for u, v in ((LT.U0, 0), (LT.U1, 0), (LT.U1, 1), (LT.U0, 1))]
    return f"m {pts[0][0]:.0f} {pts[0][1]:.0f} l " + " ".join(f"{x:.0f} {y:.0f}" for x, y in pts[1:])


def flips(P, phrases, seq, total, intro, by="word", start=False, pattern=None):
    """Проміжки «темний / світлий»: на кожному слові, фразі або за власним правилом."""
    st, wins = P.st, []
    sw, lt = st.get("switch_bg", True) and not P.bgfix, start
    if seq and seq[0]["t0"] > intro + 0.01:
        wins.append((intro, seq[0]["t0"], lt and sw))
    for n, sc in enumerate(seq):
        if by == "word" or sc["i"] == 0:
            lt = (not lt) if pattern is None else pattern(sc)
        sc["light"] = lt and sw
        sc["b"] = seq[n + 1]["t0"] if n + 1 < len(seq) else total + 0.1
        wins.append((sc["t0"], sc["b"], sc["light"]))
    if not seq:
        wins.append((intro, total + .1, False))
    for a, b, l in wins:
        if l:
            P.bg(a, b, P.light)
    P.info["bg_at"] = wins
    P.info["fx"] = {k: P.T[k] for k in ("vignette", "spot", "grain", "ramp") if P.T.get(k)}
    return wins


def letters_phrases(L, info, phrases, total, W, H, st, T, dark, light, seed, intro):
    """Рядок друкується літера за літерою: швидкість кожного слова — така, як його співають."""
    P = Pen(L, info, W, H, st, T, dark, light, seed)
    X, S_, seq = P.X, P.S, cuts(phrases)
    wins = flips(P, phrases, seq, total, intro, "word")
    size = S_ * T.get("small_k", .08) * P.k * (1.15 if H > W * 1.3 else 1)
    up = st.get("uppercase")
    lh = size * 1.12
    if seq and seq[0]["t0"] - intro > 1.0:                    # до першого слова — нотки «друкуються»
        a, b = intro + .2, seq[0]["t0"] - .05
        st3 = min(.5, (b - a) / 4)
        for j in range(3):
            R = size * .42
            fg = P.dark if wins[0][2] else P.light
            P.ev(5, a + st3 * j, b, f"{{\\an7\\pos({P.cx + (j - 1) * size * .8 - R * .5:.0f},{P.cy - R:.0f})\\bord0\\shad0\\1c{X.col(fg)}\\p1}}{X._note_path(R * 2)}{{\\p0}}")
    for sc in seq:
        ws = [t.upper() for t in sc["texts"]] if up else sc["texts"]
        fg = sc["w"].get("color") or (P.dark if sc["light"] else P.light)
        lines = X._wrap_balanced(ws, P.ms, size, W * .8) if P.ms else [ws]
        a, b, i = sc["t0"], sc["t1"], sc["i"]
        word = ws[i]
        sung = min(b - a - .04, max(.12, float(sc["w"].get("e") or b) - float(sc["w"].get("s") or a)))
        step = max(.02, min(.13, sung * .8 / max(1, len(word))))
        rnd = random.Random(f"{seed}|{sc['k']}")
        r0 = rnd.uniform(-2.2, 2.2)
        ph0, ph1 = phrases[sc["k"]]["start"], phrases[sc["k"]]["_end"]
        # один повільний нахил на всю фразу — однаковий для всіх кроків друку, тому без стрибків
        sway = f"\\frz{r0:.2f}\\t({int((ph0 - a) * 1000)},{int((ph1 - a) * 1000)},\\frz{-r0:.2f})"
        n = len(word) if st.get("anim", "auto") != "none" else 1
        for j in range(n):
            t0 = a + step * j
            t1 = a + step * (j + 1) if j + 1 < n else b
            if t0 >= b - .015:
                break
            t1 = min(t1, b)
            sw = sway if t0 == a else (f"\\frz{r0:.2f}\\t({int((ph0 - t0) * 1000)},{int((ph1 - t0) * 1000)},\\frz{-r0:.2f})")
            shown, cnt = [], 0
            for ln in lines:
                part = []
                for w_ in ln:
                    if cnt < i:
                        part.append(w_)
                    elif cnt == i:
                        part.append(w_[:j + 1] if n > 1 else w_)
                    cnt += 1
                if part:
                    shown.append(" ".join(part))
            for li, s in enumerate(shown):                    # рядок росте вправо від свого місця, нічого не стрибає
                full = " ".join(lines[li])
                x = P.cx - P.w_small(full, size) / 2
                y = P.cy + (li - (len(lines) - 1) / 2) * lh
                P.ev(5, t0, t1, f"{{\\an4\\pos({x:.0f},{y:.0f})\\org({P.cx:.0f},{P.cy:.0f}){sw}\\fn{P.fs}\\fs{size:.0f}\\bord0\\shad0\\1c{X.col(fg)}}}{E._esc(s, False)}")
        icon_tr(P, sc, phrases, fg, a, b)
    deco(P, wins)


def trail_phrases(L, info, phrases, total, W, H, st, T, dark, light, seed, intro):
    """Рядки драбинкою: нове слово в'їжджає, за ним тягнеться блідий слід; усе повільно хилиться."""
    P = Pen(L, info, W, H, st, T, dark, light, seed)
    X, S_, seq = P.X, P.S, cuts(phrases)
    wins = flips(P, phrases, seq, total, intro, "word", pattern=lambda sc: (sc["k"] * 7 + sc["i"] * 3) % 5 in (1, 4))
    up, auto = st.get("uppercase"), st.get("anim", "auto") != "none"
    for sc in seq:
        ws = [t.upper() for t in sc["texts"]] if up else sc["texts"]
        fg = sc["w"].get("color") or (P.dark if sc["light"] else P.light)
        bgc = P.light if sc["light"] else P.dark
        a, b, i, n = sc["t0"], sc["t1"], sc["i"], sc["n"]
        size = S_ * T.get("small_k", .12) * P.k * (.5 if i == 0 and n > 2 else .78 if i < n - 1 else 1.0) * (1.18 if H > W * 1.3 else 1)
        show = ws[:i + 1]
        lines = X._wrap_balanced(show, P.ms, size, W * (.72 if H > W else .52)) if P.ms else [show]
        rnd = random.Random(f"{seed}|{sc['k']}|{i}")
        wmax = max(P.w_small(" ".join(l), size) for l in lines)
        lh = size * 1.06
        x, y0 = P.cx - wmax / 2 + size * .1, P.cy - lh * (len(lines) - 1) / 2
        r0, ms = rnd.uniform(-2.5, 1.0), int((b - a) * 1000)
        r1, fr = r0 + rnd.choice((-1, 1)) * min(5, 2 + (b - a) * 2), rnd.uniform(8, 20)
        for li, ln in enumerate(lines):
            s, y = " ".join(ln), y0 + li * lh
            f = f"\\fn{P.fs}\\fs{size:.0f}\\bord0\\shad0"
            tilt = f"\\org({P.cx:.0f},{P.cy:.0f})\\frz{r0:.1f}\\fry{fr * .3:.0f}\\t(0,{ms},\\frz{r1:.1f}\\fry{fr:.0f})"
            for g, (dx, al) in enumerate(((.62, 0x90), (.40, 0x6A), (.20, 0x40))):   # слід: що ближче, то помітніше
                if not auto and g != 2:
                    continue
                m = .34 if g == 2 else .2 if g == 1 else .11
                c = f"{X.col(fg)}\\1a&H{int(255 * (1 - m)):02X}&" if P.bgfix else X.col(X.mix(bgc, fg, m))   # на фото — справді прозорий
                P.ev(4, a, b, f"{{\\an4\\move({x - size * dx * 2.6:.0f},{y:.0f},{x - size * dx:.0f},{y + size * .04 * (3 - g):.0f},0,{min(ms, 260)}){f}\\1c{c}"
                              f"\\blur{S_ * .0014 * (3 - g):.1f}\\clip(0,0,{x + size * .12:.0f},{H}){tilt}}}{E._esc(s, False)}")
            mv = f"\\move({x - S_ * .10:.0f},{y:.0f},{x:.0f},{y:.0f},0,{min(ms, 170)})" if auto else f"\\pos({x:.0f},{y:.0f})"
            P.ev(5, a, b, f"{{\\an4{mv}{f}\\1c{X.col(fg)}{tilt}}}{E._esc(s, False)}")
        icon_tr(P, sc, phrases, fg, a, b)
    deco(P, wins)


def icon_tr(P, f, phrases, fg, a, b):
    """Значок біля слова й переклад фрази — як у решті шаблонів."""
    st, X, S_ = P.st, P.X, P.S
    if f["w"].get("icon") and st.get("icons", True) and f.get("first", True):
        e = X.icon_event(f["w"]["icon"], P.cx, P.cy + S_ * 0.14, S_ * 0.045, a, b, fg, layer=8)
        if e:
            P.L.append(e)
    trt = X._tr_text(phrases[f["k"]], st)
    if trt:
        P.ev(8, a, b, f"{{\\an2\\pos({P.cx:.0f},{P.H * .82:.0f})\\fn{P.fs}\\fs{round(S_ * .034 * P.k)}\\i1\\q2\\bord0\\shad0\\1c{P.col(fg)}\\1a&H50&}}{E._esc(trt, False)}")


def two(P, f, texts, fg, a, b, rnd, leaving):
    """«baby, the / trust»: перше слово більше, друге дрібніше, далі новий рядок зі зсувом; наприкінці кадр «пролітає» крізь текст."""
    S_, size = P.S, P.S * 0.115 * P.k
    if P.H > P.W:
        size *= 0.95
    rows, row = [], []
    for i, t in enumerate(texts):
        row.append((i, t, 1.0 if len(row) % 2 == 0 else 0.62))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    wid = lambda r: sum(P.w_small(t, size * k) for _, t, k in r) + P.w_small(" ", size) * (len(r) - 1) * .8
    while max(wid(r) for r in rows) > P.W * 0.8:
        size *= 0.92
    lh = size * 0.98
    y0 = P.cy - lh * (len(rows) - 1) / 2
    left = P.cx - max(wid(r) for r in rows) * 0.62
    zoom = ""
    if leaving and f["i"] == f["n"] - 1 and b - a > 0.42 and P.st.get("anim", "auto") == "auto":
        ms = int((b - a) * 1000)
        zoom = f"\\t({ms - 260},{ms},2.6,\\fscx560\\fscy560)"
    for ri, r in enumerate(rows):
        x = left + (size * 0.62 if ri % 2 else 0) + rnd.random() * 0
        for i, t, k in r:
            wv = P.w_small(t, size * k)
            if i <= f["i"]:
                yb = y0 + ri * lh + size * 0.36
                base = f"\\fn{P.fs}\\fs{size * k:.0f}\\bord0\\shad0\\1c{P.col(fg)}"
                org = f"\\org({P.cx:.0f},{P.cy:.0f})"
                aa = a
                if P.T.get("tear") and i == f["i"] and f["first"] and rnd.random() < 0.6 and b - a > .25:
                    aa = P.tear(a, b, t, x, yb, size * k, 1, base, rnd, an=1, top=yb - size * k * 1.0, bot=yb + size * k * .1)
                if zoom:                                    # масштаб від центру кадру: кожне слово ще й роз'їжджається
                    ms = int((b - aa) * 1000)
                    X_, Y_ = P.cx + (x - P.cx) * 5.6, P.cy + (yb - P.cy) * 5.6
                    m = b - .26
                    P.ev(5, aa, m, f"{{\\an1\\pos({x:.0f},{yb:.0f}){base}}}{E._esc(t, False)}")
                    for q in range(8):                      # рух із прискоренням — короткими відрізками
                        u0, u1 = (q / 8) ** 2.4, ((q + 1) / 8) ** 2.4
                        p = lambda u: (x + (X_ - x) * u, yb + (Y_ - yb) * u, 100 + 460 * u)
                        (xa, ya, sa), (xb, yb2, sb) = p(u0), p(u1)
                        P.ev(5, m + .26 * q / 8, m + .26 * (q + 1) / 8, f"{{\\an1\\move({xa:.0f},{ya:.0f},{xb:.0f},{yb2:.0f}){base}\\fscx{sa:.0f}\\fscy{sa:.0f}\\t(\\fscx{sb:.0f}\\fscy{sb:.0f})}}{E._esc(t, False)}")
                else:
                    P.ev(5, aa, b, f"{{\\an1\\pos({x:.0f},{yb:.0f}){base}}}{E._esc(t, False)}")
            x += wv + P.w_small(" ", size) * .8


def deco(P, wins):
    """Маленька прикраса внизу й підпис каналу."""
    T, st, S_, X = P.T, P.st, P.S, P.X
    kind = T.get("deco")
    y = P.H * (0.93 if P.H <= P.W else 0.9)
    cap = str(st.get("logo_text") or "").strip() if T.get("caption", "deco") != "none" else ""
    R = S_ * {"star": 0.018, "flower": 0.026, "dot": 0.008}.get(kind, 0.018)
    for a, b, lt in wins:
        fg = P.dark if lt else P.light
        if kind == "star":                                  # на світлому — контур, на темному — суцільна
            tags = f"\\1a&HFF&\\bord{max(1.2, S_ * .0022):.1f}\\3c{X.col(fg)}" if lt else ""
            P.ev(8, a, b, f"{{\\an7\\pos({P.cx - R:.0f},{y - R:.0f})\\bord0\\shad0\\1c{X.col(fg)}{tags}\\p1}}{X._star5_path(R)}{{\\p0}}")
        elif kind == "flower":
            z, ms = (a * 40) % 360, int((b - a) * 1000)
            P.ev(8, a, b, f"{{\\an7\\pos({P.cx - R:.0f},{y - R:.0f})\\org({P.cx:.0f},{y:.0f})\\shad0\\1c{X.col(X.mix(fg, P.light if lt else P.dark, .35))}"
                          f"\\bord{max(1, S_ * .0018):.1f}\\3c{X.col(fg)}\\frz{-z:.1f}\\t(0,{ms},\\frz{-(z + ms * .04):.1f})\\p1}}{flower(R)}{{\\p0}}")
        elif kind == "dot":
            P.ev(8, a, b, f"{{\\an7\\pos({P.cx:.0f},{y:.0f})\\bord0\\shad0\\1c{X.col(fg)}\\p1}}{X.ellipse_path(0, 0, R, R)}{{\\p0}}")
        if cap:
            P.ev(8, a, b, f"{{\\an8\\pos({P.cx:.0f},{(y + R * 1.7) if kind else (P.H * .92):.0f})\\fn{P.fs}\\fs{max(10, round(S_ * .021))}\\bord0\\shad0"
                          f"\\1c{X.col(fg)}\\1a&H50&}}{E._esc(cap, False)}")
