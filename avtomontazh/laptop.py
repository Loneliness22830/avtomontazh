# -*- coding: utf-8 -*-
"""Автомонтаж — сцена «Екран ноутбука»: ноутбук у темній кімнаті, знятий з рук упритул, частина його за кадром.

Це справжня 3D-сцена: камера, площина екрана, площина клавіатури під кутом і клавіші, що мають висоту.
Нерухоме (кімната, корпус, клавіші, плеєр з обкладинкою) малюється один раз картинкою і стає фоном ролика.
Рядки пісні малює libass у тій самій площині: tags() підбирає його нахили так, щоб перспектива збіглася з картинкою."""
import hashlib
import math
import os
from pathlib import Path

MODULE_VERSION = "121"

# камера: повороти, зсув, фокус (у пікселях кадру 720×1280 із центром посередині)
ROT, POS, FOC = (-0.1184, -0.538, -0.1413), (0.2001, -0.2254, 2.1019), 1331.9
MID = (1.2, 0.5)                                       # точка екрана, від якої рахуються POS
LID = math.radians(126.4)                              # кут між екраном і клавіатурою
U0, U1 = -0.30, 1.62                                   # екран: ліворуч-праворуч (висота — 1)
KU, KX, KY, KS = 0.1187, -0.1326, 0.2156, 0.0978       # крок клавіш і їхній початок
KH = 0.016                                             # висота клавіші
COL = (0.90, 1.52)                                     # колонка з текстом на екрані
SCENE_VER = "2"
OVER = 1.12                                            # стільки ж запасу бере lyric._prepare_bg


def _rot():
    x, y, z = ROT
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    return ((cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
            (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
            (-sy, cy * sx, cy * cx))


_R = _rot()


class View:
    """Куди в кадрі WxH потрапляє точка сцени."""

    def __init__(self, W, H, over=1.0):               # over — картинка з запасом по краях: фон ролика завжди береться з її середини
        self.W, self.H = int(W * over), int(H * over)
        r = W / H
        if r < 0.7:                                    # 9:16
            self.k, self.cx, self.cy = max(W / 720, H / 1280), 360, 640
        elif r < 0.9:                                  # 4:5
            self.k, self.cx, self.cy = W / 720, 360, 610
        elif r < 1.15:                                 # квадрат
            self.k, self.cx, self.cy = W / 760, 350, 560
        else:                                          # 4:3, 16:9
            self.k, self.cx, self.cy = H / 820, 330 if r < 1.5 else 300, 600

    def cam(self, X, Y, Z):
        q = [_R[i][0] * X + _R[i][1] * Y + _R[i][2] * Z + POS[i] for i in range(3)]
        z = max(q[2], 0.05)
        return (self.W / 2 + self.k * (FOC * q[0] / z + 360 - self.cx), self.H / 2 + self.k * (FOC * q[1] / z + 640 - self.cy))

    def screen(self, u, v):
        return self.cam(u - MID[0], v - MID[1], 0.0)

    def deck(self, u, s, h=0.0):
        dy, dz = -math.cos(LID), -math.sin(LID)        # уздовж корпусу до глядача; висота — перпендикуляр угору
        return self.cam(u - MID[0], 1.0 - MID[1] + s * dy + h * dz, s * dz - h * dy)

    def homography(self, u, v):
        """Екран → кадр як матриця 3×3 відносно точки (u, v)."""
        a, b = self.W / 2 + self.k * (360 - self.cx), self.H / 2 + self.k * (640 - self.cy)
        f = self.k * FOC
        c1, c2 = [_R[i][0] for i in range(3)], [_R[i][1] for i in range(3)]
        t = [_R[i][0] * (u - MID[0]) + _R[i][1] * (v - MID[1]) + POS[i] for i in range(3)]
        rows = lambda c: (f * c[0] + a * c[2], f * c[1] + b * c[2], c[2])
        m = [rows(c1), rows(c2), rows(t)]
        w = m[2][2]
        return [[m[j][i] / w for j in range(3)] for i in range(3)]


class Plane:
    """Площина екрана мовою libass: спільні нахили (\\frx\\fry\\frz\\fax, масштаб) і де поставити рядок."""

    def __init__(self, view, u=1.2, v=0.45, dist=312.5):    # 312.5 — відстань до «камери» всередині libass
        self.u, self.v = u, v
        H = view.homography(u, v)
        self.ox, self.oy = H[0][2], H[1][2]
        g, h = H[2][0], H[2][1]
        c1 = [H[0][0] - self.ox * g, H[1][0] - self.oy * g, dist * g]
        c2 = [H[0][1] - self.ox * h, H[1][1] - self.oy * h, dist * h]
        self.sx = math.sqrt(sum(x * x for x in c1))
        q1 = [x / self.sx for x in c1]
        self.sh = sum(x * y for x, y in zip(q1, c2))
        r = [y - self.sh * x for x, y in zip(q1, c2)]
        self.sy = math.sqrt(sum(x * x for x in r))
        q2 = [x / self.sy for x in r]
        z = math.atan2(-q1[1], q2[1])
        cz, sz = math.cos(z), math.sin(z)
        a = [q1[i] * cz + q2[i] * sz for i in range(3)]
        w = [-q1[i] * sz + q2[i] * cz for i in range(3)]
        y = math.atan2(a[2], a[0])
        x = math.asin(max(-1.0, min(1.0, -(w[2] * math.cos(y) - w[0] * math.sin(y)))))
        self.rot = f"\\org({self.ox:.1f},{self.oy:.1f})\\frx{math.degrees(x):.3f}\\fry{math.degrees(y):.3f}\\frz{math.degrees(z):.3f}\\fax{self.sh / self.sx:.4f}"

    def at(self, u, v):
        du, dv = u - self.u, v - self.v
        return self.ox + self.sx * du + self.sh * dv, self.oy + self.sy * dv

    def font(self, size, px):
        """size — кегль у частках висоти екрана, px — у якому кеглі малює libass."""
        return f"\\fs{px:.0f}\\fscx{100 * size * self.sx / px:.2f}\\fscy{100 * size * self.sy / px:.2f}"


# ============================================================ картинка сцени ==
def _round(u0, s0, u1, s1, r, n=4):
    P = []
    for cx, cy, a0 in ((u1 - r, s0 + r, -90), (u1 - r, s1 - r, 0), (u0 + r, s1 - r, 90), (u0 + r, s0 + r, 180)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            P.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return P


ROWS = ((1.036, ["esc", *(f"F{i}" for i in range(1, 13)), ""], [1.036] * 14),
        (1, ["~\n`", "!\n1", "@\n2", "#\n3", "$\n4", "%\n5", "^\n6", "&\n7", "*\n8", "(\n9", ")\n0", "_\n-", "+\n=", "del"], [1] * 13 + [1.5]),
        (1, ["tab", *"QWERTYUIOP", "{\n[", "}\n]", "|\n\\"], [1.5] + [1] * 13),
        (1, ["caps", *"ASDFGHJKL", ":\n;", "\"\n'", "enter"], [1.8] + [1] * 11 + [1.7]),
        (1, ["shift", *"ZXCVBNM", "<\n,", ">\n.", "?\n/", "shift"], [2.35] + [1] * 10 + [2.15]),
        (1, ["fn", "ctrl", "alt", "win", "", "alt", "ctrl", "◂", "▾", "▸"], [1, 1, 1, 1.25, 5, 1.25, 1, 1, 1, 1]))


def _warp(img, view_pt, size, box):
    """Плоска картинка (box — її місце на площині) → кадр. view_pt(a, b) — проєкція площини."""
    from PIL import Image
    import numpy as np
    w, h = img.size
    a0, b0, a1, b1 = box
    A, B = [], []
    for sx, sy, a, b in ((0, 0, a0, b0), (w, 0, a1, b0), (w, h, a1, b1), (0, h, a0, b1)):
        x, y = view_pt(a, b)
        A += [[x, y, 1, 0, 0, 0, -sx * x, -sx * y], [0, 0, 0, x, y, 1, -sy * x, -sy * y]]
        B += [sx, sy]
    c = np.linalg.solve(np.array(A, float), np.array(B, float))
    return img.transform(size, Image.PERSPECTIVE, tuple(c), Image.BICUBIC)


def _screen_image(cover, tint, font):
    """Екран плеєра: обкладинка ліворуч (майже вся за кадром), кнопки, гучність. Праворуч — місце для рядків."""
    from PIL import Image, ImageDraw, ImageFilter
    import numpy as np
    Q = 1000
    w = int((U1 - U0) * Q)
    yy, xx = np.mgrid[0:Q, 0:w].astype("float32") / Q
    xx += U0
    glow = np.exp(-(((xx - 1.0) / 0.62) ** 2 + ((yy - 1.02) / 0.42) ** 2)) * 0.62 + 0.20 * yy + 0.14 * np.exp(-((xx + .1) / .8) ** 2)
    base = np.array([17, 16.5, 16], "float32") + glow[..., None] * (np.array(tint, "float32") * 0.46)
    im = Image.fromarray(np.clip(base, 0, 255).astype("uint8"), "RGB")
    d = ImageDraw.Draw(im)
    X = lambda u: int((u - U0) * Q)
    c0, c1, v0 = -0.02, 0.62, 0.115
    size = X(c1) - X(c0)
    try:
        cv = Image.open(cover).convert("RGB") if cover else None
    except Exception:
        cv = None
    if cv is None:                                     # без обкладинки — спокійний градієнт з ноткою
        g = np.linspace(0, 1, size, dtype="float32")[:, None, None] * np.ones((1, size, 1), "float32")
        cv = Image.fromarray(np.clip(np.array(tint, "float32") * (1.05 - .75 * g) + 12, 0, 255).astype("uint8"), "RGB")
        q = ImageDraw.Draw(cv)
        s = size / 100
        q.ellipse((30 * s, 62 * s, 48 * s, 76 * s), fill=(238, 236, 232))
        q.ellipse((58 * s, 55 * s, 76 * s, 69 * s), fill=(238, 236, 232))
        q.polygon([(44 * s, 68 * s), (48 * s, 68 * s), (48 * s, 32 * s), (44 * s, 34 * s)], fill=(238, 236, 232))
        q.polygon([(72 * s, 61 * s), (76 * s, 61 * s), (76 * s, 25 * s), (72 * s, 27 * s)], fill=(238, 236, 232))
        q.polygon([(44 * s, 33 * s), (76 * s, 24 * s), (76 * s, 33 * s), (44 * s, 42 * s)], fill=(238, 236, 232))
    m = min(cv.size)
    cv = cv.crop(((cv.width - m) // 2, (cv.height - m) // 2, (cv.width + m) // 2, (cv.height + m) // 2)).resize((size, size), Image.LANCZOS)
    cv = cv.point(lambda v: int(v * .86))
    sh = Image.new("L", im.size, 0)
    ImageDraw.Draw(sh).rounded_rectangle((X(c0), v0 * Q + 14, X(c1), v0 * Q + size + 22), 16, fill=150)
    im.paste((0, 0, 0), mask=sh.filter(ImageFilter.GaussianBlur(22)))
    mk = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mk).rounded_rectangle((0, 0, size - 1, size - 1), 14, fill=255)
    im.paste(cv, (X(c0), int(v0 * Q)), mk)
    y = v0 * Q + size + 46                             # зірочка й три крапки
    for i, u in enumerate((c1 - .085, c1 - .025)):
        d.ellipse((X(u) - 20, y - 20, X(u) + 20, y + 20), fill=(96, 94, 91))
        if i:
            for q in (-9, 0, 9):
                d.ellipse((X(u) + q - 2.6, y - 2.6, X(u) + q + 2.6, y + 2.6), fill=(225, 224, 222))
        else:
            d.polygon([(X(u) + (11 if k % 2 == 0 else 4.6) * math.sin(k * math.pi / 5), y - (11 if k % 2 == 0 else 4.6) * math.cos(k * math.pi / 5)) for k in range(10)], fill=(225, 224, 222))
    d.rounded_rectangle((X(c0), 862, X(c1), 869), 3, fill=(104, 102, 99))
    white, mx, y = (232, 231, 229), (X(c0) + X(c1)) / 2, 932
    for sgn, x in ((-1, mx - 120), (1, mx + 120)):
        for o in (0, 22):
            d.polygon([(x + sgn * (o - 22), y - 15), (x + sgn * o, y), (x + sgn * (o - 22), y + 15)], fill=white)
    d.rounded_rectangle((mx - 15, y - 21, mx - 5, y + 21), 2, fill=white)
    d.rounded_rectangle((mx + 5, y - 21, mx + 15, y + 21), 2, fill=white)
    d.arc((X(c1) - 34, y - 14, X(c1) - 4, y + 14), 200, 20, fill=white, width=3)
    d.arc((X(c1) - 34, y - 14, X(c1) - 4, y + 14), 20, 200, fill=(170, 169, 167), width=3)
    d.rounded_rectangle((X(1.385), 27, X(1.545), 63), 18, fill=(44, 43, 42))                 # гучність
    d.rounded_rectangle((X(1.40), 42, X(1.50), 48), 3, fill=(120, 118, 115))
    d.rounded_rectangle((X(1.40), 42, X(1.485), 48), 3, fill=white)
    d.polygon([(X(1.512), 42), (X(1.517), 42), (X(1.525), 36), (X(1.525), 54), (X(1.517), 48), (X(1.512), 48)], fill=white)
    d.ellipse((X(1.545), 920, X(1.585), 960), fill=(214, 212, 209))                          # кнопка тексту в кутку
    d.rounded_rectangle((X(1.555), 931, X(1.575), 945), 4, fill=(40, 39, 38))
    return im


def render(path, W, H, cover, fonts_dir, light=(232, 226, 216)):
    """Малює сцену у файл path (jpg)."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
    import numpy as np
    ss = 2 if max(W, H) <= 1400 else 1.5 if max(W, H) <= 2000 else 1
    V = View(int(W * ss), int(H * ss), OVER)
    w, h = V.W, V.H
    px = V.k                                           # пікселів на одиницю кадру 720×1280
    tint = (150, 144, 134)
    if cover:
        try:
            r = np.asarray(Image.open(cover).convert("RGB").resize((8, 8), Image.BILINEAR), "float32").reshape(-1, 3).mean(0)
            r = r / max(1.0, r.max()) * 150
            tint = tuple(float(a * .55 + b * .45) for a, b in zip(r, tint))
        except Exception:
            cover = ""
    font = lambda size: ImageFont.truetype(str(Path(fonts_dir) / "AvtGeo-Bold.ttf"), max(6, int(size)))
    im = Image.new("RGB", (w, h), (3, 3, 4))
    blur = lambda i, r: i.filter(ImageFilter.GaussianBlur(r)) if r > .3 else i

    def add(layer_fn, r, k=1.0):                       # світло: малюється на малій копії, розмивається і додається
        nonlocal im
        q = 4 if r > 12 else 1
        L = Image.new("RGB", (w // q, h // q))
        layer_fn(ImageDraw.Draw(L), q)
        L = blur(L, r / q).resize((w, h), Image.BILINEAR)
        im = ImageChops.add(im, L.point(lambda v: int(v * k)) if k != 1 else L)
    # далекі вогники кімнати, не у фокусі
    P = lambda x, y: (w / 2 + px * (x - V.cx), h / 2 + px * (y - V.cy))
    for (x, y), c, sz in (((355, 77), (226, 40, 26), .92), ((357, 15), (120, 12, 8), .9), ((602, 104), (64, 190, 34), .92), ((602, 40), (10, 46, 8), .8)):
        dy = 0 if H > W * 1.5 else (150 if H > W * 1.1 else 170)                             # у нижчих кадрах — ближче до екрана
        cx, cy = P(x, y + dy if y > 60 else y + dy)
        a, b = 19 * px * sz, 25 * px * sz
        add(lambda d, q: d.rounded_rectangle(((cx - a) / q, (cy - b) / q, (cx + a) / q, (cy + b) / q), 5 * px / q, fill=c), 3.2 * px)
        add(lambda d, q: d.ellipse(((cx - a * 2.6) / q, (cy - b * 2.4) / q, (cx + a * 2.6) / q, (cy + b * 2.4) / q), fill=tuple(int(v * .22) for v in c)), 26 * px)
    d = ImageDraw.Draw(im)
    poly = lambda pts, f: [f(*p) for p in pts]
    # корпус
    deck = [(-.42, .0), (1.80, .0), (1.80, 1.6), (-.42, 1.6)]
    d.polygon(poly(deck, V.deck), fill=(6, 6, 7))
    add(lambda q, z: q.polygon([(x / z, y / z) for x, y in poly([(.1, .02), (1.6, .02), (1.5, .20), (.2, .20)], V.deck)], fill=tuple(int(v * .12) for v in tint)), 16 * px)
    # підсвітка під клавішами
    keys = []
    for r, (_, names, widths) in enumerate(ROWS):
        x = 0.0
        for n, ww in zip(names, widths):
            u, s = KX + x * KU, KY + (r - .5) * KS
            keys.append((r, n, u + KU * .045, s + KS * .055, u + ww * KU - KU * .045, s + KS * .945))
            x += ww
    base = Image.new("L", (w, h))
    q = ImageDraw.Draw(base)
    for r, n, a, b, c, e in keys:
        q.polygon(poly(_round(a - .004, b - .004, c + .004, e + .005, .014), V.deck), fill=255)
    soft = blur(base, 2.6 * px).point(lambda v: int(v * .30))
    sharp = blur(base, .5 * px).point(lambda v: int(v * .78))
    lit = ImageChops.lighter(soft, sharp)
    im = ImageChops.add(im, Image.merge("RGB", [lit.point(lambda v, k=k: int(v * k)) for k in (.50, .56, .70)]))
    # самі клавіші: бічна грань, верх, тонкий відблиск на краю
    d = ImageDraw.Draw(im)
    for r, n, a, b, c, e in keys:
        lo, hi = poly(_round(a, b, c, e, .012), V.deck), poly(_round(a + .002, b + .002, c - .002, e - .002, .012), lambda u, s: V.deck(u, s, KH))
        if max(y for _, y in lo) < 0 or min(y for _, y in hi) > h or min(x for x, _ in hi) > w or max(x for x, _ in lo) < 0:
            continue
        for i in range(len(lo)):                       # грані між основою і верхом
            j = (i + 1) % len(lo)
            d.polygon([lo[i], lo[j], hi[j], hi[i]], fill=(5, 5, 7))
        g = max(0.0, 1 - (b - KY) / .5)
        t = 7 + 8 * g
        d.polygon(hi, fill=(int(t), int(t), int(t * 1.08)))
        k = len(hi) // 4
        d.line(hi[3 * k:] + hi[:1], fill=(int(26 + 30 * g),) * 2 + (int(30 + 32 * g),), width=max(1, int(.8 * px)))         # дальній край ловить світло екрана
        d.line(hi[2 * k:3 * k + 1], fill=(24, 26, 32), width=max(1, int(.7 * px)))
    # написи на клавішах — однією картинкою в площині верху
    Q = 1500 if ss > 1 else 2000
    b0, b1, s0, s1 = KX, KX + 14.6 * KU, KY - .5 * KS, KY + 5.6 * KS
    T = Image.new("L", (int((b1 - b0) * Q), int((s1 - s0) * Q)))
    q = ImageDraw.Draw(T)
    fb, fs, ft = font(KS * Q * .38), font(KS * Q * .27), font(KS * Q * .17)
    for r, n, a, b, c, e in keys:
        if not n:
            continue
        x, y = ((a + c) / 2 - b0) * Q, ((b + e) / 2 - s0) * Q
        if "\n" in n:
            up, dn = n.split("\n")
            q.text((x, y - KS * Q * .19), up, font=fs, fill=225, anchor="mm")
            q.text((x, y + KS * Q * .19), dn, font=fs, fill=240, anchor="mm")
        elif n in "◂▾▸":
            z = KS * Q * .10
            q.polygon({"◂": [(x + z, y - z), (x + z, y + z), (x - z, y)], "▸": [(x - z, y - z), (x - z, y + z), (x + z, y)], "▾": [(x - z, y - z), (x + z, y - z), (x, y + z)]}[n], fill=235)
        else:
            q.text((x, y), n, font=fb if len(n) == 1 else ft, fill=250 if len(n) == 1 else 215, anchor="mm")
    T = _warp(T, lambda u, s: V.deck(u, s, KH), (w, h), (b0, s0, b1, s1))
    halo = blur(T, 3.2 * px).point(lambda v: int(v * .55))
    im = ImageChops.add(im, Image.merge("RGB", [halo.point(lambda v, k=k: int(v * k)) for k in (.42, .5, .72)]))
    im.paste((236, 240, 250), mask=T)
    # екран: рамка, сам екран
    d = ImageDraw.Draw(im)
    d.polygon(poly(_round(U0 - .05, -.05, U1 + .05, 1.05, .05, 8), V.screen), fill=(7, 7, 8))
    rim = poly(_round(U0 - .05, -.05, U1 + .05, 1.05, .05, 8), V.screen)
    d.line(rim[-9:] + rim[:18], fill=(38, 37, 36), width=max(1, int(1.1 * px)))
    S = _screen_image(cover, tint, font)
    hole = _warp(Image.new("L", S.size, 255), V.screen, (w, h), (U0, 0, U1, 1))
    S = _warp(S, V.screen, (w, h), (U0, 0, U1, 1))
    im.paste(S, mask=blur(hole, .4 * px))
    # світло екрана м'яко розливається довкола
    sm = Image.composite(S, Image.new("RGB", (w, h)), hole).resize((w // 8, h // 8), Image.BILINEAR)
    im = ImageChops.add(im, blur(sm, 34 * px / 8).point(lambda v: int(v * .30)).resize((w, h), Image.BICUBIC))
    # глибина різкості: найближчі клавіші й далекий лівий край ледь не у фокусі
    yy, xx = np.mgrid[0:h // 8, 0:w // 8].astype("float32")
    yy, xx = yy * 8 / px + V.cy - h / 2 / px, xx * 8 / px + V.cx - w / 2 / px
    m = np.clip((yy + xx * .55 - 1330) / 330, 0, 1) * .9 + np.clip((130 - xx) / 420, 0, 1) * .55
    im = Image.composite(blur(im, 3.4 * px), im, Image.fromarray((np.clip(m, 0, 1) * 255).astype("uint8"), "L").resize((w, h), Image.BILINEAR))
    W, H = int(W * OVER) // 2 * 2, int(H * OVER) // 2 * 2
    im = im.resize((W, H), Image.LANCZOS)
    a = np.asarray(im, "float32")                      # зернинка: без неї темні переходи йдуть смугами
    a = np.clip(a + np.random.default_rng(5).normal(0, 1.5, (H, W, 1)).astype("float32"), 0, 255).astype("uint8")
    tmp = Path(path).with_suffix(f".{os.getpid()}.tmp")
    Image.fromarray(a, "RGB").save(tmp, "JPEG", quality=95, subsampling=0)
    os.replace(tmp, path)


def background(cache, W, H, cover, fonts_dir):
    """Готова сцена з кешу або щойно намальована. Повертає шлях."""
    c = Path(cover) if cover else None
    k = f"{SCENE_VER}|{W}x{H}|" + (f"{c}|{c.stat().st_mtime_ns}" if c and c.exists() else "")
    out = Path(cache) / f"laptop_{hashlib.sha1(k.encode()).hexdigest()[:14]}.jpg"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        render(out, W, H, str(c) if c and c.exists() else "", fonts_dir)
    return out
