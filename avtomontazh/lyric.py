# -*- coding: utf-8 -*-
"""
Ліричне відео «за прикладом»: без вихідного відео, усе малюється з тексту пісні.
  • заставка: подвійна чотирипроменева зірка росте з чорного й заливає екран;
  • на кожній фразі фон змінюється (темний ↔ світлий), колір тексту інвертується;
  • слова з'являються в момент звучання: спершу прозорі й розмиті, за ~0.3 с — чіткі;
  • «потертий друк»: цятки й подряпини на літерах, підтікання вниз;
  • краплі води по екрану; ледь помітне мерехтіння як у старої плівки;
  • маленька глянцева зірка-логотип, що обертається, внизу по центру.
Усе рендериться одним проходом FFmpeg + libass (без покадрового Python).
"""
MODULE_VERSION = "123"          # має збігатися з версією app.py
import math
import os
import random
import shutil
import struct
import time
from pathlib import Path

import engine as E

LYRIC_FONT = "Avt Lyric Serif"            # вбудований шрифт (Noto Serif Black, OFL), лежить у fonts/

THEMES = {
    "night_sand": {"name": "Ніч і пісок", "dark": "#1b2240", "light": "#e6d5b5"},
    "ink_paper":  {"name": "Чорнило й папір", "dark": "#161616", "light": "#eee7db"},
    "forest":     {"name": "Ліс і льон", "dark": "#14281f", "light": "#e3dbc5"},
    "ocean":      {"name": "Океан і туман", "dark": "#0e2838", "light": "#d8e4e6"},
    "plum":       {"name": "Слива й персик", "dark": "#2a1838", "light": "#f2d9c4"},
    "navy_sand":  {"name": "Синій і пісок", "dark": "#05032e", "light": "#c9a46c"},
    "pink":       {"name": "Рожевий і бордо", "dark": "#4a0716", "light": "#f6b9c1"},
    "mono":       {"name": "Чорне й біле", "dark": "#0b0b0b", "light": "#ededed"},
    "red_film":   {"name": "Червона плівка", "dark": "#200508", "light": "#e06a66"},
    "neon":       {"name": "Неон", "dark": "#0a0618", "light": "#ff5bd8"},
    "credits":    {"name": "Кінотитри", "dark": "#050505", "light": "#f2efe6"},
    "chat":       {"name": "Месенджер", "dark": "#0e1621", "light": "#e9f1fb"},
    "paper":      {"name": "Папір і чорнило", "dark": "#1d1a3a", "light": "#f3ecdd"},
    "cutout":     {"name": "Вирізки", "dark": "#2a2622", "light": "#f4efe4"},
    "pop":        {"name": "Чорний і жовтий", "dark": "#0b0b0b", "light": "#ffe14d"},
    "subs":       {"name": "Субтитри", "dark": "#101418", "light": "#ffffff"},
    "glitch":     {"name": "Гліч", "dark": "#07070c", "light": "#f2f2f2"},
    "polaroid":   {"name": "Корок і папір", "dark": "#3a2f28", "light": "#fbf6ec"},
    "comic":      {"name": "Комікс", "dark": "#ffd23f", "light": "#141414"},
    "space":      {"name": "Космос", "dark": "#05060f", "light": "#e8ecff"},
    "aqua":       {"name": "Акварель", "dark": "#f5f0e6", "light": "#2b2d42"},
    "stories":    {"name": "Сторіз", "dark": "#ff6f91", "light": "#111111"},
    "typewriter": {"name": "Машинка", "dark": "#ece6d8", "light": "#1e1c1a"},
    # --- з роликів-прикладів (v82+)
    "red_room":   {"name": "Червоне світло", "dark": "#350000", "light": "#d00004"},
    "cream_ink":  {"name": "Крем і чорнило", "dark": "#04004e", "light": "#f3dfc4"},
    "violet":     {"name": "Фіолетова ніч", "dark": "#02021c", "light": "#6a4bb0"},
    "typed":      {"name": "Чорне на білому", "dark": "#000000", "light": "#fdfdfd"},
    "rose_dusk":  {"name": "Рожевий захід", "dark": "#2a0000", "light": "#e88278"},
    "wine_cream": {"name": "Бордо і крем", "dark": "#340000", "light": "#fcd9a4"},
    "soft_mono":  {"name": "М'яке ч/б", "dark": "#0b0b0b", "light": "#f0f0f0"},
    "note_red":   {"name": "Темно-червоне", "dark": "#4a0000", "light": "#f7efe2"},
    "laptop":     {"name": "Ніч і екран", "dark": "#050507", "light": "#ffffff"},
    "wine_sand":  {"name": "Бордо і пісок", "dark": "#2e0002", "light": "#f7d9a2"},
}

# ------------------------------------------------------------- шаблони
# Кожен шаблон — це спосіб показувати текст (і свої налаштування за замовчуванням).
# «star» — оригінальний шаблон зі зіркою-заставкою і краплями; решта — кінетична типографіка.
TEMPLATES = {
    "star": {"name": "Зірка і краплі", "desc": "Заставка-зірка, слова проявляються, потертий друк, краплі на склі",
             "look": {"theme": "night_sand", "intro": False, "drops": True, "grunge": True, "flicker": True,
                      "logo": True, "switch_bg": True, "max_words": 4}},
    "sand": {"name": "Пісок і ніч", "desc": "Дрібна фраза росте по слову, потім великі вузькі слова на весь екран; фон блимає на кожному слові",
             "look": {"theme": "navy_sand", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": True, "max_words": 4},
             "small": "Avt Round", "big": "Avt Cond Medium", "big_upper": True, "big_sx": 78, "mode": "alt",
             "flip": "word", "deco": "star", "caption": "deco"},
    "cinema": {"name": "Німе кіно", "desc": "Сірий фон з затемненими краями, вузький шрифт, великі й дрібні слова",
               "look": {"theme": "mono", "intro": False, "drops": False, "grunge": False, "flicker": True,
                        "logo": False, "switch_bg": True, "max_words": 4},
               "small": "Avt Narrow", "big": "Avt Narrow", "big_upper": False, "big_sx": 100, "mode": "alt",
               "flip": "phrase", "light_major": True, "vignette": 0.32, "grain": 6, "caption": "under"},
    "disc": {"name": "Платівка", "desc": "Обкладинка пісні крутиться платівкою, текст збоку, «…» у паузах",
             "look": {"theme": "mono", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": True, "max_words": 5},
             "small": "Avt Cond", "big": "Avt Cond", "big_upper": True, "big_sx": 92, "mode": "build",
             "flip": "phrase", "layout": "disc", "dots": True, "caption": "under"},
    "pink": {"name": "Рожеві мрії", "desc": "Рожевий і бордо з м'якою віньєткою, великі слова, зірочка-іскра внизу",
             "look": {"theme": "pink", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": True, "max_words": 4},
             "small": "Avt Round", "big": "Avt Cond", "big_upper": True, "big_sx": 96, "mode": "alt",
             "flip": "word", "vignette": 0.28, "deco": "sparkle", "caption": "under"},
    "redfilm": {"name": "Червона плівка", "desc": "Кожне слово окремо, великими літерами, зерно плівки і світлова пляма",
                "look": {"theme": "red_film", "intro": False, "drops": False, "grunge": True, "flicker": True,
                         "logo": False, "switch_bg": True, "max_words": 4},
                "small": "Avt Cond", "big": "Avt Cond", "big_upper": True, "big_sx": 92, "mode": "big",
                "flip": "word", "vignette": 0.5, "spot": True, "grain": 8, "jitter": True, "caption": "under"},
    "neon": {"name": "Неон", "desc": "Темний фон, слова світяться неоновим сяйвом і зрідка «блимають», як вивіска",
             "look": {"theme": "neon", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": False, "max_words": 4},
             "small": "Avt Round", "big": "Avt Cond", "big_upper": True, "big_sx": 90, "mode": "alt",
             "flip": "phrase", "glow": True, "vignette": 0.35, "caption": "under"},
    "credits": {"name": "Кінотитри", "desc": "Чорні смуги зверху й знизу, кадр-«кіно», тонкий текст у нижній смузі",
                "look": {"theme": "credits", "intro": False, "drops": False, "grunge": False, "flicker": False,
                         "logo": False, "switch_bg": False, "max_words": 6},
                "small": "Avt Lyric Serif", "big": "Avt Lyric Serif", "big_upper": False, "big_sx": 100, "mode": "small",
                "flip": "phrase", "letterbox": True, "grain": 4, "vignette": 0.25, "caption": "none"},
    "chat": {"name": "Чат", "desc": "Рядки пісні приходять як повідомлення в месенджері: «друкує…», бульбашки ліворуч і праворуч",
             "look": {"theme": "chat", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": False, "max_words": 7, "sticker": False},
             "small": "Avt Round", "big": "Avt Round", "chat": True, "caption": "none"},
    "hand": {"name": "Рукопис", "desc": "Світлий папір, слова пишуться чорнилом літера за літерою, курсивом",
             "look": {"theme": "paper", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": False, "max_words": 5, "sticker": False},
             "small": "Avt Accent", "big": "Avt Accent", "hand": True, "paper": True, "grain": 3, "vignette": 0.2, "caption": "none"},
    "cutout": {"name": "Вирізки", "desc": "Кожне слово — клаптик паперу свого кольору й нахилу, як вирізки з журналу",
               "look": {"theme": "cutout", "intro": False, "drops": False, "grunge": False, "flicker": False,
                        "logo": False, "switch_bg": False, "max_words": 5, "sticker": False},
               "small": "Avt Cond", "big": "Avt Cond", "cutout": True, "grain": 4, "vignette": 0.3, "caption": "none"},
    "oneword": {"name": "По слову", "desc": "Одне слово за раз — велике, по центру, з легким «стрибком», як субтитри в TikTok",
                "look": {"theme": "pop", "intro": False, "drops": False, "grunge": False, "flicker": False,
                         "logo": False, "switch_bg": False, "max_words": 6, "sticker": False},
                "small": "Avt Cond", "big": "Avt Cond", "oneword": True, "caption": "none"},
    "subs": {"name": "Субтитри", "desc": "Чистий текст унизу на напівпрозорій плашці, слово, що звучить, підсвічене. Найкраще на відео-фоні",
             "look": {"theme": "subs", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": False, "max_words": 9, "sticker": False},
             "small": "Avt Round", "big": "Avt Round", "subs": True, "caption": "none"},
    "typewriter": {"name": "Друкарська машинка", "desc": "Літери з'являються по одній, з курсором, на світлому папері",
                   "look": {"theme": "typewriter", "intro": False, "drops": False, "grunge": False, "flicker": False,
                            "logo": False, "switch_bg": False, "max_words": 6, "sticker": False},
                   "small": "Avt Narrow", "big": "Avt Narrow", "typewriter": True, "grain": 4, "vignette": 0.25, "caption": "none"},
    "glitch": {"name": "Гліч", "desc": "Текст «збоїть»: червоний і блакитний двійники смикаються, коли з'являється слово",
               "look": {"theme": "glitch", "intro": False, "drops": False, "grunge": False, "flicker": False,
                        "logo": False, "switch_bg": False, "max_words": 4, "sticker": False},
               "small": "Avt Swiss Black", "big": "Avt Swiss Black", "glitch": True, "grain": 6, "vignette": 0.3, "caption": "none"},
    "polaroid": {"name": "Полароїд", "desc": "Твоє фото (або обкладинка) у білій рамці полароїда, а під ним рядки, наче підписані рукою",
                 "look": {"theme": "polaroid", "intro": False, "drops": False, "grunge": False, "flicker": False,
                          "logo": False, "switch_bg": False, "max_words": 5, "sticker": False},
                 "small": "Avt Accent", "big": "Avt Accent", "polaroid": True, "grain": 4, "vignette": 0.35, "caption": "none"},
    "comic": {"name": "Комікс", "desc": "Жовтий фон у крапочку, слова в білих «вибухах» і бульбашках з чорним контуром, як у коміксі",
              "look": {"theme": "comic", "intro": False, "drops": False, "grunge": False, "flicker": False,
                       "logo": False, "switch_bg": False, "max_words": 4, "sticker": False},
              "small": "Avt Cond", "big": "Avt Cond", "comic": True, "caption": "none"},
    "space": {"name": "Космос", "desc": "Глибоке небо з зірками, що повільно пливуть шарами, і падаючими зорями; текст ледь світиться",
              "look": {"theme": "space", "intro": False, "drops": False, "grunge": False, "flicker": False,
                       "logo": False, "switch_bg": False, "max_words": 5, "sticker": False},
              "small": "Avt Round", "big": "Avt Round", "space": True, "vignette": 0.4, "caption": "none"},
    "aqua": {"name": "Акварель", "desc": "Світлий папір, по якому повільно розтікаються ніжні акварельні плями; текст чорнилом із засічками",
             "look": {"theme": "aqua", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": False, "max_words": 5, "sticker": False},
             "small": "Avt Lyric Serif", "big": "Avt Lyric Serif", "aqua": True, "grain": 3, "vignette": 0.15, "caption": "none"},
    "stories": {"name": "Сторіз", "desc": "Рядки на білих плашках із заокругленими краями, як текст у сторіз Instagram; фон — твоє фото чи колір",
                "look": {"theme": "stories", "intro": False, "drops": False, "grunge": False, "flicker": False,
                         "logo": False, "switch_bg": False, "max_words": 6, "sticker": False},
                "small": "Avt Round", "big": "Avt Round", "stories": True, "caption": "none"},
    "swiss": {"name": "Чорне й біле", "desc": "Строгий гротеск: дрібні рядки і величезні жирні слова, чорне-біле",
              "look": {"theme": "mono", "intro": False, "drops": False, "grunge": False, "flicker": False,
                       "logo": False, "switch_bg": True, "max_words": 4},
              "small": "Avt Swiss", "big": "Avt Swiss Black", "big_upper": False, "big_sx": 100, "mode": "alt",
              "flip": "word", "big_track": -3, "caption": "under"},
    # --- за роликами-прикладами: малює styles.py
    "redroom": {"name": "Червона кімната", "desc": "Червоне світло з одного боку кадру: фон і текст міняються місцями на кожному слові, довгі слова — по складах",
                "look": {"theme": "red_room", "intro": False, "drops": False, "grunge": False, "flicker": False,
                         "logo": False, "switch_bg": True, "max_words": 6, "sticker": False},
                "small": "Avt Swiss Black", "big": "Avt Tall", "big_sx": 100, "mix": "mix_phrases", "cycle": ["small", "big"],
                "halo": True, "syll": True, "small_k": 0.082, "ramp": [180, 0.58], "ink": 0.75, "wonky": 0.5, "caption": "deco"},
    "tape": {"name": "Зсув плівки", "desc": "Крем і синє чорнило: фраза сходинкою, велике слово, коло, що росте; літери на мить «рвуться» смугами",
             "look": {"theme": "cream_ink", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": True, "max_words": 4, "sticker": False},
             "small": "Avt Narrow", "big": "Avt Tall", "big_sx": 100, "mix": "mix_phrases", "cycle": ["two", "big", "circle", "big"],
             "tear": True, "small_k": 0.068, "halo": True, "start_light": True, "deco": "flower", "grain": 5, "vignette": 0.10, "caption": "deco"},
    "violet": {"name": "Фіолетова зірка", "desc": "Зірка розкриває кадр, фіолетове світло пульсує, великі слова з потертостями",
               "look": {"theme": "violet", "intro": False, "drops": False, "grunge": True, "flicker": True,
                        "logo": False, "switch_bg": True, "max_words": 4, "sticker": False},
               "small": "Avt Cond Medium", "big": "Avt Tall", "big_sx": 100, "mix": "mix_phrases", "cycle": ["small", "big"],
               "opener": "star", "small_k": 0.085, "deco": "star", "vignette": 0.30, "grain": 7, "caption": "none"},
    "letters": {"name": "Друк по літерах", "desc": "Рядок друкується літера за літерою рівно в темпі співу, ледь похитується, чорне й біле міняються",
                "look": {"theme": "typed", "intro": False, "drops": False, "grunge": False, "flicker": False,
                         "logo": False, "switch_bg": True, "max_words": 5, "sticker": False},
                "small": "Avt Narrow", "big": "Avt Narrow", "mix": "letters_phrases", "small_k": 0.088, "caption": "deco"},
    "wine": {"name": "Бордо і пісок", "desc": "Хвилясті літери, ніби вирізані з паперу, дрібні рядки між ними і спалахи теплого світла",
             "look": {"theme": "wine_sand", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": True, "max_words": 4, "sticker": False},
             "small": "Avt Round", "big": "Avt Tall", "big_sx": 90, "mix": "mix_phrases", "cycle": ["big", "small"],
             "wonky": 1.0, "pulse": 0.22, "rehit": 0.42, "small_k": 0.078, "deco": "star", "caption": "none"},
    "shards": {"name": "Подряпини", "desc": "Чорне й біле: величезні слова, вздовж яких ворушаться гострі скалки, між ними — дрібні жирні рядки",
               "look": {"theme": "typed", "intro": False, "drops": False, "grunge": False, "flicker": False,
                        "logo": False, "switch_bg": True, "max_words": 4, "sticker": False},
               "small": "Avt Swiss Black", "big": "Avt Tall", "big_sx": 100, "mix": "mix_phrases", "cycle": ["big", "small"],
               "shards": True, "wonky": 0.35, "small_k": 0.078, "opener": "dot", "caption": "deco"},
    "dusk": {"name": "Рожевий захід", "desc": "Рожеве світло з кута, щоразу інший кадр: коло, смуга, поділений екран, рукописне слово на тлі великого",
             "look": {"theme": "rose_dusk", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": True, "max_words": 4, "sticker": False},
             "small": "Avt Round", "big": "Avt Tall", "big_sx": 90, "script": "Avt Script", "strip_font": "Avt Lyric Serif",
             "mix": "mix_phrases", "cycle": ["big", "circle", "big", "split", "splitR", "strip", "big", "ghost"],
             "ramp": [-25, 0.55], "small_k": 0.078, "deco": "star", "caption": "none"},
    "ember": {"name": "Бордо і крем", "desc": "Слово спалахує кремовим світлом і пригасає до піщаного — як вуглинка, у такт пісні",
              "look": {"theme": "wine_cream", "intro": False, "drops": False, "grunge": False, "flicker": False,
                       "logo": False, "switch_bg": True, "max_words": 4, "sticker": False},
              "small": "Avt Round", "big": "Avt Tall", "big_sx": 88, "mix": "mix_phrases", "cycle": ["small", "big"],
              "wonky": 0.55, "pulse": 0.27, "rehit": 0.36, "breathe": True, "small_k": 0.086, "deco": "star", "caption": "none"},
    "loud": {"name": "Гучно", "desc": "Кожне слово — на весь екран, важкими хвилястими літерами; чорне й біле з глибокою тінню по краях, «…» у паузах",
             "look": {"theme": "typed", "intro": False, "drops": False, "grunge": False, "flicker": False,
                      "logo": False, "switch_bg": True, "max_words": 4, "sticker": False},
             "small": "Avt Round", "big": "Avt Tall", "big_sx": 100, "mix": "mix_phrases", "cycle": ["big"], "big_cap": 0.62, "big_w": 0.92,
             "wonky": 0.7, "vignette": 0.5, "dots": True, "caption": "deco"},
    "minimal": {"name": "Мінімал", "desc": "Одне-два дрібні жирні слова по центру з м'яким сяйвом довкола; нічого зайвого",
                "look": {"theme": "soft_mono", "intro": False, "drops": False, "grunge": False, "flicker": False,
                         "logo": False, "switch_bg": True, "max_words": 5, "sticker": False},
                "small": "Avt Geo", "big": "Avt Geo", "mix": "minimal_phrases", "small_k": 0.086, "caption": "deco"},
    "softlight": {"name": "Розмите світло", "desc": "Фон повільно світлішає від чорного до білого й гасне, слова наводяться на різкість і стоять рівним стовпчиком",
                  "look": {"theme": "typed", "intro": False, "drops": False, "grunge": False, "flicker": False,
                           "logo": False, "switch_bg": True, "max_words": 6, "sticker": False},
                  "small": "Avt Narrow", "big": "Avt Narrow", "mix": "softlight_phrases", "small_k": 0.082, "caption": "deco"},
    "notes": {"name": "Нотки", "desc": "Ряд нот заповнюється світлом слово за словом, під ним дрібний рядок; темно-червоне світло дихає разом зі співом",
              "look": {"theme": "note_red", "intro": False, "drops": False, "grunge": False, "flicker": False,
                       "logo": False, "switch_bg": True, "max_words": 5, "sticker": False},
              "small": "Avt Round", "big": "Avt Round", "mix": "notes_phrases", "small_k": 0.050, "vignette": 0.72, "caption": "deco"},
    "laptop": {"name": "Екран ноутбука", "desc": "Нічна кімната, ноутбук упритул і під кутом: на екрані обкладинка пісні й рядки, що гортаються вгору",
               "look": {"theme": "laptop", "intro": False, "drops": False, "grunge": False, "flicker": False,
                        "logo": False, "switch_bg": False, "max_words": 6, "sticker": False},
               "small": "Avt Geo", "big": "Avt Geo", "mix": "laptop_phrases", "grain": 6, "vignette": 0.3, "caption": "none"},
    "trail": {"name": "Шлейф", "desc": "Слова в'їжджають збоку й лишають за собою прозорий слід; рядок стоїть драбинкою й повільно хилиться",
              "look": {"theme": "typed", "intro": False, "drops": False, "grunge": False, "flicker": False,
                       "logo": False, "switch_bg": True, "max_words": 5, "sticker": False},
              "small": "Avt Narrow", "big": "Avt Narrow", "mix": "trail_phrases", "small_k": 0.125, "caption": "deco"},
}

LYRIC_DEFAULTS = {
    "theme": "night_sand", "font": LYRIC_FONT, "size": 1.0, "max_words": 4,
    "intro": True, "switch_bg": True, "grunge": True, "drops": True, "flicker": True, "logo": True,
    "uppercase": False, "logo_speed": 5, "logo_text": "MusicL.F.", "template": "star", "sticker": True,
    "progress": False, "anim": "auto", "trans": "cut", "echo": False, "bg_media": "", "bg_dim": 0.45,
    "sticker_style": "eq", "custom_dark": "#1b2240", "custom_light": "#e6d5b5", "font_small": "", "font_big": "", "big_by": "template", "vboost": 0, "font_accent": "", "stretch": True,
    "bg_anim": "", "beat_fx": "", "endcard": False, "desc_tpl": "", "disc_ring": False,
    "y_off": 0.0, "layout_mode": "", "icons": True,
    "outline": 0, "wave_bar": False, "vhs": False, "kenburns": True, "echo_tail": False,
    "grade": "", "logo_img": "", "logo_pos": "br", "logo_op": 0.85, "logo_size": 0.2,
    "particles": "", "beat_text": False, "text_auto": True, "frame": "", "grad_text": "", "bg_cover": False,
    "bg_list": [], "bg_every": "auto", "bg_trans": "cut",
    "cover_colors": False, "audio_eq": "", "next_line": True, "text_band": False, "light_leak": False, "story_box": "",
}

LYRIC_FORMATS = {
    "vertical": (1080, 1920, "TikTok 9:16"),
    "portrait": (1080, 1350, "Instagram 4:5"),
    "square": (1080, 1080, "Квадрат 1:1"),
    "classic": (1440, 1080, "Як у прикладі 4:3"),
    "wide": (1920, 1080, "YouTube 16:9"),
    "_preview": (540, 960, "прев'ю шаблону"),
}


# ------------------------------------------------------------- шрифт: ширина тексту
class FontMetrics:
    """Мінімальний читач TTF/OTF (cmap + hmtx), щоб знати ширину тексту без сторонніх бібліотек."""

    def __init__(self, path):
        d = Path(path).read_bytes()
        self.ok = False
        self.cap = 0.58                      # висота великої літери відносно розміру шрифту libass
        try:
            n = struct.unpack(">H", d[4:6])[0]
            tables = {}
            for i in range(n):
                tag, _, off, ln = struct.unpack(">4sIII", d[12 + 16 * i: 28 + 16 * i])
                tables[tag] = (off, ln)
            off = tables[b"head"][0]
            self.upem = struct.unpack(">H", d[off + 18: off + 20])[0]
            off = tables[b"hhea"][0]
            asc, desc = struct.unpack(">hh", d[off + 4: off + 8])
            n_hm = struct.unpack(">H", d[off + 34: off + 36])[0]
            self.height = asc - desc
            if b"OS/2" in tables:
                o = tables[b"OS/2"][0]
                wa, wd = struct.unpack(">HH", d[o + 74: o + 78])
                if wa + wd > 0:
                    self.height = wa + wd
                ver = struct.unpack(">H", d[o: o + 2])[0]
                if ver >= 2:
                    self.cap = struct.unpack(">h", d[o + 88: o + 90])[0] / max(1, self.height)
            off = tables[b"hmtx"][0]
            self.adv = [struct.unpack(">H", d[off + 4 * i: off + 4 * i + 2])[0] for i in range(n_hm)]
            self.cmap = self._cmap(d, tables[b"cmap"][0])
            self.ok = True
        except Exception:
            pass

    @staticmethod
    def _cmap(d, base):
        n = struct.unpack(">H", d[base + 2: base + 4])[0]
        best = None
        for i in range(n):
            pid, eid, off = struct.unpack(">HHI", d[base + 4 + 8 * i: base + 12 + 8 * i])
            fmt = struct.unpack(">H", d[base + off: base + off + 2])[0]
            if fmt == 12 or (fmt == 4 and best is None):
                best = (fmt, base + off)
        m = {}
        if not best:
            return m
        fmt, o = best
        if fmt == 4:
            seg = struct.unpack(">H", d[o + 6: o + 8])[0] // 2
            ends = struct.unpack(f">{seg}H", d[o + 14: o + 14 + 2 * seg])
            p = o + 16 + 2 * seg
            starts = struct.unpack(f">{seg}H", d[p: p + 2 * seg])
            deltas = struct.unpack(f">{seg}h", d[p + 2 * seg: p + 4 * seg])
            ro_pos = p + 4 * seg
            ros = struct.unpack(f">{seg}H", d[ro_pos: ro_pos + 2 * seg])
            for k in range(seg):
                for c in range(starts[k], ends[k] + 1):
                    if c == 0xFFFF:
                        continue
                    if ros[k] == 0:
                        g = (c + deltas[k]) & 0xFFFF
                    else:
                        gp = ro_pos + 2 * k + ros[k] + 2 * (c - starts[k])
                        g = struct.unpack(">H", d[gp: gp + 2])[0]
                        if g:
                            g = (g + deltas[k]) & 0xFFFF
                    m[c] = g
        else:
            ng = struct.unpack(">I", d[o + 12: o + 16])[0]
            for k in range(ng):
                a, b, g = struct.unpack(">III", d[o + 16 + 12 * k: o + 28 + 12 * k])
                if b - a > 70000:
                    continue
                for c in range(a, b + 1):
                    m[c] = g + (c - a)
        return m

    def width(self, text, ass_size, spacing=0.0):
        """Ширина рядка в пікселях для розміру шрифту libass (розмір = висота рядка)."""
        if not self.ok:
            return len(text) * ass_size * 0.55
        em = ass_size * self.upem / max(1, self.height)
        w = 0
        for ch in text:
            g = self.cmap.get(ord(ch), 0)
            w += self.adv[min(g, len(self.adv) - 1)]
        return w * em / self.upem + spacing * len(text)


_metrics = {}


def metrics_for(family):
    if family not in _metrics:
        path = None
        if E.FONTS_DIR.is_dir():
            for f in E.FONTS_DIR.iterdir():
                if f.suffix.lower() in (".ttf", ".otf") and E.font_family(f) == family:
                    path = f
                    break
        _metrics[family] = FontMetrics(path) if path else None
    return _metrics[family]


# ------------------------------------------------------------- малювання ASS
def col(hex_color):
    return f"&H{E.bgr(hex_color)}&"


def mix(a, b, t):
    a = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def star_path(R, k=0.16):
    """Чотирипроменева зірка з увігнутими боками, центр у (0,0)."""
    pts = [(R, 0), (2 * R, R), (R, 2 * R), (0, R)]
    out = [f"m {R:.1f} 0"]
    for i in range(4):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % 4]
        # контрольні точки тягнемо до центру — боки стають увігнутими
        c1 = ((x1 - R) * 0.30 + (x2 - R) * 0.12 + R, (y1 - R) * 0.30 + (y2 - R) * 0.12 + R)
        c2 = ((x1 - R) * 0.12 + (x2 - R) * 0.30 + R, (y1 - R) * 0.12 + (y2 - R) * 0.30 + R)
        out.append(f"b {c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {x2:.1f} {y2:.1f}")
    return " ".join(out)


def ellipse_path(cx, cy, rx, ry):
    k = 0.5523
    return (f"m {cx:.1f} {cy - ry:.1f} b {cx + k * rx:.1f} {cy - ry:.1f} {cx + rx:.1f} {cy - k * ry:.1f} {cx + rx:.1f} {cy:.1f} "
            f"b {cx + rx:.1f} {cy + k * ry:.1f} {cx + k * rx:.1f} {cy + ry:.1f} {cx:.1f} {cy + ry:.1f} "
            f"b {cx - k * rx:.1f} {cy + ry:.1f} {cx - rx:.1f} {cy + k * ry:.1f} {cx - rx:.1f} {cy:.1f} "
            f"b {cx - rx:.1f} {cy - k * ry:.1f} {cx - k * rx:.1f} {cy - ry:.1f} {cx:.1f} {cy - ry:.1f}")


def blob_path(cx, cy, r, rnd, n=7):
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n + rnd.uniform(-0.25, 0.25)
        rr = r * rnd.uniform(0.55, 1.15)
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return "m " + " l ".join(f"{x:.1f} {y:.1f}" for x, y in pts)


def scratch_path(x, y, length, w, rnd):
    x2 = x + rnd.uniform(-w * 2, w * 2)
    return (f"m {x:.1f} {y:.1f} l {x + w:.1f} {y:.1f} l {x2 + w * 0.6:.1f} {y + length:.1f} "
            f"l {x2:.1f} {y + length:.1f}")


def smooth_blob(cx, cy, rx, ry, rnd, n=9, var=0.10, top_pull=0.0):
    """Замкнена гладка «неідеальна» крапля (Catmull-Rom → Безьє)."""
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n - math.pi / 2
        k = 1 + rnd.uniform(-var, var)
        x, y = cx + rx * k * math.cos(a), cy + ry * k * math.sin(a)
        if top_pull and math.sin(a) < -0.3:          # верх трохи загострений — крапля тягнеться вниз
            y -= ry * top_pull * (-math.sin(a) - 0.3)
            x = cx + (x - cx) * (1 - top_pull * 0.5 * (-math.sin(a) - 0.3))
        pts.append((x, y))
    out = [f"m {pts[0][0]:.1f} {pts[0][1]:.1f}"]
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        out.append(f"b {c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p2[0]:.1f} {p2[1]:.1f}")
    return " ".join(out)


def drop_events(t0, t1, place, r, rnd, fade=(0, 0), elong=1.0, shape=None):
    """Реалістична водяна крапля на склі: м'яка тінь, затемнене тіло-лінза з тонким краєм,
    світла каустика внизу (крапля збирає світло) і гострий відблиск угорі."""
    if t1 - t0 < 0.02:
        return []
    o = 2.2 * r
    rx, ry = r, r * 0.92 * elong
    body = shape or smooth_blob(o, o, rx, ry, rnd, top_pull=0.35 if elong > 1.05 else 0.0)
    f = f"\\fad({fade[0]},{fade[1]})" if any(fade) else ""
    base = f"\\an7{place}\\shad0{f}"
    tiny = r < 3.2
    if tiny:
        return [
            ev(10, t0, t1, f"{{{base}\\bord0\\1c&H000000&\\1a&HC8&\\blur{max(0.6, r * 0.5):.1f}\\p1}}{ellipse_path(o + r * 0.1, o + r * 0.3, rx, ry)}{{\\p0}}"),
            ev(12, t0, t1, f"{{{base}\\bord0\\1c&HFFFFFF&\\1a&H70&\\blur0.4\\p1}}{ellipse_path(o - r * 0.3, o - r * 0.3, max(0.6, r * 0.32), max(0.5, r * 0.25))}{{\\p0}}"),
        ]
    sh = smooth_blob(o + r * 0.1, o + r * 0.32, rx * 0.98, ry * 0.95, random.Random(int(r * 1000)), var=0.04)
    return [
        # м'яка тінь під краплею
        ev(10, t0, t1, f"{{{base}\\bord0\\1c&H000000&\\1a&HC4&\\blur{max(1.2, r * 0.35):.1f}\\p1}}{sh}{{\\p0}}"),
        # тіло: ледь темніше за фон, тонкий розмитий край
        ev(11, t0, t1, f"{{{base}\\1c&H000000&\\1a&HEE&\\3c&H000000&\\3a&HD8&\\bord{max(0.6, r * 0.05):.1f}\\blur{max(0.6, r * 0.07):.1f}\\p1}}{body}{{\\p0}}"),
        # темний серп угорі всередині (заломлення)
        ev(11, t0, t1, f"{{{base}\\bord0\\1c&H000000&\\1a&HD4&\\blur{max(0.8, r * 0.22):.1f}\\p1}}{ellipse_path(o, o - ry * 0.42, rx * 0.72, ry * 0.36)}{{\\p0}}"),
        # світла каустика внизу
        ev(12, t0, t1, f"{{{base}\\bord0\\1c&HFFFFFF&\\1a&H88&\\blur{max(0.8, r * 0.2):.1f}\\p1}}{ellipse_path(o + r * 0.05, o + ry * 0.5, rx * 0.58, ry * 0.26)}{{\\p0}}"),
        # гострий відблиск і другий, слабший
        ev(13, t0, t1, f"{{{base}\\bord0\\1c&HFFFFFF&\\1a&H10&\\blur{max(0.4, r * 0.04):.1f}\\p1}}{ellipse_path(o - rx * 0.36, o - ry * 0.42, rx * 0.17, ry * 0.11)}{{\\p0}}"),
        ev(13, t0, t1, f"{{{base}\\bord0\\1c&HFFFFFF&\\1a&HA0&\\blur{max(0.4, r * 0.06):.1f}\\p1}}{ellipse_path(o + rx * 0.4, o + ry * 0.28, rx * 0.08, ry * 0.08)}{{\\p0}}"),
    ]


def drops_layer(L, rnd, W, H, intro, total):
    S = min(W, H)
    t_in = intro
    # дрібний «пил» води по всьому склу — головне, що робить скло мокрим
    for _ in range(int(W * H / 9000)):
        r = rnd.choice((1.2, 1.5, 1.8, 2.2, 2.6, 3.0)) * S / 1080
        x, y = rnd.uniform(0, W), rnd.uniform(0, H)
        L.extend(drop_events(t_in, total + 0.1, f"\\pos({x - 2.2 * r:.0f},{y - 2.2 * r:.0f})", r, rnd, fade=(600, 0)))
    # середні нерухомі краплі
    for _ in range(int(W * H / 52000)):
        r = rnd.uniform(4.5, 11) * S / 1080
        x, y = rnd.uniform(W * 0.02, W * 0.98), rnd.uniform(H * 0.02, H * 0.97)
        t0 = rnd.choice((t_in, t_in, rnd.uniform(t_in, max(t_in + 0.1, total - 1))))
        L.extend(drop_events(t0, total + 0.1, f"\\pos({x - 2.2 * r:.0f},{y - 2.2 * r:.0f})", r, rnd, fade=(500, 0)))
    # краплі, що стікають: трохи стоять, потім рівно сповзають вниз і лишають мокрий слід
    for _ in range(max(2, int(total * 0.22))):
        t = rnd.uniform(t_in, max(t_in + 0.1, total - 3))
        r = rnd.uniform(9, 16) * S / 1080
        x, y = rnd.uniform(W * 0.05, W * 0.95), rnd.uniform(H * 0.0, H * 0.4)
        o = 2.2 * r
        shape_still = smooth_blob(o, o, r, r * 0.95, rnd)
        shape_run = smooth_blob(o, o, r * 0.9, r * 1.12, rnd, top_pull=0.45)
        # спершу крапля трохи стоїть, а потім повільно й рівно стікає донизу — без зупинок
        p1 = min(total + 0.1, t + rnd.uniform(0.8, 2.0))
        L.extend(drop_events(t, p1, f"\\pos({x - o:.0f},{y - o:.0f})", r, rnd, fade=(400, 0), shape=shape_still))
        t = p1
        if t >= total:
            continue
        speed = rnd.uniform(0.035, 0.075) * H              # пікселів за секунду
        y2 = H + 3 * r
        x2 = x + rnd.uniform(-0.6, 0.6) * r
        t2 = t + (y2 - y) / speed
        t_vis = min(total + 0.1, t2)
        ms = int((t2 - t) * 1000)
        L.extend(drop_events(t, t_vis, f"\\move({x - o:.0f},{y - o:.0f},{x2 - o:.0f},{y2 - o:.0f},0,{ms})", r, rnd,
                             shape=shape_run, elong=1.12))
        # слід: відкривається рівно за краплею і повільно висихає
        tw = r * 0.5
        dry = rnd.uniform(4.0, 7.0)
        clip = f"\\clip(0,0,{W},{y:.0f})\\t(0,{ms},\\clip(0,0,{W},{y2:.0f}))"
        wet = (f"m {x - tw * 0.3:.1f} {y - r:.1f} l {x + tw * 0.3:.1f} {y - r:.1f} "
               f"l {x2 + tw / 2:.1f} {y2:.1f} l {x2 - tw / 2:.1f} {y2:.1f}")
        L.append(draw(9, t, min(total + 0.1, t2 + dry), f"{clip}\\1c&H000000&\\1a&HF0&\\bord0\\blur{max(0.8, r * 0.15):.1f}", wet))
        # дрібні крапельки, що лишаються в сліді і зникають згодом
        yy = y + r * rnd.uniform(1.5, 4)
        while yy < y2:
            f_ = (yy - y) / (y2 - y)
            tb = t + (t2 - t) * f_
            if tb >= total:
                break
            rr = r * rnd.choice((0.1, 0.14, 0.18, 0.24, 0.32))
            L.extend(drop_events(tb, min(total + 0.1, tb + rnd.uniform(3.0, 6.0)),
                                 f"\\pos({x + (x2 - x) * f_ + rnd.uniform(-1, 1) * tw * 0.3 - 2.2 * rr:.0f},{yy - 2.2 * rr:.0f})",
                                 rr, rnd, fade=(0, 2000)))
            yy += r * rnd.uniform(2.5, 7)

def ev(layer, t0, t1, text, owner=None):
    name = f"avt_motion_{owner}" if owner is not None else ""
    return f"Dialogue: {layer},{E.ass_time(t0)},{E.ass_time(t1)},Main,{name},0,0,0,,{text}"


def draw(layer, t0, t1, tags, path):
    return ev(layer, t0, t1, f"{{\\an7\\pos(0,0)\\bord0\\shad0{tags}\\p1}}{path}{{\\p0}}")


# ------------------------------------------------------------- компонування тексту
ACCENT_FONT = "Avt Accent"   # курсивний шрифт для слів-акцентів (можна вибрати свій рукописний з папки fonts)
BIG_K = 1.35             # у шаблоні «Зірка» слово, позначене великим, більше в 1,35 раза


def layout_phrase(words, st, W, H):
    """Розмір шрифту і перенесення рядків так, щоб фраза влізла в кадр."""
    texts = [(w["text"].upper() if st.get("uppercase") else w["text"]) for w in words]
    base = (W * 0.14 if H > W * 1.2 else min(W * 0.112, H * 0.15)) * float(st.get("size", 1.0))
    maxw = W * 0.84
    fm = metrics_for(st["font"])

    def lines_for(size):
        # жадібне перенесення: не більше 3 рядків
        sp = fm.width(" ", size) if fm else size * 0.25
        out, cur, cw = [], [], 0.0
        for i, t in enumerate(texts):
            w = (fm.width(t, size) if fm else len(t) * size * 0.55) * (BIG_K if words[i].get("big") or words[i].get("accent") else 1.0)
            if cur and cw + sp + w > maxw:
                out.append(cur)
                cur, cw = [], 0.0
            cw = cw + (sp if cur else 0) + w
            cur.append(i)
        if cur:
            out.append(cur)
        widest = max((sum((fm.width(texts[i], size) if fm else len(texts[i]) * size * 0.55) * (BIG_K if words[i].get("big") or words[i].get("accent") else 1.0) for i in ln)
                      + sp * (len(ln) - 1)) for ln in out)
        return out, widest

    size = base
    for _ in range(12):
        lines, widest = lines_for(size)
        if len(lines) <= 3 and widest <= maxw:
            break
        size *= 0.9
    # 3+ слова — два збалансовані рядки, як у прикладі («baby when / touch»)
    if len(lines) <= 2 and len(texts) >= 3:
        brk = E.split_lines(texts, max(4, int(sum(len(t) for t in texts) * 0.55)))
        if brk:
            cand = [list(range(brk)), list(range(brk, len(texts)))]
            sp = fm.width(" ", size) if fm else size * 0.25
            if all(sum((fm.width(texts[i], size) if fm else len(texts[i]) * size * 0.55) for i in ln) + sp * (len(ln) - 1) <= maxw
                   for ln in cand):
                lines = cand
    return texts, lines, round(size)


def prepare_phrases(phrases):
    """Єдине правило часу — те, що видно на шкалі в редакторі:
    • фраза на екрані рівно від свого початку до кінця;
    • перше слово з'являється разом із фразою (тягнеш початок фрази — тягнеш і появу тексту);
    • інші слова — коли їх співають (або коли їм задано «показати» вручну), строго одне за одним,
      але не раніше початку фрази і не пізніше ніж за 0,15 с до її кінця."""
    res = []
    for p in sorted(phrases, key=lambda p: float(p["start"])):
        words = [dict(w) for w in p["words"] if str(w.get("text", "")).strip()]
        if not words:
            continue
        a = float(p["start"])
        b = max(float(p["end"]), a + 0.3)
        res.append({**p, "start": a, "end": b, "words": words})
    for k, p in enumerate(res):
        nxt = res[k + 1]["start"] if k + 1 < len(res) else None
        p["_end"] = max(p["start"] + 0.3, min(nxt - 0.03, p["end"])) if nxt is not None else p["end"]
        prev = p["start"]
        for i, w in enumerate(p["words"]):
            if i == 0 and w.get("show") is None:
                sh = p["start"]
            else:
                sh = max(float(w["show"] if w.get("show") is not None else w["s"]), p["start"], prev if i else p["start"])
            sh = min(sh, max(p["start"], p["_end"] - 0.15))
            w["_t"] = sh
            prev = sh
    return res


# ------------------------------------------------------------- стікер звуку
def _round_rect(x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    k = r * 0.45
    return (f"m {x + r:.1f} {y:.1f} l {x + w - r:.1f} {y:.1f} b {x + w - k:.1f} {y:.1f} {x + w:.1f} {y + k:.1f} {x + w:.1f} {y + r:.1f} "
            f"l {x + w:.1f} {y + h - r:.1f} b {x + w:.1f} {y + h - k:.1f} {x + w - k:.1f} {y + h:.1f} {x + w - r:.1f} {y + h:.1f} "
            f"l {x + r:.1f} {y + h:.1f} b {x + k:.1f} {y + h:.1f} {x:.1f} {y + h - k:.1f} {x:.1f} {y + h - r:.1f} "
            f"l {x:.1f} {y + r:.1f} b {x:.1f} {y + k:.1f} {x + k:.1f} {y:.1f} {x + r:.1f} {y:.1f}")


def _note_path(s):
    """Нотка ♪ (у додатних координатах, розмір ~s)."""
    return (f"m {s * 0.62:.1f} {s * 0.05:.1f} l {s * 0.72:.1f} {s * 0.05:.1f} l {s * 0.72:.1f} {s * 0.70:.1f} "
            f"b {s * 0.72:.1f} {s * 0.86:.1f} {s * 0.56:.1f} {s * 0.98:.1f} {s * 0.38:.1f} {s * 0.98:.1f} "
            f"b {s * 0.22:.1f} {s * 0.98:.1f} {s * 0.12:.1f} {s * 0.90:.1f} {s * 0.12:.1f} {s * 0.78:.1f} "
            f"b {s * 0.12:.1f} {s * 0.62:.1f} {s * 0.30:.1f} {s * 0.54:.1f} {s * 0.46:.1f} {s * 0.56:.1f} "
            f"b {s * 0.53:.1f} {s * 0.57:.1f} {s * 0.58:.1f} {s * 0.59:.1f} {s * 0.62:.1f} {s * 0.62:.1f} l {s * 0.62:.1f} {s * 0.05:.1f} "
            f"m {s * 0.72:.1f} {s * 0.05:.1f} b {s * 0.80:.1f} {s * 0.22:.1f} {s * 0.98:.1f} {s * 0.26:.1f} {s * 0.96:.1f} {s * 0.46:.1f} "
            f"b {s * 0.90:.1f} {s * 0.34:.1f} {s * 0.82:.1f} {s * 0.30:.1f} {s * 0.72:.1f} {s * 0.30:.1f}")


def title_card(L, st, info, phrases, intro, W, H, dark, light):
    """Повна пісня: поки грає вступ, на екрані назва й виконавець. Повертає, до якого часу висить заставка."""
    title, artist = str(st.get("_title") or "").strip(), str(st.get("_artist") or "").strip()
    first = phrases[0]["start"] if phrases else 0.0
    t0 = max(0.4, float(intro or 0))
    t1 = min(first - 0.6, t0 + 6.5)
    if not title or t1 - t0 < 2.0:
        return 0.0
    lt = next((x[2] for x in info.get("bg_at") or [] if x[0] <= t0 < x[1]), False)
    c = dark if lt else light
    fam, S_ = st.get("font_big") or st["font"], min(W, H)
    fs = S_ * 0.125
    try:                                                  # довга назва — у межах кадру
        w = metrics_for(fam).width(title, fs)
        fs *= min(1.0, W * 0.84 / max(1.0, w))
    except Exception:
        fs *= min(1.0, 16 / max(1, len(title)))
    y = H * (0.47 if artist else 0.5)
    x = W / 2
    pol = info.get("polaroid")
    if pol:                                               # під знімком, а не поверх нього
        top = pol["cy"] + pol["fh"] / 2 + S_ * 0.03
        fs = min(fs, (H - top) * (0.34 if artist else 0.5))
        x, y = pol["cx"], top + fs * 0.62
    elif info.get("disc") and info.get("text_center"):    # поруч із платівкою — там, де зазвичай текст
        x, y = info["text_center"]
        room = 2 * min(x, W - x) * 0.92
        try:
            fs *= min(1.0, room / max(1.0, metrics_for(fam).width(title, fs)))
        except Exception:
            pass
    fade = "\\fad(600,500)"
    L.append(ev(31, t0, t1, f"{{\\an5\\q2\\pos({x:.0f},{y:.0f})\\fn{fam}\\fs{fs:.0f}\\bord0\\shad0\\1c{col(c)}{fade}"
                            f"\\fscx95\\fscy95\\t(0,{int((t1 - t0) * 1000)},\\fscx100\\fscy100)}}{E._esc(title, False)}"))
    if artist:
        fa = max(S_ * 0.034, fs * 0.36)
        L.append(ev(31, t0 + 0.35, t1, f"{{\\an5\\q2\\pos({x:.0f},{y + fs * 0.62 + fa * 0.9:.0f})\\fn{st['font']}\\fs{fa:.0f}"
                                       f"\\fsp{fa * 0.12:.1f}\\bord0\\shad0\\1c{col(c)}\\1a&H38&{fade}}}{E._esc(artist, False)}"))
    return t1 + 0.4


def sticker_events(L, g0, g1, center, S_, bg_at, dark, light, seed, style="eq", levels=None):
    """Плаваючий «стікер звуку»: картка з еквалайзером, що пульсує, і нотка, що гойдається.
    Колір — як у тексту на поточному фоні. Рух прив'язаний до часу ролика (не стрибає між шматками)."""
    cx, cy = center
    R = S_ * 0.085                          # половина розміру картки
    step = 0.15
    k0 = math.ceil(g0 / step)
    k1 = math.floor(g1 / step)
    if k1 - k0 < 3:
        return

    def light_at(t):
        for a_, b_, lt in bg_at:
            if a_ <= t < b_:
                return lt
        return False

    def pos(t):                             # плавне «плавання» вгору-вниз і вбік
        return (cx + S_ * 0.012 * math.sin(t * 1.3), cy + S_ * 0.022 * math.sin(t * 2.1))

    for k in range(k0, k1):
        t0, t1 = k * step, (k + 1) * step
        lt = light_at(t0)
        fg, bg = (dark, light) if lt else (light, dark)
        (x0, y0), (x1, y1) = pos(t0), pos(t1)
        ms = int(step * 1000)
        fade = ""
        if k == k0:
            fade = "\\fad(220,0)"
        elif k == k1 - 1:
            fade = "\\fad(0,140)"
        rot0, rot1 = 4 * math.sin(t0 * 1.7), 4 * math.sin(t1 * 1.7)
        mv = f"\\an7\\move({x0 - R:.1f},{y0 - R:.1f},{x1 - R:.1f},{y1 - R:.1f},0,{ms})\\org({x0:.0f},{y0:.0f})"
        rot = f"\\frz{rot0:.2f}\\t(0,{ms},\\frz{rot1:.2f})"
        lvl = levels[k] if levels and 0 <= k < len(levels) else None       # гучність музики в цю мить (0..1)
        if style == "vinyl":                       # платівка, що крутиться
            disc = ellipse_path(R, R, R, R)
            spin = f"\\an7\\move({x0 - R:.1f},{y0 - R:.1f},{x1 - R:.1f},{y1 - R:.1f},0,{ms})\\org({x0:.0f},{y0:.0f})" \
                   f"\\frz{-(t0 * 140) % 360:.1f}\\t(0,{ms},\\frz{-(t0 * 140) % 360 - step * 140:.1f})"
            L.append(ev(30, t0, t1, f"{{{spin}\\bord0\\shad0\\1c{col(fg)}{fade}\\p1}}{disc}{{\\p0}}"))
            grooves = " ".join(ellipse_path(R, R, R * f_, R * f_) for f_ in (0.86, 0.72))
            label = ellipse_path(R, R, R * 0.34, R * 0.34) + " " + ellipse_path(R + R * 0.2, R, R * 0.07, R * 0.07)
            L.append(ev(31, t0, t1, f"{{{spin}\\bord{max(1, R * 0.03):.1f}\\3c{col(bg)}\\1a&HFF&\\shad0{fade}\\p1}}{grooves}{{\\p0}}"))
            L.append(ev(32, t0, t1, f"{{{spin}\\bord0\\shad0\\1c{col(bg)}{fade}\\p1}}{label}{{\\p0}}"))
        else:
            card = _round_rect(0, 0, 2 * R, 2 * R, R * 0.42)
            L.append(ev(30, t0, t1, f"{{{mv}{rot}\\bord0\\shad0\\1c{col(fg)}{fade}\\p1}}{card}{{\\p0}}"))
            if style == "wave":                    # хвиля звуку
                amp = R * (0.18 + 0.55 * (lvl if lvl is not None else 0.6))
                pts = []
                for j in range(25):
                    xx = R * 0.22 + j * (2 * R - 2 * R * 0.22) / 24
                    ph_ = j / 24 * math.pi * 3 + t0 * 9
                    yy = R + amp * math.sin(ph_) * math.sin(j / 24 * math.pi)
                    pts.append((xx, yy))
                path = "m " + " l ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
                path += " l " + " l ".join(f"{x:.1f} {y + R * 0.09:.1f}" for x, y in reversed(pts))
                L.append(ev(31, t0, t1, f"{{{mv}{rot}\\bord0\\shad0\\1c{col(bg)}{fade}\\p1}}{path}{{\\p0}}"))
            else:                                  # еквалайзер
                bars, n_b = [], 5
                bw = R * 0.18
                gap = (2 * R - 2 * R * 0.26 - n_b * bw) / (n_b - 1)
                for j in range(n_b):
                    wob = 0.5 + 0.5 * math.sin(k * (0.9 + j * 0.37) + j * 1.3 + seed % 7)
                    if lvl is not None:            # під справжню гучність музики
                        h = R * (0.25 + 1.05 * lvl * (0.55 + 0.45 * wob))
                    else:
                        h = R * (0.35 + 0.95 * wob)
                    x = R * 0.26 + j * (bw + gap)
                    bars.append(_round_rect(x, R * 1.12 - h / 2 + R * 0.05, bw, h, bw / 2))
                L.append(ev(31, t0, t1, f"{{{mv}{rot}\\bord0\\shad0\\1c{col(bg)}{fade}\\p1}}{' '.join(bars)}{{\\p0}}"))
        # нотка, що гойдається над карткою
        ns = R * 0.9
        nx0, ny0 = x0 + R * 0.75 + S_ * 0.01 * math.sin(t0 * 2.6), y0 - R * 1.55 + S_ * 0.012 * math.cos(t0 * 2.2)
        nx1, ny1 = x1 + R * 0.75 + S_ * 0.01 * math.sin(t1 * 2.6), y1 - R * 1.55 + S_ * 0.012 * math.cos(t1 * 2.2)
        L.append(ev(30, t0, t1, f"{{\\an7\\move({nx0:.1f},{ny0:.1f},{nx1:.1f},{ny1:.1f},0,{ms})\\bord0\\shad0"
                                f"\\1c{col(fg)}\\frz{8 * math.sin(t0 * 2.4):.1f}\\t(0,{ms},\\frz{8 * math.sin(t1 * 2.4):.1f}){fade}\\p1}}"
                                f"{_note_path(ns)}{{\\p0}}"))


# ------------------------------------------------------------- кінетичні шаблони
def _wrap_balanced(words, fm, size, max_w, sx=100):
    """Ділить слова на рядки шириною не більше max_w (жадібно)."""
    lines, cur = [], []
    for w in words:
        test = " ".join(cur + [w])
        if cur and fm.width(test, size) * sx / 100 > max_w:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def _sparkle_path(R):
    """Зірочка-іскра з 4 променями (контур), у додатних координатах."""
    c, k = R, R * 0.16
    return (f"m {c:.1f} 0 b {c + k:.1f} {c - k:.1f} {c + k:.1f} {c - k:.1f} {2 * c:.1f} {c:.1f} "
            f"b {c + k:.1f} {c + k:.1f} {c + k:.1f} {c + k:.1f} {c:.1f} {2 * c:.1f} "
            f"b {c - k:.1f} {c + k:.1f} {c - k:.1f} {c + k:.1f} 0 {c:.1f} "
            f"b {c - k:.1f} {c - k:.1f} {c - k:.1f} {c - k:.1f} {c:.1f} 0")


def _heart_path(R):
    k = R / 50
    pts = [(50, 92), (10, 62), (0, 36), (15, 15), (30, 0), (50, 8), (50, 25), (50, 8), (70, 0), (85, 15), (100, 36), (90, 62), (50, 92)]
    p = [(x * k, y * k) for x, y in pts]
    return (f"m {p[0][0]:.1f} {p[0][1]:.1f} b {p[1][0]:.1f} {p[1][1]:.1f} {p[2][0]:.1f} {p[2][1]:.1f} {p[3][0]:.1f} {p[3][1]:.1f} "
            f"b {p[4][0]:.1f} {p[4][1]:.1f} {p[5][0]:.1f} {p[5][1]:.1f} {p[6][0]:.1f} {p[6][1]:.1f} "
            f"b {p[7][0]:.1f} {p[7][1]:.1f} {p[8][0]:.1f} {p[8][1]:.1f} {p[9][0]:.1f} {p[9][1]:.1f} "
            f"b {p[10][0]:.1f} {p[10][1]:.1f} {p[11][0]:.1f} {p[11][1]:.1f} {p[12][0]:.1f} {p[12][1]:.1f}")


def _flame_path(R):
    k = R / 50
    pts = [(50, 100), (20, 100), (5, 75), (15, 50), (22, 35), (30, 30), (28, 8), (45, 22), (52, 34), (54, 45),
           (60, 36), (62, 28), (64, 18), (82, 40), (96, 70), (82, 90), (74, 98), (62, 100), (50, 100)]
    p = [(x * k, y * k) for x, y in pts]
    out = f"m {p[0][0]:.1f} {p[0][1]:.1f}"
    for i in range(1, len(p) - 1, 3):
        out += f" b {p[i][0]:.1f} {p[i][1]:.1f} {p[i + 1][0]:.1f} {p[i + 1][1]:.1f} {p[i + 2][0]:.1f} {p[i + 2][1]:.1f}"
    return out


def icon_event(icon, x, y, R, t0, t1, color, layer=7):
    """Значок біля слова (з «❤️🔥⭐✨» у тексті пісні): вискакує, коли слово заспівали, і ледь погойдується."""
    path = {"heart": _heart_path, "flame": _flame_path, "star": _star5_path, "sparkle": _sparkle_path}.get(icon)
    if not path or t1 - t0 < 0.1:
        return None
    ms = int((t1 - t0) * 1000)
    return ev(layer, t0, t1, f"{{\\an5\\pos({x:.0f},{y:.0f})\\bord0\\shad0\\1c{col(color)}\\fscx0\\fscy0"
                             f"\\t(0,220,1.4,\\fscx115\\fscy115)\\t(220,380,\\fscx100\\fscy100)"
                             f"\\t(400,{max(401, ms)},\\frz-8)\\fad(0,150)\\p1}}{path(R)}{{\\p0}}")


def _round_rect(x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    k = r * 0.45
    return (f"m {x + r:.0f} {y:.0f} l {x + w - r:.0f} {y:.0f} b {x + w - k:.0f} {y:.0f} {x + w:.0f} {y + k:.0f} {x + w:.0f} {y + r:.0f} "
            f"l {x + w:.0f} {y + h - r:.0f} b {x + w:.0f} {y + h - k:.0f} {x + w - k:.0f} {y + h:.0f} {x + w - r:.0f} {y + h:.0f} "
            f"l {x + r:.0f} {y + h:.0f} b {x + k:.0f} {y + h:.0f} {x:.0f} {y + h - k:.0f} {x:.0f} {y + h - r:.0f} "
            f"l {x:.0f} {y + r:.0f} b {x:.0f} {y + k:.0f} {x + k:.0f} {y:.0f} {x + r:.0f} {y:.0f}")


def chat_phrases(L, phrases, total, W, H, st, T, dark, light):
    """«Чат»: кожна фраза — бульбашка повідомлення. Перед нею «друкує…», нові бульбашки підштовхують старі вгору.
    Рядки пісні чергуються: ліворуч (співрозмовник) і праворуч (ти)."""
    fam = st.get("font_small") or T.get("small", "Avt Round")
    fm = metrics_for(fam)
    S_ = min(W, H)
    fs = S_ * 0.058 * float(st.get("size", 1.0))
    pad, gap, maxw = fs * 0.7, fs * 0.55, W * 0.68
    y_bottom = H * (0.80 + float(st.get("y_off") or 0))
    me_bg, me_fg = mix(light, "#3a8bd8", 0.55), "#ffffff"
    you_bg, you_fg = mix(dark, light, 0.14), light
    # лінії, розмір і бік кожної бульбашки
    bubbles = []
    side_line, side = None, 0
    for k, ph in enumerate(phrases):
        texts = [str(w["text"]).strip() for w in ph["words"]]
        ln0 = next((w.get("line") for w in ph["words"] if w.get("line") is not None), k)
        if ln0 != side_line:                          # новий рядок пісні — інший бік
            side, side_line = (1 - side) if k else 0, ln0
        lines = _wrap_balanced(texts, fm, fs, maxw - 2 * pad) if fm else [texts]
        lw = max((fm.width(" ".join(l), fs) if fm else len(" ".join(l)) * fs * 0.55) for l in lines)
        bw, bh = lw + 2 * pad, len(lines) * fs * 1.22 + 2 * pad * 0.75
        bubbles.append({"k": k, "lines": lines, "w": bw, "h": bh, "side": side, "t": ph["start"], "end": ph["_end"]})
    # подія на кожен проміжок між появами бульбашок: видно до 5 останніх
    times = [b["t"] for b in bubbles] + [total]
    has_motion = any(E.phrase_motion(ph) for ph in phrases)
    for i, b in enumerate(bubbles):
        t0, t1 = times[i], max(times[i] + 0.05, times[i + 1])
        if i + 1 < len(bubbles) and bubbles[i + 1]["t"] - b["end"] > 0.9:
            # «друкує…» перед наступною бульбашкою
            nb = bubbles[i + 1]
            ty0 = max(b["end"], nb["t"] - 1.2)
            xd = W * 0.07 if nb["side"] == 0 else W * 0.93 - fs * 3.4
            L.append(ev(6, ty0, nb["t"], f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(you_bg if nb['side'] == 0 else me_bg)}\\fad(150,0)\\p1}}"
                                         f"{_round_rect(xd, y_bottom - fs * 1.6, fs * 3.4, fs * 1.6, fs * 0.8)}{{\\p0}}"))
            for d in range(3):
                L.append(ev(7, ty0, nb["t"], f"{{\\an5\\pos({xd + fs * (0.95 + d * 0.75):.0f},{y_bottom - fs * 0.8:.0f})\\bord0\\shad0"
                                             f"\\1c{col(you_fg if nb['side'] == 0 else me_fg)}\\1a&H60&"
                                             f"\\t({d * 180},{d * 180 + 300},\\1a&H00&)\\t({d * 180 + 300},{d * 180 + 600},\\1a&H60&)\\p1}}"
                                             f"m {-fs * 0.16:.0f} 0 b {-fs * 0.16:.0f} {-fs * 0.22:.0f} {fs * 0.16:.0f} {-fs * 0.22:.0f} {fs * 0.16:.0f} 0 "
                                             f"b {fs * 0.16:.0f} {fs * 0.22:.0f} {-fs * 0.16:.0f} {fs * 0.22:.0f} {-fs * 0.16:.0f} 0{{\\p0}}"))
        y = y_bottom
        for j in range(i, max(-1, i - 6), -1):
            bb = bubbles[j]
            motion = E.phrase_motion(phrases[bb["k"]])
            if j != i and "exit" in motion:
                continue
            end = min(t1, bb["end"]) if "exit" in motion else t1
            if end - t0 < .01:
                continue
            owner = bb["k"] if has_motion else None
            y -= bb["h"]
            if y < H * 0.08:
                break
            x = W * 0.07 if bb["side"] == 0 else W * 0.93 - bb["w"]
            bg_, fg_ = (you_bg, you_fg) if bb["side"] == 0 else (me_bg, me_fg)
            new = j == i
            push = bb["h"] * 0.4 if new else bubbles[i]["h"] + gap      # нова — виїжджає, старі — плавно підсуваються
            mv = f"\\move(0,{push:.0f},0,0,0,180)"
            fade = "\\fad(120,0)" if new else ""
            old = "" if j >= i - 3 else "\\1a&H70&"          # старі бульбашки бліднуть
            L.append(ev(5, t0, end, f"{{\\an7{mv}\\bord0\\shad0\\1c{col(bg_)}{fade}{old}\\p1}}"
                                   f"{_round_rect(x, y, bb['w'], bb['h'], fs * 0.7)}{{\\p0}}", owner=owner))
            ph = phrases[bb["k"]]
            words = ph["words"]
            tx, ty = x + pad, y + pad * 0.75
            parts = []
            for w in words:
                tw = int(max(0, (float(w["_t"]) - t0) * 1000))
                a = "" if not new else f"\\1a&HFF&\\t({tw},{tw + 120},\\1a&H00&)"
                parts.append(f"{{{a}}}{E._esc(str(w['text']).strip(), False)}")
            # перенесення рядків — так само, як рахували розмір
            out, n = [], 0
            for ln in bb["lines"]:
                out.append(" ".join(parts[n:n + len(ln)]))
                n += len(ln)
            place = f"\\move({tx:.0f},{ty + push:.0f},{tx:.0f},{ty:.0f},0,180)"
            L.append(ev(6, t0, end, f"{{\\an7{place}\\fn{fam}\\fs{fs:.0f}\\q2\\bord0\\shad0\\1c{col(fg_)}{old}}}" + "\\N".join(out), owner=owner))
            y -= gap


def hand_phrases(L, phrases, total, W, H, st, T, dark, light):
    """«Рукопис»: світлий папір, кожне слово «пишеться» зліва направо (відкривається маскою), курсивом."""
    fam = st.get("font_small") or T.get("small", ACCENT_FONT)
    fm = metrics_for(fam)
    st2 = {**st, "font": fam}
    cx, cy = W / 2, H / 2 + float(st.get("y_off") or 0) * H
    # зошитові лінії і поле — ледь помітні, на весь ролик
    step = min(W, H) * 0.075
    rows = " ".join(f"m 0 {y:.0f} l {W} {y:.0f} l {W} {y + 2:.0f} l 0 {y + 2:.0f}" for y in
                    [H * 0.08 + i * step for i in range(int(H * 0.88 / step))])
    L.append(ev(1, 0, total, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(mix(dark, '#7aa6d6', 0.5))}\\1a&HB0&\\p1}}{rows}{{\\p0}}"))
    mx = W * 0.1
    L.append(ev(1, 0, total, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col('#d0605a')}\\1a&H90&\\p1}}"
                             f"m {mx:.0f} 0 l {mx + 3:.0f} 0 l {mx + 3:.0f} {H} l {mx:.0f} {H}{{\\p0}}"))
    for k, ph in enumerate(phrases):
        words = ph["words"]
        texts, lines, size = layout_phrase(words, st2, W, H)
        size = round(size * 0.95)
        line_h = size * 1.15
        top = cy - line_h * len(lines) / 2 + line_h / 2
        t_end = ph["_end"]
        fade = min(260, int((t_end - ph["start"]) * 1000 / 3))
        for li, ln in enumerate(lines):
            widths = [(fm.width(texts[i], size) if fm else len(texts[i]) * size * 0.55) for i in ln]
            sp = fm.width(" ", size) if fm else size * 0.25
            lw = sum(widths) + sp * (len(ln) - 1)
            x = cx - lw / 2
            y = top + li * line_h
            for i, ww in zip(ln, widths):
                w = words[i]
                t1 = max(ph["start"], float(w["_t"]))
                dur = max(0.18, min(0.7, float(w["e"]) - float(w["s"]), len(texts[i]) * 0.07))
                ms0, ms1 = int((t1 - ph["start"]) * 1000), int((t1 - ph["start"] + dur) * 1000)
                c0 = f"{x - size * 0.2:.0f},{y - size:.0f},{x - size * 0.2:.0f},{y + size:.0f}"
                c1 = f"{x - size * 0.2:.0f},{y - size:.0f},{x + ww + size * 0.3:.0f},{y + size:.0f}"
                L.append(ev(5, ph["start"], t_end, f"{{\\an4\\pos({x:.0f},{y:.0f})\\fn{fam}\\fs{size}\\bord0\\shad0"
                                                   f"\\1c{col(light)}\\clip({c0})\\t({ms0},{ms1},\\clip({c1}))\\fad(0,{fade})}}"
                                                   f"{E._esc(texts[i], False)}"))
                # кінчик пера: крапля чорнила біжить за літерами, поки слово пишеться
                r = max(3, size * 0.045)
                L.append(ev(6, t1, t1 + dur, f"{{\\an5\\move({x:.0f},{y + size * 0.28:.0f},{x + ww:.0f},{y + size * 0.28:.0f})"
                                             f"\\bord0\\shad0\\1c{col(light)}\\p1}}"
                                             f"m {-r:.1f} 0 b {-r:.1f} {-r * 1.3:.1f} {r:.1f} {-r * 1.3:.1f} {r:.1f} 0 b {r:.1f} {r * 1.3:.1f} {-r:.1f} {r * 1.3:.1f} {-r:.1f} 0{{\\p0}}"))
                x += ww + sp


CUT_PAPERS = [("#f4efe4", "#1b1b1b"), ("#ffe14d", "#1b1b1b"), ("#ff5c8a", "#ffffff"), ("#1b1b1b", "#f4efe4"),
              ("#9fd8ff", "#1b1b1b"), ("#ffffff", "#c81d25"), ("#c81d25", "#ffffff"), ("#d9c7a3", "#1b1b1b")]
CUT_FONTS = ["Avt Cond", "Avt Lyric Serif", "Avt Swiss Black", "Avt Round", "Avt Accent", "Avt Narrow"]


def cutout_phrases(L, phrases, total, W, H, st, T, dark, light, seed=0):
    """«Вирізки»: кожне слово — окремий клаптик паперу (свій колір, шрифт, нахил), з'являється, коли звучить."""
    import random as _r
    rnd = _r.Random(seed * 7 + 3)
    fams = [f for f in CUT_FONTS if metrics_for(f)] or [T.get("small", "Avt Cond")]
    cx, cy = W / 2, H / 2 + float(st.get("y_off") or 0) * H
    for k, ph in enumerate(phrases):
        words = ph["words"]
        texts, lines, size = layout_phrase(words, {**st, "font": "Avt Cond"}, W * 0.9, H)
        size = round(size * 0.9)
        pad = size * 0.22
        line_h = size * 1.45
        top = cy - line_h * len(lines) / 2 + line_h / 2
        fade = min(220, int((ph["_end"] - ph["start"]) * 1000 / 3))
        for li, ln in enumerate(lines):
            items = []
            for i in ln:
                fam = rnd.choice(fams)
                fm = metrics_for(fam)
                sz = size * rnd.uniform(0.85, 1.12)
                tw = fm.width(texts[i], sz) if fm else len(texts[i]) * sz * 0.55
                items.append((i, fam, sz, tw))
            gap = size * 0.18
            lw = sum(tw + 2 * pad for *_, tw in items) + gap * (len(items) - 1)
            x = cx - lw / 2
            y = top + li * line_h
            for i, fam, sz, tw in items:
                w = words[i]
                paper, ink = rnd.choice(CUT_PAPERS)
                if w.get("color"):
                    ink = w["color"]
                ang = rnd.uniform(-6, 6)
                bw, bh = tw + 2 * pad, sz * 1.25
                bx, by = x + rnd.uniform(-3, 3), y + rnd.uniform(-size * 0.06, size * 0.06)
                t1 = max(ph["start"], float(w["_t"]))
                ms = int((t1 - ph["start"]) * 1000)
                pop = f"\\fscx120\\fscy120\\alpha&HFF&\\t({ms},{ms + 1},\\alpha&H00&)\\t({ms},{ms + 140},\\fscx100\\fscy100)"
                mx, my = bx + bw / 2, by
                # клаптик із нерівними краями (кути трохи «рвані»)
                j = lambda: rnd.uniform(-sz * 0.05, sz * 0.05)
                path = (f"m {-bw / 2 + j():.0f} {-bh / 2 + j():.0f} l {bw / 2 + j():.0f} {-bh / 2 + j():.0f} "
                        f"l {bw / 2 + j():.0f} {bh / 2 + j():.0f} l {-bw / 2 + j():.0f} {bh / 2 + j():.0f}")
                L.append(ev(4, ph["start"], ph["_end"], f"{{\\an7\\pos({mx + 5:.0f},{my + 7:.0f})\\bord0\\shad0\\1c&H000000&\\1a&HA0&\\blur4"
                                                       f"\\org({mx:.0f},{my:.0f})\\frz{ang:.1f}{pop.replace(chr(92) + 'alpha&H00&', chr(92) + 'alpha&HA0&')}\\fad(0,{fade})\\p1}}{path}{{\\p0}}"))
                L.append(ev(5, ph["start"], ph["_end"], f"{{\\an7\\pos({mx:.0f},{my:.0f})\\bord0\\shad0\\1c{col(paper)}"
                                                       f"\\org({mx:.0f},{my:.0f})\\frz{ang:.1f}{pop}\\fad(0,{fade})\\p1}}{path}{{\\p0}}"))
                L.append(ev(6, ph["start"], ph["_end"], f"{{\\an5\\pos({mx:.0f},{my:.0f})\\fn{fam}\\fs{sz:.0f}\\bord0\\shad0\\1c{col(ink)}"
                                                       f"\\org({mx:.0f},{my:.0f})\\frz{ang:.1f}{pop}\\fad(0,{fade})}}{E._esc(texts[i], False)}"))
                x += bw + gap


def oneword_phrases(L, phrases, total, W, H, st, T, dark, light):
    """«По слову»: на екрані лише слово, яке звучить зараз — велике, по центру, з легким стрибком."""
    fam = st.get("font_small") or T.get("small", "Avt Cond")
    fm = metrics_for(fam)
    cy = H / 2 + float(st.get("y_off") or 0) * H
    base = min(W, H) * 0.28 * float(st.get("size", 1.0))
    seq = []
    for ph in phrases:
        for w in ph["words"]:
            t = str(w["text"]).strip()
            if t:
                seq.append((max(ph["start"], float(w["_t"])), ph["_end"], w, t.upper()))
    for n, (t0, pend, w, text) in enumerate(seq):
        t1 = min(pend, seq[n + 1][0]) if n + 1 < len(seq) else pend
        if t1 - t0 < 0.04:
            continue
        sz = base * (1.25 if w.get("big") else 1.0)
        tw = fm.width(text, sz) if fm else len(text) * sz * 0.55
        if tw > W * 0.88:
            sz *= W * 0.88 / tw
        c = w.get("color") or (light if not w.get("big") else mix(light, "#ffffff", 0.3))
        L.append(ev(6, t0, t1, f"{{\\an5\\pos({W / 2:.0f},{cy:.0f})\\fn{fam}\\fs{sz:.0f}\\bord0\\shad0\\1c{col(c)}"
                               f"\\fscx82\\fscy82\\t(0,90,\\fscx108\\fscy108)\\t(90,170,\\fscx100\\fscy100)}}{E._esc(text, False)}"))


def _lum_hex(c):
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


_LUMA = {}


def _media_luma(path):
    """Середня яскравість фото/першого кадру відео (0..1)."""
    try:
        key = (str(path), Path(path).stat().st_mtime)
    except OSError:
        return 0.3
    if key not in _LUMA:
        import subprocess
        try:
            r = subprocess.run([E.FFMPEG, "-v", "error", "-i", str(path), "-frames:v", "1", "-vf", "scale=16:16,format=gray",
                                "-f", "rawvideo", "-"], capture_output=True, timeout=30,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = r.stdout
            _LUMA[key] = (sum(data) / len(data) / 255) if data else 0.3
        except Exception:
            _LUMA[key] = 0.3
    return _LUMA[key]


def subs_phrases(L, phrases, total, W, H, st, T, dark, light):
    """«Субтитри»: рядок унизу на напівпрозорій плашці, слово, що звучить, — кольором."""
    fam = st.get("font_small") or T.get("small", "Avt Round")
    fm = metrics_for(fam)
    fs = min(W, H) * 0.064 * float(st.get("size", 1.0))
    maxw = W * 0.84
    hl = st.get("accent_color") or "#ffd84d"
    yb = H * (0.86 + float(st.get("y_off") or 0))
    for ph in phrases:
        words = ph["words"]
        texts = [str(w["text"]).strip() for w in words]
        # рядки: жадібно за шириною, не більше двох
        lines, cur, cw = [], [], 0.0
        sp = fm.width(" ", fs) if fm else fs * 0.25
        wid = [(fm.width(t, fs) if fm else len(t) * fs * 0.55) for t in texts]
        for i, wv in enumerate(wid):
            if cur and cw + sp + wv > maxw:
                lines.append(cur)
                cur, cw = [], 0.0
            cw += (sp if cur else 0) + wv
            cur.append(i)
        if cur:
            lines.append(cur)
        k = 1.0
        if len(lines) > 2:
            k = 0.8
        lh = fs * k * 1.3
        bw = max(sum(wid[i] for i in ln) * k + sp * k * (len(ln) - 1) for ln in lines) + fs * 1.1
        bh = lh * len(lines) + fs * 0.6
        bx, by = W / 2 - bw / 2, yb - bh
        t0, t1 = ph["start"], ph["_end"]
        k_ph = phrases.index(ph)
        if st.get("next_line", True) and k_ph + 1 < len(phrases):
            # Н92: наступний рядок — дрібно й бліденько під плашкою, щоб знати, що далі
            nxt_t = " ".join(str(w["text"]).strip() for w in phrases[k_ph + 1]["words"])
            L.append(ev(4, t0, t1, f"{{\\an8\\pos({W / 2:.0f},{yb + fs * 0.35:.0f})\\fn{fam}\\fs{fs * 0.62:.0f}\\bord2\\3c&H000000&\\3a&H90&\\shad0"
                                   f"\\1c&HFFFFFF&\\1a&H90&\\fad(120,120)}}{E._esc(nxt_t, False)}"))
        L.append(ev(4, t0, t1, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H000000&\\1a&H70&\\fad(120,120)\\p1}}"
                               f"{_round_rect(bx, by, bw, bh, fs * 0.4)}{{\\p0}}"))
        for li, ln in enumerate(lines):
            lw = sum(wid[i] for i in ln) * k + sp * k * (len(ln) - 1)
            x = W / 2 - lw / 2
            y = by + fs * 0.3 + li * lh
            for i in ln:
                w = words[i]
                ws = max(t0, float(w["_t"]))
                nxt = next((max(t0, float(words[j]["_t"])) for j in range(i + 1, len(words))), t1)
                txt = E._esc(texts[i], False)
                c = w.get("color")
                base = f"\\an7\\pos({x:.0f},{y:.0f})\\fn{fam}\\fs{fs * k:.0f}\\bord0\\shad0"
                # уже проспівані й ще не проспівані — білі (майбутні трохи блідші), поточне — кольором
                L.append(ev(5, t0, t1, f"{{{base}\\1c{col(c or light)}\\1a&H50&\\t({int((ws - t0) * 1000)},{int((ws - t0) * 1000) + 1},\\1a&H00&)\\fad(120,120)}}{txt}"))
                if nxt - ws > 0.03:
                    L.append(ev(6, ws, nxt, f"{{{base}\\1c{col(c or hl)}}}{txt}"))
                x += (wid[i] + sp) * k


def typewriter_phrases(L, phrases, total, W, H, st, T, dark, light):
    """«Друкарська машинка»: літери друкуються по одній, курсор біжить за ними й блимає в паузах."""
    fam = st.get("font_small") or T.get("small", "Avt Narrow")
    fm = metrics_for(fam)
    st2 = {**st, "font": fam}
    cy = H / 2 + float(st.get("y_off") or 0) * H
    for ph in phrases:
        words = ph["words"]
        texts, lines, size = layout_phrase(words, st2, W * 0.9, H)
        size = round(size * 0.92)
        lh = size * 1.25
        sp = fm.width(" ", size) if fm else size * 0.3
        wid = [(fm.width(t, size) if fm else len(t) * size * 0.55) for t in texts]
        blockw = max(sum(wid[i] for i in ln) + sp * (len(ln) - 1) for ln in lines)
        x0 = W / 2 - blockw / 2
        top = cy - lh * len(lines) / 2
        t0, t1 = ph["start"], ph["_end"]
        fade = min(250, int((t1 - t0) * 1000 / 3))
        cur_end = None
        for li, ln in enumerate(lines):
            x, y = x0, top + li * lh
            for i in ln:
                w = words[i]
                ws = max(t0, float(w["_t"]))
                dur = max(0.08, min(0.6, float(w["e"]) - float(w["s"]), len(texts[i]) * 0.06))
                n = max(1, len(texts[i]))
                parts = []
                for ci, ch in enumerate(texts[i]):
                    ms = int((ws - t0 + dur * ci / n) * 1000)
                    parts.append(f"{{\\alpha&HFF&\\t({ms},{ms + 1},\\alpha&H00&)}}{E._esc(ch, False)}")
                L.append(ev(6, t0, t1, f"{{\\an7\\pos({x:.0f},{y:.0f})\\fn{fam}\\fs{size}\\bord0\\shad0\\1c{col(light)}\\fad(0,{fade})}}" + "".join(parts)))
                # курсор біжить по слову, поки воно друкується
                cw, chh = max(3, size * 0.07), size * 0.95
                L.append(ev(7, ws, ws + dur, f"{{\\an7\\move({x:.0f},{y + size * 0.1:.0f},{x + wid[i]:.0f},{y + size * 0.1:.0f})\\bord0\\shad0\\1c{col(light)}\\p1}}"
                                             f"m 0 0 l {cw:.0f} 0 l {cw:.0f} {chh:.0f} l 0 {chh:.0f}{{\\p0}}"))
                cur_end = (ws + dur, x + wid[i] + sp * 0.3, y + size * 0.1, cw, chh)
                x += wid[i] + sp
        if cur_end and t1 - cur_end[0] > 0.2:            # пауза до кінця фрази — курсор блимає
            te, cx_, cy_, cw, chh = cur_end
            blink = "".join(f"\\t({m},{m + 1},\\alpha&HFF&)\\t({m + 400},{m + 401},\\alpha&H00&)" for m in range(400, int((t1 - te) * 1000), 800))
            L.append(ev(7, te, t1, f"{{\\an7\\pos({cx_:.0f},{cy_:.0f})\\bord0\\shad0\\1c{col(light)}{blink}\\p1}}"
                                   f"m 0 0 l {cw:.0f} 0 l {cw:.0f} {chh:.0f} l 0 {chh:.0f}{{\\p0}}"))


def glitch_phrases(L, phrases, total, W, H, st, T, dark, light, seed=0):
    """«Гліч»: слово з'являється з «збоєм» — червоний і блакитний двійники смикаються, потім стають на місце."""
    import random as _r
    rnd = _r.Random(seed * 31 + 5)
    fam = st.get("font_small") or T.get("small", "Avt Swiss Black")
    fm = metrics_for(fam)
    st2 = {**st, "font": fam, "uppercase": True}
    cx, cy = W / 2, H / 2 + float(st.get("y_off") or 0) * H
    for ph in phrases:
        words = ph["words"]
        texts, lines, size = layout_phrase(words, st2, W * 0.92, H)
        texts = [t.upper() for t in texts]
        size = round(size * 1.0)
        lh = size * 1.08
        top = cy - lh * len(lines) / 2 + lh / 2
        sp = fm.width(" ", size) if fm else size * 0.25
        t0, t1 = ph["start"], ph["_end"]
        fade = min(160, int((t1 - t0) * 1000 / 3))
        for li, ln in enumerate(lines):
            wid = [(fm.width(texts[i], size) if fm else len(texts[i]) * size * 0.6) for i in ln]
            x = cx - (sum(wid) + sp * (len(ln) - 1)) / 2
            y = top + li * lh
            for i, ww in zip(ln, wid):
                w = words[i]
                ws = max(t0, float(w["_t"]))
                ms = int((ws - t0) * 1000)
                txt = E._esc(texts[i], False)
                c = w.get("color") or light
                base = f"\\an4\\fn{fam}\\fs{size}\\bord0\\shad0"
                L.append(ev(6, t0, t1, f"{{{base}\\pos({x:.0f},{y:.0f})\\1c{col(c)}\\alpha&HFF&\\t({ms + 60},{ms + 61},\\alpha&H00&)\\fad(0,{fade})}}{txt}"))
                # «збій»: кілька коротких кадрів зі зсувом двійників і самого слова
                d = size * 0.07
                bursts = [ws] + [t0 + rnd.uniform(0.3, 0.9) * (t1 - t0)] * (1 if rnd.random() < 0.35 and t1 - t0 > 1.2 else 0)
                for bt in bursts:
                    for k in range(3):
                        a_, b_ = bt + k * 0.045, bt + (k + 1) * 0.045
                        if a_ >= t1:
                            break
                        dx, dy = rnd.uniform(-1, 1) * d, rnd.uniform(-0.4, 0.4) * d
                        L.append(ev(4, a_, b_, f"{{{base}\\pos({x + dx - d:.0f},{y + dy:.0f})\\1c&H5050FF&\\1a&H30&}}{txt}"))
                        L.append(ev(4, a_, b_, f"{{{base}\\pos({x - dx + d:.0f},{y - dy:.0f})\\1c&HFFE04D&\\1a&H30&}}{txt}"))
                x += ww + sp


def space_phrases(L, phrases, total, W, H, st, T, dark, light, seed=0):
    """«Космос»: три шари зірок пливуть з різною швидкістю (паралакс), зрідка падає зоря; слова проявляються з розмиття."""
    import random as _r
    rnd = _r.Random(seed * 23 + 3)
    for layer, (n, rmax, speed, al) in enumerate(((160, 1.6, 6, "&H70&"), (70, 2.6, 14, "&H40&"), (22, 4.0, 26, "&H10&"))):
        travel = 0
        hh = H
        dots = []
        for _ in range(int(n * hh / H)):
            x, y, r = rnd.uniform(0, W), rnd.uniform(-travel, H), rnd.uniform(0.6, rmax) * W / 1080
            dots.append(f"m {x - r:.1f} {y:.1f} l {x:.1f} {y - r:.1f} l {x + r:.1f} {y:.1f} l {x:.1f} {y + r:.1f}")
        # нерухоме небо (малюється один раз — див. bake_static); «живими» роблять його мерехтливі зірки нижче
        L.append(ev(1 + layer, 0, total + 0.1, f"{{\\an7\\pos(0,0)\\bord0\\shad0"
                                               f"\\1c{col(mix(light, '#ffffff', 0.5))}\\1a{al}\\p1}}{' '.join(dots)}{{\\p0}}"))
    t = rnd.uniform(2, 6)
    while t < total - 0.6:                              # падаючі зорі
        x0, y0 = rnd.uniform(0.2, 1.0) * W, rnd.uniform(0.0, 0.4) * H
        dx, dy = -W * rnd.uniform(0.25, 0.4), H * rnd.uniform(0.12, 0.2)
        ln = W * 0.09
        ang = math.degrees(math.atan2(dy, -dx))
        L.append(ev(3, t, t + 0.6, f"{{\\an4\\move({x0:.0f},{y0:.0f},{x0 + dx:.0f},{y0 + dy:.0f})\\frz{-ang + 180:.0f}\\bord0\\shad0\\blur1.5"
                                   f"\\1c&HFFFFFF&\\fad(80,250)\\p1}}m 0 0 l {ln:.0f} -2 l {ln:.0f} 2{{\\p0}}"))
        t += rnd.uniform(4, 9)
    for _ in range(14):                                 # мерехтливі зірки: кожна то згасає, то спалахує
        x, y, r = rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(2.5, 4.5) * W / 1080
        per = rnd.uniform(1.6, 3.4)
        tags = "".join(f"\\t({int(q * per * 1000)},{int((q + 0.5) * per * 1000)},\\1a&HD0&)\\t({int((q + 0.5) * per * 1000)},{int((q + 1) * per * 1000)},\\1a&H10&)"
                       for q in range(int(min(total, 120) / per) + 1))
        L.append(ev(3, 0, total + 0.1, f"{{\\an5\\pos({x:.0f},{y:.0f})\\bord0\\shad0\\blur1\\1c&HFFFFFF&\\1a&H10&{tags}\\p1}}"
                                       f"m {-r:.1f} 0 l 0 {-r * 3:.1f} l {r:.1f} 0 l 0 {r * 3:.1f} m {-r * 3:.1f} 0 l 0 {-r:.1f} l {r * 3:.1f} 0 l 0 {r:.1f}{{\\p0}}"))
    fam = st.get("font_small") or T.get("small", "Avt Round")
    fm = metrics_for(fam)
    st2 = {**st, "font": fam}
    cy = H / 2 + float(st.get("y_off") or 0) * H
    for ph in phrases:
        words = ph["words"]
        texts, lines, size = layout_phrase(words, st2, W * 0.9, H)
        size = round(size * 0.88)
        lh = size * 1.3
        top = cy - lh * (len(lines) - 1) / 2
        sp = fm.width(" ", size) if fm else size * 0.25
        t0, t1 = ph["start"], ph["_end"]
        fade = min(400, int((t1 - t0) * 1000 / 3))
        for li, ln in enumerate(lines):
            wid = [(fm.width(texts[i], size) if fm else len(texts[i]) * size * 0.55) for i in ln]
            x = W / 2 - (sum(wid) + sp * (len(ln) - 1)) / 2
            y = top + li * lh
            for i, ww in zip(ln, wid):
                w = words[i]
                ms = int((max(t0, float(w["_t"])) - t0) * 1000)
                c = w.get("color") or light
                # повільно спливає вгору всю фразу
                L.append(ev(6, t0, t1, f"{{\\an4\\move({x:.0f},{y + size * 0.12:.0f},{x:.0f},{y - size * 0.12:.0f})\\fn{fam}\\fs{size}\\bord{size * 0.05:.1f}\\3c{col(mix(light, '#7fa8ff', 0.6))}\\3a&HB0&\\shad0\\1c{col(c)}"
                                       f"\\alpha&HFF&\\blur8\\t({ms},{ms + 380},\\alpha&H00&\\blur2.5)\\fad(0,{fade})}}{E._esc(texts[i], False)}"))
                x += ww + sp


def aqua_phrases(L, phrases, total, W, H, st, T, dark, light, seed=0):
    """«Акварель»: великі розмиті кольорові плями повільно пливуть і змінюються; слова з'являються м'яко."""
    import random as _r
    rnd = _r.Random(seed * 29 + 1)
    S_ = min(W, H)
    pal = ["#f4a6b8", "#9ad1d4", "#f7d38c", "#b8a9e3", "#a8d5a2", "#f2b391"]
    t = -6.0
    while t < total:
        life = rnd.uniform(9, 14)
        a, b = max(0.0, t), min(total + 0.1, t + life)
        if b - a > 0.2:
            R = S_ * rnd.uniform(0.18, 0.34)
            x0, y0 = rnd.uniform(-0.1, 1.1) * W, rnd.uniform(-0.05, 1.05) * H
            dx, dy = rnd.uniform(-0.12, 0.12) * W, rnd.uniform(-0.08, 0.08) * H
            k = R * 0.55
            wob = [R * rnd.uniform(0.8, 1.15) for _ in range(4)]          # нерівні краї плями
            path = (f"m {wob[0]:.0f} 0 b {wob[0] + k:.0f} 0 {2 * R:.0f} {R - k:.0f} {2 * R:.0f} {wob[1]:.0f} "
                    f"b {2 * R:.0f} {R + k:.0f} {R + k:.0f} {2 * R:.0f} {wob[2]:.0f} {2 * R:.0f} "
                    f"b {R - k:.0f} {2 * R:.0f} 0 {R + k:.0f} 0 {wob[3]:.0f} b 0 {R - k:.0f} {R - k:.0f} 0 {wob[0]:.0f} 0")
            # пляма пливе «кроками» по 0,6 с: кожне положення розмивається один раз (а не в кожному кадрі) —
            # на око рух той самий (зсув за крок — кілька пікселів), а рендер у рази швидший
            c_ = col(rnd.choice(pal))
            al = lambda tt: int(0x70 + (0xFF - 0x70) * max(0.0, 1 - min(1.0, (tt - t) / 2.5, (t + life - tt) / 2.5)))
            q = a
            while q < b - 0.01:
                q2 = min(b, q + 0.6)
                f_ = (q - t) / life
                L.append(ev(2, q, q2, f"{{\\an7\\pos({x0 - R + dx * f_:.0f},{y0 - R + dy * f_:.0f})\\bord0\\shad0\\blur{S_ * 0.05:.0f}"
                                      f"\\1c{c_}\\1a&H{al(q):02X}&\\t(0,{int((q2 - q) * 1000)},\\1a&H{al(q2):02X}&)\\p1}}{path}{{\\p0}}"))
                q = q2
        t += rnd.uniform(1.6, 2.8)
    fam = st.get("font_small") or T.get("small", "Avt Lyric Serif")
    fm = metrics_for(fam)
    st2 = {**st, "font": fam}
    cy = H / 2 + float(st.get("y_off") or 0) * H
    for ph in phrases:
        words = ph["words"]
        texts, lines, size = layout_phrase(words, st2, W * 0.88, H)
        size = round(size * 0.85)
        lh = size * 1.2
        top = cy - lh * (len(lines) - 1) / 2
        sp = fm.width(" ", size) if fm else size * 0.25
        t0, t1 = ph["start"], ph["_end"]
        fade = min(350, int((t1 - t0) * 1000 / 3))
        for li, ln in enumerate(lines):
            wid = [(fm.width(texts[i], size) if fm else len(texts[i]) * size * 0.55) for i in ln]
            x = W / 2 - (sum(wid) + sp * (len(ln) - 1)) / 2
            y = top + li * lh
            for i, ww in zip(ln, wid):
                w = words[i]
                ms = int((max(t0, float(w["_t"])) - t0) * 1000)
                L.append(ev(6, t0, t1, f"{{\\an4\\pos({x:.0f},{y:.0f})\\fn{fam}\\fs{size}\\bord0\\shad0\\1c{col(w.get('color') or light)}"
                                       f"\\alpha&HFF&\\blur4\\t({ms},{ms + 320},\\alpha&H00&\\blur0.6)\\fad(0,{fade})}}{E._esc(texts[i], False)}"))
                x += ww + sp


def stories_phrases(L, phrases, total, W, H, st, T, dark, light):
    """«Сторіз»: кожен рядок — на білій плашці з круглими краями; плашки злипаються в один блок, як у сторіз."""
    fam = st.get("font_small") or T.get("small", "Avt Round")
    fm = metrics_for(fam)
    st2 = {**st, "font": fam}
    cy = H / 2 + float(st.get("y_off") or 0) * H
    box_c = st.get("story_box") or "#ffffff"
    ink = "#141414" if _lum_hex(box_c) > 0.5 else "#ffffff"
    for ph in phrases:
        words = ph["words"]
        texts, lines, size = layout_phrase(words, st2, W * 0.8, H)
        size = round(min(size * 0.7, min(W, H) * 0.085))
        pad_x, pad_y = size * 0.42, size * 0.2
        lh = size * 1.2 + pad_y * 2 - size * 0.02
        top = cy - lh * len(lines) / 2
        sp = fm.width(" ", size) if fm else size * 0.25
        t0, t1 = ph["start"], ph["_end"]
        fade = min(200, int((t1 - t0) * 1000 / 3))
        for li, ln in enumerate(lines):
            wid = [(fm.width(texts[i], size) if fm else len(texts[i]) * size * 0.55) for i in ln]
            lw = sum(wid) + sp * (len(ln) - 1)
            bx, by = W / 2 - lw / 2 - pad_x, top + li * lh
            bw, bh = lw + 2 * pad_x, lh + 1
            ms_line = int((max(t0, float(words[ln[0]]["_t"])) - t0) * 1000)
            L.append(ev(4, t0, t1, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(box_c)}\\alpha&HFF&\\t({ms_line},{ms_line + 120},\\alpha&H00&)\\fad(0,{fade})\\p1}}"
                                   f"{_round_rect(bx, by, bw, bh, size * 0.35)}{{\\p0}}"))
            x = W / 2 - lw / 2
            for i, ww in zip(ln, wid):
                w = words[i]
                ms = int((max(t0, float(w["_t"])) - t0) * 1000)
                L.append(ev(5, t0, t1, f"{{\\an7\\pos({x:.0f},{by + pad_y:.0f})\\fn{fam}\\fs{size}\\bord0\\shad0\\1c{col(w.get('color') or ink)}"
                                       f"\\alpha&HFF&\\t({ms},{ms + 140},\\alpha&H00&)\\fad(0,{fade})}}{E._esc(texts[i], False)}"))
                x += ww + sp


def light_leaks(L, W, H, total, seed):
    """Н103: теплі світлові відблиски, як на плівці, повільно пропливають по кадру (поверх усього, ледь-ледь)."""
    import random as _r
    rnd = _r.Random(seed * 41 + 9)
    S_ = max(W, H)
    t = rnd.uniform(0, 2)
    while t < total:
        life = rnd.uniform(4, 7)
        R = S_ * rnd.uniform(0.25, 0.45)
        side = rnd.choice((-1, 1))
        x0, x1 = (W * 0.5 + side * W * 0.9), (W * 0.5 + side * W * 0.2)
        y0 = rnd.uniform(0.1, 0.9) * H
        y1 = y0 + rnd.uniform(-0.15, 0.15) * H
        c = rnd.choice(["#ff8a3d", "#ffb35c", "#ff5e62", "#ffd27a"])
        k = R * 0.55
        path = (f"m {R:.0f} 0 b {R + k:.0f} 0 {2 * R:.0f} {R - k:.0f} {2 * R:.0f} {R:.0f} b {2 * R:.0f} {R + k:.0f} {R + k:.0f} {2 * R:.0f} {R:.0f} {2 * R:.0f} "
                f"b {R - k:.0f} {2 * R:.0f} 0 {R + k:.0f} 0 {R:.0f} b 0 {R - k:.0f} {R - k:.0f} 0 {R:.0f} 0")
        a, b = t, min(total + 0.1, t + life)
        L.append(ev(20, a, b, f"{{\\an7\\move({x0 - R:.0f},{y0 - R:.0f},{x1 - R:.0f},{y1 - R:.0f})\\bord0\\shad0\\blur{S_ * 0.08:.0f}"
                              f"\\1c{col(c)}\\1a&HB8&\\fad({int(life * 350)},{int(life * 350)})\\p1}}{path}{{\\p0}}"))
        t += rnd.uniform(3, 7)


def text_band(L, W, H, total, st, dark):
    """Н95: м'яка темна смуга позаду тексту — щоб читався на будь-якому фоні."""
    cy = H / 2 + float(st.get("y_off") or 0) * H
    bh = H * 0.36
    n = 18
    for i in range(n):                                   # смуга з плавними краями: прозорість від центру до країв
        k = abs(i - (n - 1) / 2) / ((n - 1) / 2)
        a = int(0x40 + (0xFF - 0x40) * k ** 1.6)
        y = cy - bh / 2 + i * bh / n
        L.append(ev(2, 0, total + 0.1, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(dark)}\\1a&H{a:02X}&\\p1}}"
                                       f"m 0 {y:.0f} l {W} {y:.0f} l {W} {y + bh / n + 1:.0f} l 0 {y + bh / n + 1:.0f}{{\\p0}}"))


def _burst_path(rw, rh, n, rnd):
    """«Вибух» з коміксу: зірка з нерівними променями, центр у (0,0)."""
    pts = []
    for i in range(n * 2):
        a = math.pi * i / n
        k = 1.0 if i % 2 == 0 else rnd.uniform(0.68, 0.78)
        pts.append((math.cos(a) * rw * k, math.sin(a) * rh * k))
    return "m " + " l ".join(f"{x:.0f} {y:.0f}" for x, y in pts)


def comic_phrases(L, phrases, total, W, H, st, T, dark, light, seed=0):
    """«Комікс»: фон у крапочку (растр), кожне слово — у білій бульбашці з чорним контуром; останнє — у «вибуху»."""
    import random as _r
    rnd = _r.Random(seed * 17 + 11)
    # растр-крапочки на весь ролик (одна подія)
    step = min(W, H) * 0.045
    dots, y, row = [], step / 2, 0
    while y < H:
        x = step / 2 + (step / 2 if row % 2 else 0)
        while x < W:
            r = step * (0.16 + 0.1 * (y / H))
            k = r * 0.55
            dots.append(f"m {x - r:.0f} {y:.0f} b {x - r:.0f} {y - k:.0f} {x - k:.0f} {y - r:.0f} {x:.0f} {y - r:.0f} "
                        f"b {x + k:.0f} {y - r:.0f} {x + r:.0f} {y - k:.0f} {x + r:.0f} {y:.0f} "
                        f"b {x + r:.0f} {y + k:.0f} {x + k:.0f} {y + r:.0f} {x:.0f} {y + r:.0f} "
                        f"b {x - k:.0f} {y + r:.0f} {x - r:.0f} {y + k:.0f} {x - r:.0f} {y:.0f}")
            x += step
        y += step * 0.87
        row += 1
    L.append(ev(1, 0, total + 0.1, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(mix(dark, '#e8590c', 0.35))}\\1a&H60&\\p1}}{' '.join(dots)}{{\\p0}}"))
    fam = st.get("font_small") or T.get("small", "Avt Cond")
    fm = metrics_for(fam)
    st2 = {**st, "font": fam, "uppercase": True}
    cx, cy = W / 2, H / 2 + float(st.get("y_off") or 0) * H
    ol = max(4, min(W, H) * 0.007)
    for ph in phrases:
        words = ph["words"]
        texts, lines, size = layout_phrase(words, st2, W * 0.86, H)
        texts = [t.upper() for t in texts]
        size = round(size * 0.85)
        lh = size * 1.6
        top = cy - lh * (len(lines) - 1) / 2
        t0, t1 = ph["start"], ph["_end"]
        fade = min(180, int((t1 - t0) * 1000 / 3))
        last = len(words) - 1
        for li, ln in enumerate(lines):
            pad = size * 0.32
            wid = [(fm.width(texts[i], size) if fm else len(texts[i]) * size * 0.55) for i in ln]
            gap = size * 0.25
            slot = lambda i, w_: (w_ + 2 * pad) * (1.3 if (i == last or words[i].get("big")) else 1.0)
            x = cx - (sum(slot(i, w_) for i, w_ in zip(ln, wid)) + gap * (len(ln) - 1)) / 2
            y = top + li * lh
            for i, ww in zip(ln, wid):
                w = words[i]
                ms = int((max(t0, float(w["_t"])) - t0) * 1000)
                bw, bh = ww + 2 * pad, size * 1.25
                sw_ = slot(i, ww)
                mx, my = x + sw_ / 2 + rnd.uniform(-4, 4), y + rnd.uniform(-size * 0.08, size * 0.08)
                ang = rnd.uniform(-5, 5)
                boom = i == last or w.get("big")
                if boom:
                    path = _burst_path(sw_ * 0.56, bh * 0.92, 11, rnd)
                    fill = "#ffffff"
                else:
                    path = _round_rect(-bw / 2, -bh / 2, bw, bh, bh * 0.45)
                    fill = "#ffffff"
                pop = f"\\fscx40\\fscy40\\alpha&HFF&\\t({ms},{ms + 1},\\alpha&H00&)\\t({ms},{ms + 110},\\fscx112\\fscy112)\\t({ms + 110},{ms + 200},\\fscx100\\fscy100)"
                L.append(ev(4, t0, t1, f"{{\\an7\\pos({mx:.0f},{my:.0f})\\org({mx:.0f},{my:.0f})\\frz{ang:.1f}\\bord{ol:.0f}\\3c&H141414&\\shad{ol:.0f}\\4c&H141414&"
                                       f"\\1c{col(fill)}{pop}\\fad(0,{fade})\\p1}}{path}{{\\p0}}"))
                c = w.get("color") or ("#e03131" if boom else "#141414")
                L.append(ev(5, t0, t1, f"{{\\an5\\pos({mx:.0f},{my:.0f})\\org({mx:.0f},{my:.0f})\\frz{ang:.1f}\\fn{fam}\\fs{size}\\bord0\\shad0"
                                       f"\\1c{col(c)}{pop}\\fad(0,{fade})}}{E._esc(texts[i], False)}"))
                x += sw_ + gap


# Н97: настрій шаблонів — для фільтра в оформленні
TEMPLATE_MOODS = {
    "star": ["ніжне", "сумне"], "sand": ["ніжне", "ретро"], "cinema": ["ретро", "мінімал"], "disc": ["ретро", "весело"],
    "pink": ["ніжне", "весело"], "redfilm": ["енергійне", "ретро"], "neon": ["енергійне", "нічне"], "credits": ["сумне", "мінімал"],
    "chat": ["весело", "ніжне"], "hand": ["ніжне", "сумне"], "cutout": ["весело", "енергійне"], "oneword": ["енергійне", "мінімал"],
    "subs": ["мінімал"], "aqua": ["ніжне", "весело"], "stories": ["весело", "мінімал"], "typewriter": ["ретро", "сумне"], "glitch": ["енергійне", "нічне"], "polaroid": ["ніжне", "ретро"],
    "comic": ["весело", "енергійне"], "space": ["нічне", "сумне", "ніжне"], "swiss": ["мінімал", "енергійне"],
    "redroom": ["нічне", "енергійне"], "tape": ["ретро", "енергійне"], "violet": ["нічне", "ніжне"],
    "letters": ["мінімал", "сумне"], "wine": ["ретро", "енергійне"], "trail": ["мінімал", "сумне"], "loud": ["енергійне", "мінімал"], "notes": ["ніжне", "сумне"], "laptop": ["нічне", "сумне"], "minimal": ["мінімал", "ніжне"], "softlight": ["сумне", "ніжне"],
    "shards": ["енергійне", "мінімал"], "dusk": ["ніжне", "весело"], "ember": ["ретро", "енергійне"],
}

# найновіші шаблони (за роликами) — своя кнопка у фільтрі
TEMPLATE_NEW = ("redroom", "tape", "violet", "letters", "wine", "trail", "shards", "dusk", "ember", "loud", "minimal", "softlight", "notes", "laptop")


def polaroid_box(W, H):
    """Де стоїть полароїд: фото квадратне, рамка біла, знизу ширше поле."""
    S_ = min(W, H)
    ph = int(S_ * (0.62 if H > W * 1.2 else 0.5)) // 2 * 2
    b, bb = int(ph * 0.06), int(ph * 0.22)
    fw, fh = ph + 2 * b, ph + b + bb
    cy = H * (0.36 if H > W * 1.2 else 0.42)
    return {"ph": ph, "b": b, "bb": bb, "fw": fw, "fh": fh, "cx": W / 2, "cy": cy, "ang": -3.0}


def polaroid_phrases(L, phrases, total, W, H, st, T, dark, light):
    """Рядки під полароїдом — рукописом, з'являються слово за словом."""
    fam = st.get("font_small") or T.get("small", ACCENT_FONT)
    fm = metrics_for(fam)
    pb = polaroid_box(W, H)
    st2 = {**st, "font": fam}
    cy = pb["cy"] + pb["fh"] / 2 + (H - (pb["cy"] + pb["fh"] / 2)) * 0.42 + float(st.get("y_off") or 0) * H
    for ph in phrases:
        words = ph["words"]
        texts, lines, size = layout_phrase(words, st2, W * 0.85, H)
        size = round(min(size * 0.75, min(W, H) * 0.095))
        lh = size * 1.15
        top = cy - lh * (len(lines) - 1) / 2
        sp = fm.width(" ", size) if fm else size * 0.25
        t0, t1 = ph["start"], ph["_end"]
        fade = min(260, int((t1 - t0) * 1000 / 3))
        for li, ln in enumerate(lines):
            wid = [(fm.width(texts[i], size) if fm else len(texts[i]) * size * 0.5) for i in ln]
            x = W / 2 - (sum(wid) + sp * (len(ln) - 1)) / 2
            y = top + li * lh
            for i, ww in zip(ln, wid):
                w = words[i]
                ms = int((max(t0, float(w["_t"])) - t0) * 1000)
                c = w.get("color") or light
                L.append(ev(6, t0, t1, f"{{\\an4\\pos({x:.0f},{y:.0f})\\fn{fam}\\fs{size}\\bord0\\shad0\\1c{col(c)}\\frz1.5"
                                       f"\\alpha&HFF&\\t({ms},{ms + 220},\\alpha&H00&)\\fad(0,{fade})}}{E._esc(texts[i], False)}"))
                x += ww + sp


def make_polaroid_png(src, out_png, pb):
    """Фото в рамці полароїда, повернуте на кут, з прозорим тлом (для накладання FFmpeg)."""
    ph, b, bb = pb["ph"], pb["b"], pb["bb"]
    if src and Path(src).exists():
        inp = ["-i", str(src)]
        pre = f"[0:v]scale={ph}:{ph}:force_original_aspect_ratio=increase,crop={ph}:{ph},eq=saturation=0.9:contrast=1.05,"
    else:                                              # немає ні фото, ні обкладинки — м'який градієнт
        inp = ["-f", "lavfi", "-i", f"gradients=s={ph}x{ph}:c0=0x8a7bb5:c1=0xe8b4a0:x0=0:y0=0:x1={ph}:y1={ph}:d=1"]
        pre = "[0:v]"
    vf = (pre + f"format=rgba,pad={ph + 2 * b}:{ph + b + bb}:{b}:{b}:color=0xfbfaf6,"
          f"rotate={pb['ang']}*PI/180:c=none:ow=rotw({pb['ang']}*PI/180):oh=roth({pb['ang']}*PI/180)[o]")
    E.run([E.FFMPEG, "-y", "-v", "error", *inp, "-filter_complex", vf, "-map", "[o]", "-frames:v", "1", str(out_png)])


def frame_layer(L, kind, W, H, total, color):
    """Н78: рамка кадру — тонка лінія, кути або плівкова перфорація."""
    S_ = min(W, H)
    m, t = S_ * 0.04, max(2, S_ * 0.004)
    rect = lambda x, y, w, h: f"m {x:.0f} {y:.0f} l {x + w:.0f} {y:.0f} l {x + w:.0f} {y + h:.0f} l {x:.0f} {y + h:.0f} "
    if kind == "line":
        path = rect(m, m, W - 2 * m, t) + rect(m, H - m - t, W - 2 * m, t) + rect(m, m, t, H - 2 * m) + rect(W - m - t, m, t, H - 2 * m)
        L.append(ev(30, 0, total + 0.1, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(color)}\\1a&H40&\\p1}}{path}{{\\p0}}"))
    elif kind == "corners":
        a = S_ * 0.09
        t2 = t * 1.6
        path = ""
        for (x, y, sx, sy) in ((m, m, 1, 1), (W - m, m, -1, 1), (m, H - m, 1, -1), (W - m, H - m, -1, -1)):
            path += rect(min(x, x + sx * a), min(y, y + sy * t2), a, t2) + rect(min(x, x + sx * t2), min(y, y + sy * a), t2, a)
        L.append(ev(30, 0, total + 0.1, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(color)}\\1a&H20&\\p1}}{path}{{\\p0}}"))
    elif kind == "film":
        sw = S_ * 0.075
        L.append(ev(30, 0, total + 0.1, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H0A0A0A&\\p1}}{rect(0, 0, sw, H)}{rect(W - sw, 0, sw, H)}{{\\p0}}"))
        hw, hh, step = sw * 0.42, sw * 0.3, sw * 0.62
        holes = ""
        y = step * 0.3
        while y < H:
            holes += _round_rect((sw - hw) / 2, y, hw, hh, hh * 0.3) + " " + _round_rect(W - sw + (sw - hw) / 2, y, hw, hh, hh * 0.3) + " "
            y += step
        # перфорація повільно «їде», як плівка в проекторі
        L.append(ev(31, 0, total + 0.1, f"{{\\an7\\move(0,0,0,{step:.0f},0,{int(min(total, 600) * 1000)})\\bord0\\shad0\\1c&HE8E8E8&\\1a&H30&\\p1}}{holes}{{\\p0}}"))


def particles_layer(L, kind, W, H, total, seed, color="#ffffff"):
    """Н72: сніг / сердечка / іскри повільно падають через увесь ролик (позаду тексту)."""
    import random as _r
    rnd = _r.Random(seed * 13 + 7)
    S_ = min(W, H)
    every = 0.22 if kind == "snow" else (0.7 if kind == "bokeh" else 0.45)
    t = -8.0
    while t < total:
        life = rnd.uniform(6.0, 10.0)
        a, b = max(0.0, t), min(total + 0.1, t + life)
        if b - a > 0.1:
            x0 = rnd.uniform(-0.05, 1.05) * W
            drift = rnd.uniform(-0.12, 0.12) * W
            # положення в момент a і b на прямій від верху (t) до низу (t+life)
            fy = lambda tt: -0.05 * H + (tt - t) / life * 1.1 * H
            fx = lambda tt: x0 + drift * (tt - t) / life
            if kind == "bokeh":
                # Н99: боке — м'які світлі кола, що повільно спливають угору
                R = S_ * rnd.uniform(0.025, 0.07)
                k = R * 0.55
                path = (f"m {R:.1f} 0 b {R + k:.1f} 0 {2 * R:.1f} {R - k:.1f} {2 * R:.1f} {R:.1f} b {2 * R:.1f} {R + k:.1f} {R + k:.1f} {2 * R:.1f} {R:.1f} {2 * R:.1f} "
                        f"b {R - k:.1f} {2 * R:.1f} 0 {R + k:.1f} 0 {R:.1f} b 0 {R - k:.1f} {R - k:.1f} 0 {R:.1f} 0")
                c, al = rnd.choice(["#ffd6a5", "#ffadad", "#fdffb6", "#caffbf", "#9bf6ff", "#ffffff"]), rnd.choice(["&H90&", "&HA0&", "&HB0&"])
                fy = lambda tt, t=t, life=life: 1.05 * H - (tt - t) / life * 1.2 * H
            elif kind == "hearts":
                R = S_ * rnd.uniform(0.012, 0.022)
                path, c, al = _heart_path(R), rnd.choice(["#ff6b9a", "#ff4d6d", "#ffb3c6"]), rnd.choice(["&H30&", "&H60&"])
            elif kind == "sparks":
                R = S_ * rnd.uniform(0.008, 0.016)
                path, c, al = _sparkle_path(R), rnd.choice(["#fff3b0", "#ffd166", "#ffffff"]), "&H20&"
            else:
                R = S_ * rnd.uniform(0.003, 0.009)
                k = R * 0.55
                path = (f"m {R:.1f} 0 b {R + k:.1f} 0 {2 * R:.1f} {R - k:.1f} {2 * R:.1f} {R:.1f} b {2 * R:.1f} {R + k:.1f} {R + k:.1f} {2 * R:.1f} {R:.1f} {2 * R:.1f} "
                        f"b {R - k:.1f} {2 * R:.1f} 0 {R + k:.1f} 0 {R:.1f} b 0 {R - k:.1f} {R - k:.1f} 0 {R:.1f} 0")
                c, al = color, rnd.choice(["&H20&", "&H50&", "&H80&"])
            spin = f"\\frz{rnd.uniform(-30, 30):.0f}\\t(\\frz{rnd.uniform(-90, 90):.0f})" if kind not in ("snow", "bokeh") else ""
            blur = "\\blur1" if kind == "snow" else ("\\blur6" if kind == "bokeh" else "")
            L.append(ev(3, a, b, f"{{\\an7\\move({fx(a):.0f},{fy(a):.0f},{fx(b):.0f},{fy(b):.0f})\\org({fx(a):.0f},{fy(a):.0f})"
                                 f"\\bord0\\shad0{blur}\\1c{col(c)}\\1a{al}{spin}\\p1}}{path}{{\\p0}}"))
        t += every * rnd.uniform(0.6, 1.4)


def _star5_path(R):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        r = R if i % 2 == 0 else R * 0.42
        pts.append((R + r * math.cos(a), R + r * math.sin(a)))
    return "m " + " l ".join(f"{x:.1f} {y:.1f}" for x, y in pts)


def kinetic_phrases(L, info, phrases, total, W, H, st, T, dark, light, seed, intro):
    """Кінетична типографіка: кожне слово — новий «кадр»: фраза росте по слову (дрібний текст)
    або кожне слово окремо на весь екран (великий текст), фон перемикається."""
    cx, cy = W / 2, H / 2 + float(st.get("y_off") or 0) * H
    S_ = min(W, H)
    if T.get("letterbox"):                          # «Кінотитри»: чорні смуги, текст — у нижній
        bar = H * (0.13 if H > W else 0.11)
        mid = mix(dark, light, 0.1)
        L.append(ev(2, 0, total + 1, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(mid)}\\p1}}m 0 {bar:.0f} l {W} {bar:.0f} l {W} {H - bar:.0f} l 0 {H - bar:.0f}{{\\p0}}"))
        cy = H - bar / 2 + float(st.get("y_off") or 0) * H
    fs_small_fam = st.get("font_small") or T.get("small", "Avt Round")
    fs_big_fam = st.get("font_big") or T.get("big", "Avt Cond")
    fm_s, fm_b = metrics_for(fs_small_fam), metrics_for(fs_big_fam)
    sx = T.get("big_sx", 100)
    track = T.get("big_track", 0)
    upper_all = st.get("uppercase")
    k_size = float(st.get("size", 1.0))
    disc = T.get("layout") == "disc"
    switch = st.get("switch_bg", True)
    if disc:
        if W > H:
            box = (W * 0.07, W * 0.50, H * 0.45)
            info["disc"] = {"cx": W * 0.73, "cy": H * 0.44, "d": int(H * 0.52) // 2 * 2}
        else:
            box = (W * 0.08, W * 0.92, H * 0.70 + float(st.get("y_off") or 0) * H)
            info["disc"] = {"cx": W * 0.5, "cy": H * 0.33, "d": int(W * 0.64) // 2 * 2}
    # --- «кадри»: що показано з якого по який час
    screens = []
    for k, ph in enumerate(phrases):
        ws = ph["words"]
        texts = [str(w["text"]).strip() for w in ws]
        mode = st.get("layout_mode") or T.get("mode", "alt")       # «Розкладка» в оформленні перекриває шаблон
        if mode == "build" and not disc:
            mode = "small"
        emph = st.get("big_by") == "emphasis" and mode == "alt"
        if mode == "alt":
            mode = "small" if k % 2 == 0 else "big"
        durs = sorted(max(0.0, float(w["e"]) - float(w["s"])) for w in ws)
        med = durs[len(durs) // 2] if durs else 0.3
        for i, w in enumerate(ws):
            t0 = w["_t"]
            t1 = ws[i + 1]["_t"] if i + 1 < len(ws) else ph["_end"]
            if t1 - t0 < 0.03:
                continue
            m = mode
            if emph:                             # великими — слова, які тягнуть довше за інші
                d = float(w["e"]) - float(w["s"])
                m = "big" if (d >= 0.6 and d >= med * 1.6) or (len(ws) == 1 and d >= 0.45) else "small"
            if w.get("big") is True or w.get("accent"):   # позначено в редакторі вручну
                m = "big"
            elif w.get("back") and m == "big":        # підпевка ніколи не займає весь екран
                m = "build" if disc else "small"
            elif w.get("big") is False and m == "big":
                m = "build" if disc else "small"
            screens.append({"t0": t0, "t1": t1, "k": k, "i": i, "mode": m, "texts": texts, "accent": bool(w.get("accent")),
                            "held": float(w["e"]) - float(w["s"])})
    # --- фон: перемикається на кожному слові або на кожній фразі
    for n, sc in enumerate(screens):
        if not switch:
            sc["light"] = bool(T.get("light_major"))
        elif T.get("flip") == "word":
            sc["light"] = n % 2 == 1
        elif T.get("light_major"):
            sc["light"] = sc["k"] % 3 != 2
        else:
            sc["light"] = sc["k"] % 2 == 1
        sc["b1"] = screens[n + 1]["t0"] if n + 1 < len(screens) else total + 0.1
    first_light = bool(T.get("light_major")) and not intro
    if first_light and screens and screens[0]["t0"] > intro:
        info["boxes"].setdefault(light, []).append((intro, screens[0]["t0"]))
    for sc in screens:
        if sc["light"]:
            info["boxes"].setdefault(light, []).append((sc["t0"], sc["b1"]))
    cap_text = str(st.get("logo_text") or "").strip()
    cap_size = max(10, round(S_ * 0.022))
    # --- текст
    base_big = (fs_big_fam, fm_b, sx, track)
    acc_fam = st.get("font_accent") or ACCENT_FONT
    for sc in screens:
        fs_big_fam, fm_b, sx, track = base_big
        accent = bool(sc.get("accent"))
        if accent:                                   # слово-акцент: рукописним (курсивним) шрифтом
            fs_big_fam, fm_b, sx, track = acc_fam, metrics_for(acc_fam), 100, 0
        bg, fg = (light, dark) if sc["light"] else (dark, light)
        t0, t1 = sc["t0"], sc["t1"]
        rnd = random.Random(f"{seed}|{t0:.2f}|{' '.join(sc['texts'])}")
        texts = [t.upper() for t in sc["texts"]] if upper_all else sc["texts"]
        text_bottom = cy
        if sc["mode"] == "big":
            word = texts[sc["i"]].upper() if T.get("big_upper") and not accent else sc["texts"][sc["i"]] if accent else texts[sc["i"]]
            max_w = W * 0.86
            max_cap = 0.46 * min(H, W * 1.25)
            w100 = (fm_b.width(word, 100) if fm_b else len(word) * 55) * sx / 100 + track * len(word)
            size = min(100 * max_w / max(1.0, w100), max_cap / (fm_b.cap if fm_b else 0.6)) * min(1.0, k_size)
            jit = ""
            px, py = cx, cy
            if disc:                                 # у «Платівці» велике слово — під диском, а не поверх нього
                py = box[2]
                max_cap = min(max_cap, (H - info["disc"]["cy"] - info["disc"]["d"] / 2) * 0.55 if W <= H else H * 0.2)
                size = min(100 * max_w / max(1.0, w100), max_cap / (fm_b.cap if fm_b else 0.6)) * min(1.0, k_size)
            if T.get("jitter"):
                px += rnd.uniform(-0.008, 0.008) * W
                py += rnd.uniform(-0.006, 0.006) * H
                jit = f"\\frz{rnd.uniform(-1.2, 1.2):.1f}"
            wcol = (phrases[sc["k"]]["words"][sc["i"]].get("color") if sc["i"] < len(phrases[sc["k"]]["words"]) else None)
            base = (f"\\an5\\pos({px:.0f},{py:.0f})\\fn{fs_big_fam}\\fs{size:.0f}\\fscx{sx}\\fsp{track}\\bord0\\shad0"
                    f"\\1c{col(wcol or fg)}{jit}")
            if T.get("glow") and rnd.random() < 0.22 and t1 - t0 > 0.6:   # неон: вивіска зрідка «блимає»
                b0 = int(rnd.uniform(0.15, 0.5) * (t1 - t0) * 1000)
                base += f"\\t({b0},{b0 + 40},\\1a&HB0&)\\t({b0 + 90},{b0 + 120},\\1a&H00&)"
            anim = st.get("anim", "auto")
            if anim == "fade":
                pop = "\\fad(140,0)"
            elif anim == "slide":
                pop = f"\\move({px:.0f},{py + H * 0.05:.0f},{px:.0f},{py:.0f},0,170)\\fad(90,0)"
            elif anim == "blur":
                pop = "\\blur14\\t(0,180,\\blur0)"
            elif anim == "none":
                pop = ""
            else:                                    # «auto» і «pop»: легкий підскок
                pop = f"\\fscx{sx * 1.06:.1f}\\fscy106\\t(0,130,\\fscx{sx}\\fscy100)"
            if st.get("echo"):                       # відлуння: тінь-копія слова, що трохи відстає
                L.append(ev(4, t0, t1, f"{{{base}\\1a&HA8&\\move({px + W * 0.012:.0f},{py + H * 0.008:.0f},{px + W * 0.004:.0f},{py + H * 0.003:.0f},0,400)}}"
                                       f"{E._esc(word, False)}"))
            dur = t1 - t0
            # довга нота: слово, яке тягнуть, повільно «розтягується» на весь час звучання
            held = sc.get("held", 0) >= 1.0 and dur >= 1.0 and st.get("stretch", True)
            grow = f"\\t(0,{int(dur * 1000)},0.6,\\fscx{sx * 1.07:.1f}\\fscy103)" if held else ""
            if len(word) >= 5 and dur > 0.7 and not T.get("jitter"):
                half = math.ceil(len(word) / 2)
                tm = t0 + dur * 0.4
                grow2 = f"\\t(0,{int((t1 - tm) * 1000)},0.6,\\fscx{sx * 1.07:.1f}\\fscy103)" if held else ""
                L.append(ev(5, t0, tm, f"{{{base}{pop}}}{E._esc(word[:half], False)}"))
                L.append(ev(5, tm, t1, f"{{{base}{grow2}}}{E._esc(word, False)}"))
            else:
                L.append(ev(5, t0, t1, f"{{{base}{pop}{grow}}}{E._esc(word, False)}"))
            cap_h = size * (fm_b.cap if fm_b else 0.6)
            text_bottom = py + cap_h / 2
            if st.get("grunge"):
                w_px = w100 * size / 100
                bx, by, bw, bh = px - w_px / 2, py - cap_h / 2, w_px, cap_h
                holes = [blob_path(rnd.uniform(bx, bx + bw), rnd.uniform(by, by + bh), rnd.uniform(0.6, 1.9) * size / 160, rnd)
                         for _ in range(int(bw / size * 40))]
                holes += [scratch_path(rnd.uniform(bx, bx + bw), rnd.uniform(by, by + bh * 0.5), rnd.uniform(0.15, 0.45) * bh,
                                       rnd.uniform(0.5, 1.0) * size / 160, rnd) for _ in range(int(bw / size * 1.5) + 1)]
                L.append(draw(6, t0, t1, f"\\1c{col(bg)}", " ".join(holes)))
        elif sc["mode"] == "build" and disc and st.get("disc_ring"):
            # текст по колу над платівкою: літери стають уздовж дуги, слово за словом
            d = info["disc"]
            full = " ".join(t.upper() for t in texts)
            n_show = len(" ".join(t.upper() for t in texts[:sc["i"] + 1]))
            n_prev = len(" ".join(t.upper() for t in texts[:sc["i"]])) if sc["i"] else 0
            fm = fm_b or fm_s
            rs = S_ * 0.055 * k_size
            R = d["d"] / 2 * 1.1
            for _ in range(12):
                wid = [(fm.width(ch, rs) if fm else rs * 0.6) * sx / 100 + rs * 0.04 for ch in full]
                if sum(wid) / R <= math.pi * 1.5:
                    break
                rs *= 0.9
            a = -math.pi / 2 - sum(wid) / R / 2
            t_ph = max(x["t1"] for x in screens if x["k"] == sc["k"])
            for ci, (ch, wv) in enumerate(zip(full, wid)):
                mid = a + wv / 2 / R
                a += wv / R
                if ch == " " or not (n_prev <= ci < n_show):
                    continue
                x, y = d["cx"] + R * math.cos(mid), d["cy"] + R * math.sin(mid)
                rot = -math.degrees(mid + math.pi / 2)
                L.append(ev(5, t0, t_ph, f"{{\\an2\\pos({x:.1f},{y:.1f})\\frz{rot:.2f}\\fn{fs_big_fam}\\fs{rs:.0f}"
                                         f"\\fscx{sx}\\bord0\\shad0\\1c{col(fg)}\\fad(120,0)}}{E._esc(ch, False)}"))
            text_bottom = d["cy"] + d["d"] / 2
        elif sc["mode"] == "build" and disc:
            x0, x1, ycen = box
            all_w = [t.upper() for t in texts]
            size = S_ * (0.15 if W > H else 0.12) * k_size
            fm = fm_b or fm_s
            while size > S_ * 0.04:
                lines = _wrap_balanced(all_w, fm, size, x1 - x0, sx)
                if len(lines) <= 3:
                    break
                size *= 0.9
            lh = size * 0.92
            top = ycen - lh * len(lines) / 2
            shown, out, cnt = sc["i"] + 1, [], 0
            for ln in lines:
                part = ln[:max(0, shown - cnt)]
                cnt += len(ln)
                out.append(" ".join(part))
            while out and not out[-1]:
                out.pop()
            L.append(ev(5, t0, t1, f"{{\\an7\\pos({x0:.0f},{top:.0f})\\fn{fs_big_fam}\\fs{size:.0f}\\fscx{sx}\\bord0\\shad0"
                                   f"\\q2\\1c{col(fg)}}}" + "\\N".join(E._esc(o, False) for o in out)))
            text_bottom = top + lh * len(lines)
        else:                                       # дрібний текст, фраза росте по слову
            shown = texts[:sc["i"] + 1]
            all_w = texts
            size = S_ * 0.056 * k_size
            fm = fm_s
            lines_all = _wrap_balanced(all_w, fm, size, W * 0.8) if fm else [all_w]
            out, cnt = [], 0
            for ln in lines_all:
                part = ln[:max(0, len(shown) - cnt)]
                cnt += len(ln)
                if part:
                    out.append(" ".join(part))
            L.append(ev(5, t0, t1, f"{{\\an5\\pos({cx:.0f},{cy:.0f})\\fn{fs_small_fam}\\fs{size:.0f}\\bord0\\shad0"
                                   f"\\q2\\1c{col(fg)}}}" + "\\N".join(E._esc(o, False) for o in out)))
            text_bottom = cy + size * 0.6 * len(out)
        wcur = phrases[sc["k"]]["words"][sc["i"]] if sc["i"] < len(phrases[sc["k"]]["words"]) else {}
        if wcur.get("icon") and st.get("icons", True):
            e_ = icon_event(wcur["icon"], cx, (text_bottom if sc["mode"] != "big" else cy) + S_ * 0.09, S_ * 0.045, t0,
                            max(x["t1"] for x in screens if x["k"] == sc["k"]), fg, layer=8)
            if e_:
                L.append(e_)
        trt = _tr_text(phrases[sc["k"]], st)
        if trt and (sc["i"] == 0 or sc is screens[0]):    # переклад фрази — дрібно внизу, на весь час фрази
            t_ph = max(x["t1"] for x in screens if x["k"] == sc["k"])
            L.append(ev(8, t0, t_ph, f"{{\\an2\\pos({cx:.0f},{H * 0.82:.0f})\\fn{fs_small_fam}\\fs{round(S_ * 0.034 * k_size)}"
                                     f"\\i1\\q2\\bord0\\shad0\\1c{col(fg)}\\1a&H50&\\fad(200,150)}}{E._esc(trt, False)}"))
        if cap_text and T.get("caption") == "under" and sc["mode"] != "big":
            L.append(ev(7, t0, t1, f"{{\\an8\\pos({cx + (W * 0.12 if sc['mode'] == 'small' else 0):.0f},{text_bottom + cap_size * 0.8:.0f})"
                                   f"\\fn{fs_small_fam}\\fs{cap_size}\\bord0\\shad0\\1c{col(fg)}\\1a&H40&}}"
                                   f"{E._esc(cap_text, False)}"))
    # --- «…» у паузах між фразами (шаблон «Платівка»)
    if T.get("dots") and phrases and not st.get("sticker", True):
        x0, x1, ycen = box
        for k in range(len(phrases)):
            g0 = phrases[k]["_end"] + 0.15
            g1 = (phrases[k + 1]["start"] if k + 1 < len(phrases) else total) - 0.1
            if g1 - g0 < 1.2:
                continue
            light_now = next((sc["light"] for sc in reversed(screens) if sc["t0"] <= g0), False)
            fg = dark if light_now else light
            dsz = S_ * 0.03
            t, n = g0, 0
            while t < g1:
                t2 = min(g1, t + 0.33)
                dots = "".join(ellipse_path(dsz * (0.6 + j * 1.7), dsz * 0.6, dsz * 0.5, dsz * 0.5) for j in range(n % 3 + 1))
                L.append(ev(5, t, t2, f"{{\\an7\\pos({x0:.0f},{ycen - dsz:.0f})\\bord0\\shad0\\1c{col(fg)}\\p1}}{dots}{{\\p0}}"))
                t, n = t2, n + 1
    # --- прикраса внизу: зірочка (колір — як у тексту на цьому фоні)
    deco = T.get("deco")
    if deco:
        R = S_ * (0.016 if deco == "star" else 0.022)
        y = H * (0.93 if H <= W else 0.9)
        wins = []
        prev = intro
        lt = first_light
        for sc in screens:
            if sc["t0"] > prev:
                wins.append((prev, sc["t0"], lt))
            wins.append((sc["t0"], sc["b1"], sc["light"]))
            prev, lt = sc["b1"], sc["light"]
        if prev < total:
            wins.append((prev, total + 0.1, lt))
        for a_, b_, lt in wins:
            if b_ - a_ < 0.02:
                continue
            fg = dark if lt else light
            if deco == "star":
                L.append(ev(8, a_, b_, f"{{\\an7\\pos({cx - R:.0f},{y - R:.0f})\\bord0\\shad0\\1c{col(fg)}\\p1}}{_star5_path(R)}{{\\p0}}"))
            else:
                ms = int((b_ - a_) * 1000)
                z0 = (a_ * 45) % 360
                L.append(ev(8, a_, b_, f"{{\\an7\\pos({cx - R:.0f},{y - R:.0f})\\org({cx:.0f},{y:.0f})\\bord{max(1.2, R * 0.09):.1f}\\shad0"
                                       f"\\1a&HFF&\\3c{col(fg)}\\frz{-z0:.1f}\\t(0,{ms},\\frz{-(z0 + ms / 1000 * 45):.1f})\\p1}}"
                                       f"{_sparkle_path(R)}{{\\p0}}"))
            if cap_text and T.get("caption") == "deco":
                L.append(ev(8, a_, b_, f"{{\\an8\\pos({cx:.0f},{y + R * 1.6:.0f})\\fn{fs_small_fam}\\fs{cap_size}\\bord0\\shad0"
                                       f"\\1c{col(fg)}\\1a&H50&}}{E._esc(cap_text, False)}"))
    fx = {}
    for key in ("vignette", "spot", "grain"):
        if T.get(key):
            fx[key] = T[key]
    info["fx"] = fx
    bgw = []
    prev, lt = intro, first_light
    for sc in screens:
        if sc["t0"] > prev:
            bgw.append((prev, sc["t0"], lt))
        bgw.append((sc["t0"], sc["b1"], sc["light"]))
        prev, lt = sc["b1"], sc["light"]
    if prev < total:
        bgw.append((prev, total + 0.1, lt))
    info["bg_at"] = bgw
    if disc:
        info["text_center"] = ((box[0] + box[1]) / 2, box[2])

# ------------------------------------------------------------- головна функція
def write_lyric_ass(phrases, total, W, H, st, path, wm=None, seed=7, native=False):
    """native=True: суцільні фони, чорне тло заставки і мерехтіння малює сам FFmpeg (у рази швидше),
    а в ASS лишається тільки графіка. Повертає опис цих фонів для lyric_vf()."""
    st = {**LYRIC_DEFAULTS, **(st or {})}
    info = {"base": None, "boxes": {}, "intro": 0.0, "flicker": False}
    fix_fonts(st, info)
    th = THEMES.get(st["theme"], THEMES["night_sand"])
    dark, light = th["dark"], th["light"]
    if st["theme"] == "custom":                       # свої кольори
        dark, light = st.get("custom_dark") or dark, st.get("custom_light") or light
    if st.get("_cover_dark") and st.get("_cover_light"):     # Н87: кольори з обкладинки пісні
        dark, light = st["_cover_dark"], st["_cover_light"]
    _tp = TEMPLATES.get(st.get("template") or "", {})
    if _tp.get("paper"):                              # «Рукопис»: світлий папір — основний фон
        dark, light = light, dark
    if st.get("bg_media") and st.get("text_auto", True) is not False and not _tp.get("subs") and not _tp.get("stories"):
        # Н74: на дуже світлому фото світлий текст не читається — тоді текст темний (і навпаки)
        lum = min(_media_luma(x) for x in (st.get("_bg_list") or [st["bg_media"]])) * (1 - 0.9 * float(st.get("bg_dim", 0.45)))
        hi, lo = (light, dark) if _lum_hex(light) >= _lum_hex(dark) else (dark, light)
        if lum > 0.47:
            dark, light = hi, lo
        else:
            dark, light = lo, hi
    if st.get("font_big") and st.get("template", "star") == "star":
        st["font"] = st["font_big"]
    rnd = random.Random(seed)
    L = []
    phrases = prepare_phrases(phrases)

    # --- заставка
    first = phrases[0]["start"] if phrases else total
    intro = min(2.7, max(0.0, first - 0.15)) if st["intro"] else 0.0
    if intro < 0.8:
        intro = 0.0
    cx, cy = W / 2, H / 2 + float(st.get("y_off") or 0) * H     # «Висота тексту» в оформленні
    if intro:
        R = min(W, H) * 0.075
        need = math.hypot(W, H) / (R * 0.55) * 1.15 * 100       # внутрішня зірка має покрити весь кадр
        t_ms = int(intro * 1000)
        L.append(draw(20, 0, intro, f"\\1c{col('#000000')}", f"m 0 0 l {W} 0 l {W} {H} l 0 {H}"))
        for li, (scale_k, color) in enumerate(((1.0, dark), (0.80, "#000000"), (0.62, dark))):
            L.append(ev(21 + li, 0, intro + 0.05,
                        f"{{\\an5\\pos({cx:.0f},{cy:.0f})\\bord0\\shad0\\1c{col(color)}\\fscx100\\fscy100"
                        f"\\t(0,{t_ms},2.6,\\fscx{need:.0f}\\fscy{need:.0f})\\p1}}{star_path(R * scale_k)}{{\\p0}}"))

    # --- фони і текст по фразах
    switch = st["switch_bg"]
    spans = []                                        # (від, до, колір тексту) — для підпису під зіркою
    tpl = st.get("template", "star")
    T = TEMPLATES.get(tpl, TEMPLATES["star"])
    if st.get("bg_anim") == "gradient" and not st.get("bg_media"):
        # живий фон: два кольори теми повільно переливаються — фон не перемикається, текст світлий
        T = {**T, "light_major": False}
        st["switch_bg"] = switch = False
        st["grunge"] = False
        info["grad"] = (dark, mix(dark, light, 0.2), mix(dark, "#000000", 0.5))
    if st.get("bg_media"):                        # фон — твоє фото/відео: фон не перемикається, текст світлий
        T = {**T, "light_major": False}
        st["switch_bg"] = switch = False
        st["grunge"] = False                      # «дірочки кольору фону» на фото виглядали б плямами
        info["bgmedia"] = st["bg_media"]
        info["bglist"] = list(st.get("_bg_list") or [st["bg_media"]])
        info["bg_trans"] = st.get("bg_trans") or "cut"
        info["bg_dim"] = float(st.get("bg_dim", 0.45))
    if T.get("chat"):
        chat_phrases(L, phrases, total, W, H, st, T, dark, light)
    elif T.get("hand"):
        hand_phrases(L, phrases, total, W, H, st, T, dark, light)
    elif T.get("cutout"):
        cutout_phrases(L, phrases, total, W, H, st, T, dark, light, seed)
    elif T.get("oneword"):
        oneword_phrases(L, phrases, total, W, H, st, T, dark, light)
    elif T.get("subs"):
        subs_phrases(L, phrases, total, W, H, st, T, dark, light)
    elif T.get("typewriter"):
        typewriter_phrases(L, phrases, total, W, H, st, T, dark, light)
    elif T.get("glitch"):
        glitch_phrases(L, phrases, total, W, H, st, T, dark, light, seed)
    elif T.get("stories"):
        stories_phrases(L, phrases, total, W, H, st, T, dark, light)
    elif T.get("aqua"):
        aqua_phrases(L, phrases, total, W, H, st, T, dark, light, seed)
    elif T.get("space"):
        space_phrases(L, phrases, total, W, H, st, T, dark, light, seed)
    elif T.get("comic"):
        comic_phrases(L, phrases, total, W, H, st, T, dark, light, seed)
    elif T.get("polaroid"):
        polaroid_phrases(L, phrases, total, W, H, st, T, dark, light)
        info["polaroid"] = polaroid_box(W, H)
    elif T.get("mix"):
        import styles
        getattr(styles, T["mix"])(L, info, phrases, total, W, H, st, T, dark, light, seed, intro)
    elif tpl != "star":
        kinetic_phrases(L, info, phrases, total, W, H, st, T, dark, light, seed, intro)
    for k, ph in enumerate(phrases if tpl == "star" else []):
        nxt = phrases[k + 1]["start"] if k + 1 < len(phrases) else total
        is_light = (k % 2 == 1) if switch else False
        bg, fg = (light, dark) if is_light else (dark, light)
        b0 = max(ph["start"] - 0.05, intro) if k else intro
        if k == 0 and b0 > 0:                         # між заставкою і першою фразою — темний фон
            pass
        if native:
            if bg != dark:
                info["boxes"].setdefault(bg, []).append((b0, nxt + 0.05))
        else:
            L.append(draw(0, b0, nxt + 0.05, f"\\1c{col(bg)}\\fad(90,0)", f"m 0 0 l {W} 0 l {W} {H} l 0 {H}"))
        spans.append((b0, nxt, fg))
        if st["flicker"] and not native:                             # мерехтіння фону як у старої плівки
            t = b0
            while t < nxt:
                d = rnd.uniform(0.09, 0.22)
                a = rnd.randint(0xF1, 0xFC)
                tone = "#ffffff" if rnd.random() < 0.5 else "#000000"
                L.append(draw(1, t, min(nxt, t + d), f"\\1c{col(tone)}\\1a&H{a:02X}&", f"m 0 0 l {W} 0 l {W} {H} l 0 {H}"))
                t += d

        words = [w for w in ph["words"] if str(w.get("text", "")).strip()]
        texts, lines, size = layout_phrase(words, st, W, H)
        line_h = size * 1.02
        top = cy - line_h * len(lines) / 2 + line_h / 2 - H * 0.02
        # текст живе тільки поки звучать слова: після останнього слова — коротке згасання
        # текст на екрані рівно стільки, скільки триває фраза (як задано в редакторі)
        t_end = ph["_end"]
        # випадковість (потертості, підтікання) своя для кожної фрази: зміна однієї фрази
        # не перемальовує інші — тому «Оновити відео» переробляє лише змінені шматки
        rnd = random.Random(f"{seed}|{k % 2}|{ph['start']:.2f}|{' '.join(w['text'] for w in ph['words'])}")
        fade = min(220, int((t_end - ph["start"]) * 1000 / 3))
        fm = metrics_for(st["font"])
        text_parts, line_boxes = [], []
        kara_t = [float(ph["start"])]
        for li, ln in enumerate(lines):
            parts = []
            for wi in ln:
                w = words[wi]
                # слово з'являється рівно тоді, коли його заспівали — ніколи не раніше
                # слово з'являється тоді, коли його заспівали (не раніше); якщо фразу вкоротили
                # так, що слово вже не вміщається, — воно з'являється наприкінці фрази
                t1 = max(0, int(round((w["_t"] - ph["start"]) * 1000)))
                anim = st.get("anim", "auto")
                if anim == "karaoke":
                    # караоке: уся фраза видно одразу приглушеною, кожне слово заливається, поки його співають
                    gap = max(0, int(round((float(w["s"]) - kara_t[0]) * 100)))
                    dur = max(8, int(round((max(float(w["e"]), float(w["s"]) + 0.12) - float(w["s"])) * 100)))
                    kara_t[0] = float(w["s"]) + dur / 100
                    a_tag = f"\\k{gap}\\kf{dur}"
                elif anim == "fade":
                    a_tag = f"\\1a&HFF&\\t({t1},{t1 + 220},\\1a&H00&)"
                elif anim == "pop":
                    a_tag = f"\\1a&HFF&\\fscx70\\fscy70\\t({t1},{t1 + 1},\\1a&H00&)\\t({t1},{t1 + 160},\\fscx100\\fscy100)"
                elif anim == "none":
                    a_tag = f"\\1a&HFF&\\t({t1},{t1 + 1},\\1a&H00&)"
                else:
                    a_tag = f"\\1a&HFF&\\blur3\\t({t1},{t1 + 1},\\1a&H50&)\\t({t1},{t1 + 180},\\1a&H00&\\blur0.6)"
                acc = w.get("accent")
                if w.get("back") and not (w.get("big") or acc):   # підпевка — дрібніше і курсивом
                    a_tag = f"\\fs{round(size * 0.72)}\\i1" + a_tag
                held = float(w["e"]) - float(w["s"])
                if held >= 1.0 and st.get("stretch", True):        # довга нота — слово ледь розтягується, поки звучить
                    a_tag += f"\\t({t1},{t1 + int(held * 1000)},0.6,\\fscx106)"
                if w.get("big") or acc:          # слово-акцент: більше за інші
                    a_tag = f"\\fs{round(size * BIG_K)}" + a_tag
                if acc:
                    a_tag = f"\\fn{st.get('font_accent') or ACCENT_FONT}" + a_tag
                if w.get("color"):                   # слово своїм кольором (з редактора)
                    a_tag = f"\\1c{col(w['color'])}" + a_tag
                txt = w["text"].strip() if acc else texts[wi]
                parts.append(f"{{{a_tag}}}"
                             f"{E._esc(txt, False)}" + (f"{{\\fs{size}\\fn{st['font']}}}" if (w.get("big") or acc) else "")
                             + (f"{{\\1c{col(fg)}}}" if w.get("color") else "")
                             + (f"{{\\fs{size}\\i0}}" if w.get("back") and not (w.get("big") or acc) else "")
                             + ("{\\fscx100}" if held >= 1.0 and st.get("stretch", True) else ""))
                if w.get("hide") is not None and st.get("anim") != "karaoke":
                    t2 = int((w["hide"] - ph["start"]) * 1000)
                    parts[-1] = parts[-1].replace("}", f"\\t({max(t1 + 350, t2 - 150)},{max(t1 + 351, t2)},\\1a&HFF&)}}", 1)
            text_parts.append(" ".join(parts))
            lw = (sum(fm.width(texts[i], size) for i in ln) + fm.width(" ", size) * (len(ln) - 1)) if fm \
                else sum(len(texts[i]) for i in ln) * size * 0.55
            line_boxes.append((cx - lw / 2, top + li * line_h - size * 0.36, lw, size * 0.72))
            if st.get("icons", True):                   # значки біля слів (❤️🔥⭐✨ у тексті)
                ic = [words[wi] for wi in ln if words[wi].get("icon")]
                step = size * 0.72
                x0, y0 = cx + lw / 2 + size * 0.45, top + li * line_h - H * 0.02
                if x0 + step * len(ic) > W * 0.96:       # праворуч не влазить — ставимо над кінцем рядка
                    x0, y0 = cx + lw / 2 - step * len(ic) + size * 0.3, y0 - size * 0.8
                for n_, w in enumerate(ic):
                    e_ = icon_event(w["icon"], x0 + n_ * step, y0, size * 0.32, max(ph["start"], float(w["_t"])), t_end, fg)
                    if e_:
                        L.append(e_)
        trt = _tr_text(ph, st)
        if trt:                                      # переклад — дрібно під рядками
            L.append(ev(6, ph["start"], t_end, f"{{\\an8\\pos({cx:.0f},{top + line_h * (len(lines) - 0.5) + size * 0.25 - H * 0.02:.0f})"
                                              f"\\fn{st['font']}\\fs{round(size * 0.42)}\\i1\\q2\\bord0\\shad0\\1c{col(fg)}\\1a&H55&"
                                              f"\\fad(250,{fade})}}{E._esc(trt, False)}"))
        L.append(ev(5, ph["start"], t_end,
                    f"{{\\an5\\pos({cx:.0f},{cy - H * 0.02:.0f})\\fn{st['font']}\\fs{size}\\fsp0\\b0\\q2"
                    f"\\bord0\\shad0\\1c{col(fg)}"
                    + (f"\\2c{col(mix(fg, bg, 0.62))}" if st.get("anim") == "karaoke" else "")
                    + f"\\fad(0,{fade})}}" + "\\N".join(text_parts)))

        # --- «потертий друк»: дірочки кольору фону на літерах, подряпини, підтікання
        if st["grunge"]:
            holes, drips, dust = [], [], []
            for (x, y, w_, h_) in line_boxes:
                for _ in range(int(w_ / size * 14)):
                    holes.append(blob_path(rnd.uniform(x, x + w_), rnd.uniform(y, y + h_), rnd.uniform(1.4, 3.6) * size / 120, rnd))
                for _ in range(int(w_ / size * 2.5) + 1):
                    holes.append(blob_path(rnd.uniform(x, x + w_), rnd.uniform(y, y + h_), rnd.uniform(3.5, 8) * size / 120, rnd, 9))
                for _ in range(int(w_ / size * 1.1) + 1):
                    sx, sy = rnd.uniform(x, x + w_), rnd.uniform(y - h_ * 0.4, y + h_ * 0.3)
                    holes.append(scratch_path(sx, sy, rnd.uniform(0.4, 1.1) * h_, rnd.uniform(1.4, 2.6) * size / 120, rnd))
                for _ in range(rnd.randint(1, 3)):
                    sx = rnd.uniform(x + w_ * 0.05, x + w_ * 0.95)
                    drips.append(scratch_path(sx, y + h_ * 0.95, rnd.uniform(0.25, 0.7) * size, rnd.uniform(1.6, 3.0) * size / 120, rnd))
                    drips.append(ellipse_path(sx + 1, y + h_ * 0.95 + rnd.uniform(0.25, 0.7) * size, 2.2 * size / 120, 3.0 * size / 120))
            for _ in range(rnd.randint(4, 9)):
                dust.append(blob_path(rnd.uniform(W * 0.1, W * 0.9), rnd.uniform(H * 0.15, H * 0.85), rnd.uniform(1.5, 4) * size / 120, rnd))
            L.append(draw(6, ph["start"], t_end, f"\\1c{col(bg)}\\fad(0,{fade})", " ".join(holes)))
            L.append(draw(6, ph["start"] + 0.25, t_end, f"\\1c{col(fg)}\\1a&H30&\\fad(300,{fade})", " ".join(drips + dust)))

    if tpl == "star":
        info["bg_at"] = [(a_, b_, fgc == dark) for a_, b_, fgc in spans]

    # --- переходи між фонами: спалах або затемнення в момент зміни фону
    tr = st.get("trans", "cut")
    if tr in ("flash", "dip") and info.get("bg_at"):
        prev = None
        for a_, b_, lt in info["bg_at"]:
            if prev is not None and lt != prev and a_ > 0.2:
                c_ = "#FFFFFF" if tr == "flash" else "#000000"
                L.append(draw(19, a_ - 0.02, a_ + 0.2, f"\\1c{col(c_)}\\1a&H70&\\t(0,200,\\1a&HFF&)",
                              f"m 0 0 l {W} 0 l {W} {H} l 0 {H}"))
            prev = lt

    # --- стікер звуку: у програшах (де ніхто не співає) замість тексту плаває значок музики
    end_at = total - 2.4 if st.get("endcard") and total > 4 and (st.get("_title") or st.get("_artist")) else total
    card = title_card(L, st, info, phrases, intro, W, H, dark, light) if st.get("_full") else 0.0
    if (st.get("sticker", True) or st.get("_full")) and phrases:
        gaps = [(max(intro, card), phrases[0]["start"])]
        gaps += [(phrases[k]["_end"], phrases[k + 1]["start"]) for k in range(len(phrases) - 1)]
        gaps.append((phrases[-1]["_end"], end_at))
        if not st.get("sticker", True):                   # у шаблоні стікера немає: на повній пісні — лише в довгих програшах
            if info.get("polaroid"):                      # там і так є на що дивитись, а значок ліг би просто на фото
                gaps = []
            elif T.get("chat"):                           # повідомлення лишаються на екрані — значок лише у вступі
                gaps = gaps[:1]
            gaps = [(a_ + 0.8, b_ - 0.8) for a_, b_ in gaps if b_ - a_ >= 6]
        tc = info.get("text_center") or (cx, cy)
        for g0, g1 in gaps:
            if g1 - g0 >= 1.0:
                sticker_events(L, g0 + 0.08, g1 - 0.08, tc, min(W, H), info.get("bg_at") or [], dark, light, seed,
                               st.get("sticker_style", "eq"), st.get("_levels"))

    # --- смужка прогресу пісні внизу кадру
    if st.get("progress"):
        bh = max(3, round(min(W, H) * 0.006))
        L.append(ev(40, 0, total + 0.1, f"{{\\an7\\pos(0,{H - bh})\\bord0\\shad0\\1c&H000000&\\1a&HD0&\\p1}}"
                                         f"m 0 0 l {W} 0 l {W} {bh} l 0 {bh}{{\\p0}}"))
        L.append(ev(41, 0, total + 0.1, f"{{\\an7\\pos(0,{H - bh})\\bord0\\shad0\\1c&H9A9A9A&\\1a&H10&\\fscx0"
                                         f"\\t(0,{int(total * 1000)},\\fscx100)\\p1}}m 0 0 l {W} 0 l {W} {bh} l 0 {bh}{{\\p0}}"))

    # --- краплі води
    if st["drops"]:
        drops_layer(L, random.Random(seed + 101), W, H, 0.0, total)      # під чорним тлом заставки їх не видно

    # --- зірка-логотип, що обертається
    if st["logo"]:
        lr = min(W, H) * 0.032
        lx, ly = W / 2, H * 0.89
        spd = max(0.0, float(st.get("logo_speed", 5)))
        step = 8.0 / spd if spd > 0 else 4.0               # секунд на один оберт
        t0_logo = intro + (0.25 if intro else 0.0)          # фігура з'являється лише після заставки
        # оберти прив'язані до сітки часу (0, step, 2·step…), а не до кінця заставки —
        # тоді зміна початку відео не зсуває обертання в усьому ролику
        k = int(t0_logo // step)
        while k * step < total:
            g0, g1 = k * step, min(total + 0.1, (k + 1) * step)
            t, t1 = max(g0, t0_logo), g1
            k += 1
            if t1 - t < 0.02:
                continue
            ms = int((t1 - t) * 1000)
            ph0 = (t - g0) / step                              # уже пройдена частина оберту
            fin = "\\fad(450,0)" if abs(t - t0_logo) < 1e-6 and t0_logo > 0 else ""
            spin = f"\\t(0,{ms},\\fry360)" if spd > 0 else ""
            ring_spin = f"\\t(0,{ms},\\frz380)" if spd > 0 else ""
            a0 = 360 * ph0 if spd > 0 else 0
            rot = f"\\an5\\pos({lx:.0f},{ly:.0f})\\org({lx:.0f},{ly:.0f})\\bord0\\shad0\\fry{a0:.1f}{spin}{fin}"
            L.append(ev(14, t, t1, f"{{{rot}\\1c{col('#22315e')}\\p1}}{star_path(lr)}{{\\p0}}"))
            L.append(ev(15, t, t1, f"{{{rot}\\1c{col('#a9bbe0')}\\1a&H20&\\p1}}{star_path(lr * 0.62)}{{\\p0}}"))
            L.append(ev(16, t, t1, f"{{{rot}\\1c{col('#ffffff')}\\1a&H50&\\blur0.5\\p1}}{star_path(lr * 0.3)}{{\\p0}}"))
            # орбіта-кільце навколо зірки
            L.append(ev(17, t, t1, f"{{\\an5\\pos({lx:.0f},{ly:.0f})\\org({lx:.0f},{ly:.0f})\\1a&HFF&\\3c&HF0F0F0&\\3a&H40&"
                                   f"\\bord{max(1.5, lr * 0.07):.1f}\\shad0\\frx65\\frz{20 + a0:.1f}{ring_spin}{fin}\\p1}}"
                                   f"{ellipse_path(lr * 1.25, lr * 1.25, lr * 1.25, lr * 1.25)}{{\\p0}}"))

    # --- підпис під зіркою (з налаштувань оформлення)
    cap = str(st.get("logo_text") or "").strip()
    if cap and tpl == "star":
        t0c = intro + (0.25 if intro else 0.0)
        csz = max(10, round(min(W, H) * 0.03))
        cy_ = H * 0.89 + min(W, H) * 0.032 * 1.9 + csz * 0.6 if st["logo"] else H * 0.94
        for i_, (a_, b_, fgc) in enumerate(spans or [(0, total, light)]):
            a_, b_ = max(a_, t0c), (total + 1 if i_ == len(spans) - 1 else b_)
            if b_ <= a_:
                continue
            fi = "\\fad(450,0)" if abs(a_ - t0c) < 1e-6 else ""
            L.append(ev(18, a_, b_, f"{{\\an5\\pos({W / 2:.0f},{cy_:.0f})\\fn{st['font']}\\fs{csz}\\fsp{csz * 0.08:.1f}"
                                    f"\\bord0\\shad0\\1c{col(fgc)}\\1a&H60&{fi}}}{E._esc(cap, False)}"))
    # --- фінальна заставка: останні 2,4 с — назва пісні, виконавець і твій нік
    if st.get("endcard") and total > 4 and (st.get("_title") or st.get("_artist")):
        t0 = total - 2.4
        fs_t = round(min(W, H) * 0.085)
        fs_a = round(fs_t * 0.5)
        nick = ((wm or {}).get("wm_text") or "").strip()
        box = f"m 0 0 l {W} 0 l {W} {H} l 0 {H}"
        L.append(ev(30, t0, total + 0.1, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(dark)}\\1a&HFF&"
                                          f"\\t(0,450,\\1a&H18&)\\p1}}{box}{{\\p0}}"))
        y = H * 0.45
        title = E._esc(str(st.get("_title") or "").strip(), False)
        L.append(ev(31, t0 + 0.2, total + 0.1, f"{{\\an5\\pos({W // 2},{y:.0f})\\fn{st.get('font_big') or st['font']}\\fs{fs_t}"
                                                f"\\q0\\bord0\\shad0\\1c{col(light)}\\fad(300,0)\\fscx92\\fscy92\\t(0,500,\\fscx100\\fscy100)}}{title}"))
        if st.get("_artist"):
            L.append(ev(31, t0 + 0.45, total + 0.1, f"{{\\an5\\pos({W // 2},{y + fs_t * 1.05:.0f})\\fn{st['font']}\\fs{fs_a}"
                                                     f"\\bord0\\shad0\\1c{col(light)}\\1a&H40&\\fad(300,0)}}"
                                                     f"{E._esc(str(st['_artist']).strip(), False)}"))
        if nick:
            L.append(ev(31, t0 + 0.7, total + 0.1, f"{{\\an5\\pos({W // 2},{H * 0.8:.0f})\\fn{st['font']}\\fs{round(fs_a * 0.8)}"
                                                    f"\\fsp{fs_a * 0.1:.1f}\\bord0\\shad0\\1c{col(light)}\\1a&H70&\\fad(300,0)}}{E._esc(nick, False)}"))
    # --- водяний знак з основного стилю — лише якщо підпису під зіркою немає
    if not cap and wm and wm.get("wm_on") and (wm.get("wm_text") or "").strip():
        size = max(8, round(min(W, H) * 0.028 * float(wm.get("wm_size", 1.0))))
        a = f"{round(255 * (1 - max(0.05, min(1.0, float(wm.get('wm_opacity', 0.5)))))):02X}"
        L.append(ev(18, 0, total + 1, f"{{\\an2\\pos({W // 2},{round(H - H * 0.035)})\\fn{st['font']}\\fs{size}"
                                      f"\\fsp{size * 0.12:.1f}\\bord0\\shad0\\1c&HFFFFFF&\\1a&H{a}&\\3c&H000000&"
                                      f"\\bord{max(1, size // 14)}\\3a&HC0&}}{E._esc(wm['wm_text'].strip(), False)}"))

    head = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2",
            "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
            "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: Main,{st['font']},60,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1",
            "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    # --- хвиля звуку внизу кадру на весь ролик (під справжню гучність музики)
    lv = st.get("_levels") or []
    if st.get("wave_bar") and lv:
        nb, bw = 36, W * 0.9 / 36
        hmax = H * 0.07
        for j, v in enumerate(lv):
            t0_, t1_ = j * 0.15, min(total, (j + 1) * 0.15)
            if t0_ >= total:
                break
            path_ = []
            for b_ in range(nb):
                k_ = 0.35 + 0.65 * abs(math.sin(b_ * 1.7 + j * 0.9)) * (1 - abs(b_ - nb / 2) / nb)
                h_ = max(3.0, hmax * float(v) * k_)
                x_ = W * 0.05 + b_ * bw
                path_.append(f"m {x_:.0f} {H * 0.975:.0f} l {x_ + bw * 0.6:.0f} {H * 0.975:.0f} l {x_ + bw * 0.6:.0f} {H * 0.975 - h_:.0f} l {x_:.0f} {H * 0.975 - h_:.0f}")
            L.append(ev(3, t0_, t1_, f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{col(light)}\\1a&H70&\\p1}}{' '.join(path_)}{{\\p0}}"))
    # --- VHS: «PLAY» і дата в кутку
    if st.get("vhs"):
        fsv = round(min(W, H) * 0.038)
        L.append(ev(31, 0, total + 1, f"{{\\an7\\pos({W * 0.06:.0f},{H * 0.05:.0f})\\fnConsolas\\fs{fsv}\\bord1\\3c&H000000&\\shad0"
                                      f"\\1c&HFFFFFF&}}▶ PLAY\\N{time.strftime('%d.%m.%Y')}"))
    if st.get("particles") in ("snow", "hearts", "sparks", "bokeh"):
        particles_layer(L, st["particles"], W, H, total, seed, color=mix(light, "#ffffff", 0.5))
    if st.get("text_band"):
        text_band(L, W, H, total, st, dark)
    if st.get("light_leak"):
        light_leaks(L, W, H, total, seed)
    if st.get("frame") in ("line", "corners", "film"):
        lw = sorted(info["boxes"].get(light) or []) if st["frame"] != "film" else []
        F = []
        frame_layer(F, st["frame"], W, H, total, light)
        if not lw:
            L += F
        else:                                              # на світлому фоні рамка темна — інакше її не видно
            t0, cuts_ = 0.0, []
            for a_, b_ in lw:
                cuts_ += [(t0, a_, light), (max(t0, a_), b_, dark)]
                t0 = max(t0, b_)
            cuts_.append((t0, total + 0.1, light))
            for a_, b_, c_ in cuts_:
                if b_ - a_ > 0.02:
                    for line in F:
                        q = line.split(",", 3)
                        L.append(",".join([q[0].split(":", 1)[0] + ": 30", E.ass_time(a_), E.ass_time(b_), q[3]]).replace("\\1c" + col(light), "\\1c" + col(c_)))
    gt = [c.strip() for c in str(st.get("grad_text") or "").split(",") if c.strip().startswith("#") and len(c.strip()) == 7]
    if len(gt) == 2:
        # Н79: колір тексту плавно переходить зліва направо (за положенням слова в кадрі)
        import re as _rg
        out_g = []
        for line in L:
            if (line.startswith("Dialogue: 5,") or line.startswith("Dialogue: 6,")) and "\\p1" not in line and "\\1c" in line:
                m_ = _rg.search(r"\\(?:pos|move)\(([-\d.]+),([-\d.]+)", line)
                if m_:
                    # по горизонталі (слова) і трохи по вертикалі (рядки), щоб і центровані рядки відрізнялись
                    k_ = max(0.0, min(1.0, float(m_.group(1)) / W * 0.6 + (float(m_.group(2)) / H - 0.36) / 0.22 * 0.4))
                    line = _rg.sub(r"\\1c&H[0-9A-Fa-f]+&", lambda _m: "\\1c" + col(mix(gt[0], gt[1], k_)), line)
                    # фраза одним рядком подій (слова — окремі блоки {…}) — градієнт від слова до слова
                    hb = line.find("}") + 1
                    nb = line.count("{", hb)
                    if nb >= 2:
                        parts_, j_ = [line[:hb]], 0
                        for seg in line[hb:].split("{")[1:]:
                            parts_.append("{\\1c" + col(mix(gt[0], gt[1], j_ / (nb - 1))) + seg)
                            j_ += 1
                        line = "".join(parts_) if line[hb:].startswith("{") else line
            out_g.append(line)
        L[:] = out_g
    if tpl != "star" and st.get("anim") in ("fade", "pop", "slide", "blur") and not (
            T.get("typewriter") or T.get("hand") or T.get("mix") in ("letters_phrases", "softlight_phrases", "laptop_phrases", "trail_phrases")):
        word_entrance(L, st["anim"], phrases, H)
    beats = st.get("_beats") or []
    if st.get("beat_text") and beats:
        # Н73: текст «дихає» на сильних долях — легке збільшення і назад
        out_b = []
        for line in L:
            if (line.startswith("Dialogue: 5,") or line.startswith("Dialogue: 6,")) and "\\p1" not in line and "\\fsc" not in line \
                    and "\\move" not in line and "\\frz" not in line:
                a_, b_ = _event_span(line)
                bs = [x for x in beats if a_ + 0.05 < x < b_ - 0.1][:40]
                if bs:
                    i_ = line.index("{") + 1
                    tg = "".join(f"\\t({int((x - a_) * 1000)},{int((x - a_) * 1000) + 60},\\fscx106\\fscy106)"
                                 f"\\t({int((x - a_) * 1000) + 60},{int((x - a_) * 1000) + 230},\\fscx100\\fscy100)" for x in bs)
                    line = line[:i_] + tg + line[i_:]
            out_b.append(line)
        L[:] = out_b
    # --- обведення / тінь тексту і неонове сяйво (для текстових шарів)
    import re as _re
    glow = T.get("glow")
    ol = float(st.get("outline") or 0)
    if glow or ol > 0:
        k = W / 1080
        out_ = []
        for line in L:
            if (line.startswith("Dialogue: 5,") or line.startswith("Dialogue: 6,")) and "\\p1" not in line and "\\bord0\\shad0" in line:
                m_ = _re.search(r"\\1c(&H[0-9A-Fa-f]+&)", line)
                if glow and m_:
                    line = line.replace("\\bord0\\shad0", f"\\bord{6 * k:.1f}\\shad0\\3c{m_.group(1)}\\3a&H50&\\blur{9 * k:.1f}", 1)
                elif ol > 0:
                    line = line.replace("\\bord0\\shad0", f"\\bord{ol * 5 * k:.1f}\\shad{ol * 4 * k:.1f}\\3c{col(dark)}\\4c&H000000&\\4a&H60&", 1)
            out_.append(line)
        L[:] = out_
    phrase_transitions(L, phrases)
    Path(path).write_text("\n".join(head + L) + "\n", encoding="utf-8")
    info.update(base=dark, intro=intro, flicker=bool(st["flicker"]), head=head, events=L, vhs=bool(st.get("vhs")),
                kenburns=st.get("kenburns", True) is not False, grade=st.get("grade") or "",
                logo_img=st.get("logo_img") or "", logo_pos=st.get("logo_pos") or "br",
                logo_op=float(st.get("logo_op") if st.get("logo_op") is not None else 0.85),
                logo_size=float(st.get("logo_size") or 0.2))
    return info


def _hex(c):
    return "0x" + c.lstrip("#")


def phrase_transitions(events, phrases):
    """Shared by native render, still frame, live libass and chunk cache.
    Template-generated word events use the absolute phrase window. Only
    textual layers are affected; background, logo and stickers stay intact.
    Chat/history events explicitly identify their owning phrase."""
    from bisect import bisect_right
    motions = [E.phrase_motion(p) for p in phrases]
    if not any(motions):
        return
    starts = [round(float(p["start"]) * 100) / 100 for p in phrases]
    out = []
    for line in events:
        f = line.split(",", 9)
        if len(f) != 10 or not line.startswith("Dialogue: "):
            out.append(line)
            continue
        name = f[4]
        owner = name.startswith("avt_motion_")
        if owner:
            # A temporary ownership marker is not part of the rendered ASS.
            # Untouched history lines retain their original cache identity.
            f[4] = ""
            line = ",".join(f)
        if not owner and (f[0] not in ("Dialogue: 4", "Dialogue: 5", "Dialogue: 6", "Dialogue: 7", "Dialogue: 8") or r"\p1" in f[9]):
            out.append(line)
            continue
        a, b = _event_span(line)
        k = int(name.removeprefix("avt_motion_")) if owner else bisect_right(starts, a + .005) - 1
        if not 0 <= k < len(phrases) or not motions[k]:
            out.append(line)
            continue
        ph = phrases[k]
        s, e = starts[k], round(float(ph["_end"]) * 100) / 100
        motion = motions[k]
        if a < s - .011 or a >= e - .001:
            out.append(line)
            continue
        if "exit" in motion and b > e:
            b = e
            f[2] = E.ass_time(e)
        if b > a:
            # A chat bubble's frame follows its text opacity but never
            # scales around the screen origin or blurs the background.
            if owner and r"\p1" in f[9]:
                motion = {k: ("fade" if k in ("enter", "exit") and v in ("blur", "zoom") else v) for k, v in motion.items()}
            f[9] = E.motion_body(f[9], a, b, s, e, motion)
            out.append(",".join(f))
    events[:] = out


def word_entrance(L, kind, phrases, H):
    """«Як з'являються слова» для шаблонів, що не мають власного руху: рухається лише нове слово.
    Рядок, який росте («you» → «you didn't»), розпізнаємо за попередньою подією: її текст — початок нового."""
    import re as _re
    onset = {int(round(max(float(w["_t"]), 0) * 100)) for p in phrases for w in p["words"]}
    plain = lambda x: _re.sub(r"\{[^}]*\}", "", x)
    ends, new = {}, []
    for i, line in enumerate(L):
        if not line.startswith(("Dialogue: 5,", "Dialogue: 6,")) or "\\p1" in line:
            new.append(line)
            continue
        f = line.split(",", 9)
        a, b = _event_span(line)
        ka, kb, body = int(round(a * 100)), int(round(b * 100)), f[9]
        txt = plain(body)
        prev = ends.get((f[0], ka), [])
        base = max((p for p in prev if txt.startswith(p)), key=len, default="")
        ends.setdefault((f[0], kb), []).append(txt)
        head = body[:body.find("}") + 1] if body.startswith("{") else ""
        if ka not in onset or txt == base or not head or "\\fad(" in head or "\\blur" in head or b - a < 0.08:
            new.append(line)
            continue
        sx = _re.search(r"\\fscx([\d.]+)", head)
        sx = float(sx.group(1)) if sx else 100.0
        if not base:                                       # увесь текст події новий
            tag = {"fade": "\\fad(170,0)", "blur": "\\blur12\\t(0,190,\\blur0)",
                   "pop": f"\\fscx{sx * .72:.1f}\\fscy72\\t(0,95,\\fscx{sx * 1.06:.1f}\\fscy106)\\t(95,170,\\fscx{sx:.1f}\\fscy100)", "slide": "\\fad(110,0)"}[kind]
            if kind == "slide":
                m = _re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", head)
                if m:
                    x, y = float(m.group(1)), float(m.group(2))
                    head = head.replace(m.group(0), f"\\move({x:.0f},{y + H * .035:.0f},{x:.0f},{y:.0f},0,170)")
            f[9] = head[:-1] + tag + "}" + body[len(body[:body.find("}") + 1]):]
        else:                                              # нове — лише хвіст рядка
            tag = {"fade": "\\alpha&HFF&\\t(0,170,\\alpha&H00&)", "blur": "\\blur10\\t(0,190,\\blur0)",
                   "pop": "\\fscy55\\t(0,95,\\fscy112)\\t(95,170,\\fscy100)", "slide": "\\alpha&HFF&\\fscy40\\t(0,170,\\alpha&H00&\\fscy100)"}[kind]
            n, j = len(base), 0
            while j < len(body):                           # місце, де в розмітці починається новий текст
                if body[j] == "{":
                    j = body.find("}", j) + 1
                    continue
                if n == 0:
                    break
                n, j = n - 1, j + 1
            f[9] = body[:j] + "{" + tag + "}" + body[j:]
        new.append(",".join(f))
    L[:] = new


def cs_ms(t):
    return int(round(max(t, 0) * 100)) * 10


def lyric_vf(info, a0, a1, fonts, ass="lyric.ass"):
    """Відеофільтр для шматка [a0, a1]: фони, мерехтіння, віньєтка, зерно і платівка — фільтрами FFmpeg
    (швидко), текст і графіка — субтитрами."""
    vf = [f"setpts=PTS+{a0:.4f}/TB", "format=yuv420p"]
    for color, wins in info["boxes"].items():
        # межі — рівно там само, де їх бачить libass (соті секунди, час кадру — цілі мілісекунди): інакше на стику
        # слів один кадр міг показати новий текст на старому фоні
        parts = [f"gte(floor(t*1000),{cs_ms(x)})*lt(floor(t*1000),{cs_ms(y)})" for x, y in wins if y > a0 - 0.1 and x < a1 + 0.1]
        if parts:
            vf.append(f"drawbox=x=0:y=0:w=iw:h=ih:color={_hex(color)}:t=fill:enable='{'+'.join(parts)}'")
    bt = _local_beat(info, a0, a1)
    if bt and info.get("beat_fx"):
        # легкий спалах на кожному ударі пісні (удари знайдено заздалегідь: період і зсув)
        per, ph = bt
        vf.append(f"eq=brightness='0.055*exp(-mod(t-{ph:.3f}+{per:.4f}*100,{per:.4f})*9)':eval=frame")
    if info.get("vhs"):
        # VHS: зсув кольорових каналів і легкі рядки розгортки
        vf.append("rgbashift=rh=-3:bh=3,eq=saturation=1.15:contrast=1.05")
    if info["flicker"]:
        # мерехтіння старої плівки: легке «дихання» яскравості, що змінюється ~7 разів на секунду
        vf.append("eq=brightness='0.03*(abs(mod(sin(floor(t*7)*12.9898)*43758.5453,1))-0.5)':eval=frame")
    if info.get("soft_events"):
        W_, H_ = info["W"], info["H"]
        vf.append(f"scale={W_ // 4}:{H_ // 4},subtitles=filename={ass[:-4]}_soft.ass{fonts},scale={W_}:{H_}:flags=bicubic,format=yuv420p")
    post = [f"subtitles=filename={ass}{fonts}"]
    fx = info.get("fx") or {}
    if fx.get("vignette") and not info.get("vig_baked"):
        ang = 0.25 + 0.75 * float(fx["vignette"])
        pos = ":x0=w*0.45:y0=h*0.42" if fx.get("spot") else ""
        post.append(f"vignette=angle={ang:.3f}{pos}")
    if fx.get("grain") and not info.get("grain_baked"):
        # нерухоме зерно: виглядає як плівка, а кодується в рази швидше за «живий» шум
        post.append(f"noise=c0s={int(fx['grain'])}:c0f=u")
    if info.get("vhs"):
        post.append("drawgrid=w=iw:h=4:t=1:c=black@0.16,noise=c0s=7:c0f=u")
    post.append("setpts=PTS-STARTPTS")
    d = info.get("disc")
    bm = bool(info.get("bg_items"))
    grad = info.get("grad") if not bm else None
    lg = info.get("logo_file")
    pol = info.get("polaroid") if info.get("polaroid_file") else None
    sf = info.get("static_file")
    sa = info.get("static_above")
    if sa and a0 < float(info.get("static_above_from") or 0) - 1e-6:
        sa = None                                          # цей шматок ще малює їх подіями (поява на початку)
    if sa:
        # нерухомі краплі тощо — одразу після тексту (поверх нього), до віньєтки й зерна
        post = [post[0] + f"[sbt];movie={sa},format=yuva420p[sab];[sbt][sab]overlay=format=yuv420"] + post[1:]
    if not d and not bm and not grad and not lg and not pol and not sf and not sa:
        return ",".join(vf + post)
    # складний граф: фото/відео-фон і/або платівка
    W, H = info["W"], info["H"]
    dur = a1 - a0 + 0.3
    g = [f"[in]{','.join(vf)}[b0]"]
    cur = "b0"
    if bm:
        cur = _bg_graph(info, g, cur, a0, a1)
    if grad:
        # живий градієнт: рахується на маленькому кадрі (швидко) і плавно збільшується; час T наскрізний,
        # тож між шматками відео немає стрибків
        c = [[int(x[i:i + 2], 16) for i in (1, 3, 5)] for x in grad]
        gw, gh = max(16, W // 12), max(16, H // 12)
        v = f"(0.5+0.5*sin(2*PI*(X/{gw}*0.55+Y/{gh}*0.8)+T*0.45))"
        u = f"(0.5+0.5*sin(2*PI*(X/{gw}*-0.7+Y/{gh}*0.35)-T*0.31))"
        ch = lambda k: f"'{c[0][k]}+({c[1][k]}-{c[0][k]})*{v}+({c[2][k]}-{c[0][k]})*{u}*0.6'"
        g.append(f"color=c=black:s={gw}x{gh}:r={info.get('fps', 30)}:d={dur:.3f},format=rgb24,setpts=PTS+{a0:.4f}/TB,"
                 f"geq=r={ch(0)}:g={ch(1)}:b={ch(2)},scale={W}:{H}:flags=bicubic,format=yuv420p[gr]")
        g.append(f"[{cur}][gr]overlay=shortest=1[b1g]")
        cur = "b1g"
    if pol:
        # полароїд: тінь, потім сам знімок (повернутий), по центру своєї зони
        fw, fh = pol["fw"], pol["fh"]
        import math as _m
        a = abs(_m.radians(pol["ang"]))
        rw, rh = fw * _m.cos(a) + fh * _m.sin(a), fw * _m.sin(a) + fh * _m.cos(a)
        x, y = int(pol["cx"] - rw / 2), int(pol["cy"] - rh / 2)
        g += [f"movie={info['polaroid_file']},format=rgba,split[pl][ps]",
              f"[ps]colorchannelmixer=rr=0:gg=0:bb=0:aa=0.45,boxblur=12:2[psh]",
              f"[{cur}][psh]overlay=x={x + 10}:y={y + 16}[pa]", f"[pa][pl]overlay=x={x}:y={y}[pb]"]
        cur = "pb"
    if d:
        D = int(d["d"])
        x, y = int(d["cx"] - D / 2), int(d["cy"] - D / 2)
        pulse = bool(bt and info.get("beat_fx"))          # обкладинка «дихає» в такт ударам
        Dp = int(D * 1.06) // 2 * 2 if pulse else D
        o = (Dp - D) // 2
        # платівка: картинка повторюється сама (без накладання на прозоре полотно в кожному кадрі) і
        # обертається в yuva420p — так кожен кадр рахується помітно швидше, а вигляд той самий
        g += [f"movie=disc.png,format=yuva420p,loop=loop=-1:size=1,setpts=N/{info.get('fps', 30)}/TB+{a0:.4f}/TB,"
              f"trim=duration={dur:.3f}[ds]",
              (f"[ds]rotate=a='t*2*PI/7':c=none:ow={D}:oh={D},"
               + (f"scale=w='trunc({D}*(1+0.045*exp(-mod(t-{bt[1]:.3f}+{bt[0]:.4f}*100,{bt[0]:.4f})*7))/2)*2':h=-2:eval=frame,"
                  f"pad=w={Dp}:h={Dp}:x=(ow-iw)/2:y=(oh-ih)/2:color=black@0,"
                  if pulse else "")
               + "split[d1][d2]"),
              "[d2]vflip,lutyuv=a='val*0.2',crop=iw:ih*0.38:0:0[rf]",
              "movie=disc_shadow.png,format=yuva420p[dsh]", "movie=disc_glare.png,format=yuva420p[dgl]"]
        S = int(D * 1.16) // 2 * 2
        # тінь під диском → диск, що крутиться → нерухомий відблиск зверху (як світло на справжній платівці)
        g += [f"[{cur}][dsh]overlay=x={int(d['cx'] - S / 2)}:y={int(d['cy'] - S / 2 + D * 0.035)}[o0]",
              f"[o0][d1]overlay=x={x - o}:y={y - o}:eof_action=pass[o1]",
              f"[o1][dgl]overlay=x={x}:y={y}[o1g]",
              f"[o1g][rf]overlay=x={x - o}:y={y + D + int(D * 0.03)}:eof_action=pass[o2]"]
        cur = "o2"
    if sf:                                             # нерухома графіка, намальована один раз (bake_static)
        # yuva420p + overlay у yuv420 — утричі швидше, ніж змішування в RGB (format=auto)
        g += [f"movie={sf},format=yuva420p[stc]", f"[{cur}][stc]overlay=format=yuv420[stv]"]
        cur = "stv"
    g.append(f"[{cur}]{','.join(post)}[pst]")
    cur = "pst"
    if lg:
        # свій логотип-картинка в куті: поверх усього, з прозорістю
        lw = int(W * max(0.06, min(0.5, info.get("logo_size", 0.2)))) // 2 * 2
        m = int(min(W, H) * 0.045)
        pos = info.get("logo_pos", "br")
        xx = f"{m}" if "l" in pos else f"W-w-{m}"
        yy = f"{m}" if "t" in pos else f"H-h-{int(H * 0.06)}"
        op = max(0.1, min(1.0, info.get("logo_op", 0.85)))
        g.append(f"movie={lg},format=rgba,scale={lw}:-2,colorchannelmixer=aa={op:.2f}[lgo]")
        g.append(f"[{cur}][lgo]overlay=x={xx}:y={yy}:format=auto,format=yuv420p[lgd]")
        cur = "lgd"
    g[-1] = g[-1][:g[-1].rindex("[")] + "[out]"
    return ";".join(g)


# Н63: кольорова обробка фото/відео-фону
GRADES = {
    "warm": ",colorbalance=rs=0.07:gs=0.02:bs=-0.07:rm=0.05:bm=-0.05,eq=saturation=1.08",
    "cold": ",colorbalance=rs=-0.06:bs=0.09:rm=-0.04:bm=0.07,eq=saturation=0.95",
    "bw": ",hue=s=0,eq=contrast=1.12",
    "vintage": ",curves=preset=vintage,eq=saturation=0.85",
    "cinema": ",colorbalance=rs=-0.05:bs=0.07:rh=0.07:bh=-0.06,eq=contrast=1.08:saturation=0.95",
}
GRADE_NAMES = {"": "Без обробки", "warm": "Тепло", "cold": "Холодно", "bw": "Ч/б", "vintage": "Вінтаж", "cinema": "Кіно"}


def prepare_bgmedia(info, workdir):
    """Копіює фото/відео-фон у робочу папку (FFmpeg не любить складні шляхи в movie=)."""
    lkey = _prepare_logo(info, workdir)
    return _prepare_bg(info, workdir) + lkey + (f"|pol:{info['polaroid_key']}" if info.get("polaroid_key") else "")


def _prepare_logo(info, workdir):
    lg = info.get("logo_img")
    info.pop("logo_file", None)
    if not lg or not Path(lg).is_file():
        return ""
    import shutil
    dst = Path(workdir) / ("logo_user" + Path(lg).suffix.lower())
    try:
        shutil.copyfile(lg, dst)
    except OSError:
        return ""
    info["logo_file"] = dst.name
    return f"|logo:{lg}|{Path(lg).stat().st_mtime}"


VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")


def bg_files(st):
    """Список фонів: кілька фото/відео (bg_list) або одне (bg_media). Файли, яких уже немає, пропускаються."""
    one = st.get("bg_media") or ""
    if not one:
        return []
    if one in (st.get("bg_list") or []):
        return [str(x) for x in st["bg_list"] if x and Path(x).is_file()][:40]
    return [one] if Path(one).is_file() else []


def _video_meta(src):
    """Тривалість, початок і поворот відео (телефон знімає «лежачи» і лише позначає, що кадр треба повернути)."""
    import json as _j
    import subprocess
    out = subprocess.run([E.FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=start_time,duration:stream_side_data=rotation:stream_tags=rotate", "-of", "json", str(src)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=E.NO_WINDOW).stdout
    rot, t0, dur = 0, 0.0, 0.0
    try:
        s0 = (_j.loads(out or "{}").get("streams") or [{}])[0]
        t0, dur = float(s0.get("start_time") or 0), float(s0.get("duration") or 0)
        for d in s0.get("side_data_list") or []:
            if d.get("rotation"):
                rot = int(float(d["rotation"]))
        if not rot and (s0.get("tags") or {}).get("rotate"):
            rot = -int(float(s0["tags"]["rotate"]))
    except (ValueError, TypeError):
        pass
    return max(0.1, dur or E.media_duration(src)), max(0.0, t0), rot % 360


def _prepare_bg(info, workdir):
    """Готує фони. Фото один раз зменшується до потрібного розміру і повертається, як знято (малювати швидше, і фото
    з телефона не лежить на боці); відео береться як є. Назва файлу залежить від вмісту — тож перемальовуються
    лише ті шматки, де фон справді змінився."""
    import hashlib
    import shutil
    info.pop("bg_items", None)
    W, H = info["W"], info["H"]
    Wb, Hb = int(W * 1.12) // 2 * 2, int(H * 1.12) // 2 * 2
    items, store = [], E.CACHE_DIR / "bg"                   # підготовлені фото спільні для прев'ю, монтажу й оновлень
    store.mkdir(parents=True, exist_ok=True)
    need = info.get("bg_only")                              # для одного кадру готуємо лише той фон, що на ньому
    for n_, src in enumerate(info.get("bglist") or []):
        if not Path(src).is_file():
            continue
        if need is not None and n_ not in need:
            items.append({"f": "", "video": False})
            continue
        ext, fs = Path(src).suffix.lower(), Path(src).stat()
        key = hashlib.sha1(f"{src}|{fs.st_mtime}|{fs.st_size}".encode("utf-8")).hexdigest()[:10]
        if ext in VIDEO_EXT:
            dst = Path(workdir) / f"bgv_{key}{ext}"
            if not dst.exists():
                try:
                    os.link(src, dst)
                except OSError:
                    shutil.copyfile(src, dst)
            dur, t0, rot = _video_meta(src)
            items.append({"f": dst.name, "video": True, "dur": dur, "t0": t0, "rot": rot})
            continue
        dst = Path(workdir) / f"bgi_{key}_{W}x{H}.png"
        if not dst.exists():
            ready = store / dst.name
            try:
                if ready.exists():
                    os.utime(ready)
                else:
                    tmp = store / f"{dst.stem}.{os.getpid()}_{id(info)}.png"
                    E.run([E.FFMPEG, "-y", "-v", "error", "-i", str(src), "-vf",
                           f"scale={Wb}:{Hb}:force_original_aspect_ratio=increase:flags=lanczos,format=rgb24", "-frames:v", "1",
                           "-compression_level", "1", str(tmp.resolve())])
                    os.replace(tmp, ready)
                try:
                    os.link(ready, dst)
                except OSError:
                    shutil.copyfile(ready, dst)
            except Exception:
                continue                                    # пошкоджене фото — ролик робиться без нього
        items.append({"f": dst.name, "video": False})
    if not items:
        info.pop("bgmedia", None)
        return ""
    info["bg_items"] = items
    if not info.get("shots") or len(items) < 2:
        info["shots"] = [(0.0, 1e9, 0, 0.0)]
    return ""


def _bg_shots(project, st, info, start, total, fps):
    """Коли який фон на екрані: зміна рівно на удар, «раз» такту знаходиться за басом. Відео продовжується з місця,
    де зупинилось минулого разу. Без виразного ритму (чи без пісні) — рівними відрізками."""
    info.pop("shots", None)
    n = len(info.get("bglist") or [])
    if n < 2:
        return
    every = st.get("bg_every") or "auto"
    cuts = []
    if every == "even":
        cuts = [total * k / n for k in range(1, n)]
    elif every == "line":
        last = 0.0
        for ph in project.get("phrases") or []:
            if ph.get("words") and ph["start"] - last >= 0.8:
                last = max(0.0, ph["start"] - 0.06)
                cuts.append(last)
    beats = []
    if every != "line" and project.get("song"):
        try:
            beats = [b - start for b in E.beat_grid(project["song"], start, start + total)]
            one = E.bar_phase(project["song"], start, [b + start for b in beats])
        except Exception:
            beats = []
    if len(beats) >= 8:
        per = (beats[-1] - beats[0]) / (len(beats) - 1)
        if every == "even":                                  # кожен фон один раз, але зміна — на найближчий удар
            cuts = [min(beats, key=lambda b: abs(b - c)) for c in cuts]
        else:
            step = {"beat2": 2, "bar": 4, "bar2": 8, "bar4": 16}.get(every) or (4 if per * 4 >= 1.9 else 8)
            cuts = [b for i, b in enumerate(beats) if (i - one) % step == 0]
    elif every not in ("line", "even"):
        d = {"beat2": 1.0, "bar": 2.0, "bar2": 4.0, "bar4": 8.0}.get(every, 3.0)
        cuts = [d * k for k in range(1, int(total / d) + 1)]
    fr = lambda t: round(t * fps) / fps                      # зміна рівно на кадр — без «півкадрів» між шматками
    ts = [0.0]
    for c in cuts:
        c = fr(c)
        if c - ts[-1] >= 0.45 and total - c >= 0.45:
            ts.append(c)
    ts.append(1e9)
    played, shots = [0.0] * n, []
    for i in range(len(ts) - 1):
        k = i % n
        shots.append((ts[i], ts[i + 1], k, round(played[k], 3)))
        played[k] += min(ts[i + 1], total) - ts[i]
    info["shots"] = shots


def _bg_graph(info, g, cur, a0, a1):
    """Додає до графа фільтрів фони, видимі в шматку [a0, a1], і повертає назву останнього кадру."""
    W, H, fps = info["W"], info["H"], info.get("fps", 30)
    dim = max(0.0, min(0.9, float(info.get("bg_dim", 0.45))))
    # затемнення множенням, а не відніманням: у темних фото лишаються деталі, а не суцільна чорнота
    tone = (f"format=yuv420p,lutyuv=y='(val-16)*{1 - 0.9 * dim:.3f}+16':u='(val-128)*0.88+128':v='(val-128)*0.88+128'"
            f"{GRADES.get(info.get('grade'), '')}")
    trans, many = info.get("bg_trans") or "cut", len(info["shots"]) > 1
    fd = 0.4 if trans == "fade" else 0.0
    vis = [(k, s) for k, s in enumerate(info["shots"]) if s[0] < a1 - 1e-6 and s[1] + fd > a0 + 1e-6]
    for n, (k, (t0, t1, idx, off)) in enumerate(vis):
        it = info["bg_items"][idx % len(info["bg_items"])]
        b0 = max(t0, a0)                                     # раніше за свою появу фон не рахується
        fresh = many and k > 0
        if it["video"]:
            seek = (off + b0 - t0) % it["dur"]
            # seek_point стає на найближчий опорний кадр ДО потрібного моменту; trim доводить точно до нього
            # коли відео почалось спочатку, FFmpeg знову дає час від нуля — додаємо тривалість за кожен повний прохід
            ch = (f"movie={it['f']}:loop=0:seek_point={max(0.0, seek + it['t0'] - 0.001):.3f},"
                  f"setpts='st(0,ld(0)+if(gt(N,0)*lt(T,PREV_INT-0.001),{it['dur']:.4f},0));(T+ld(0))/TB',"
                  f"trim=start={seek + it['t0'] - 0.002:.3f},setpts=PTS-STARTPTS+{b0:.4f}/TB")
            ch += {90: ",transpose=2", 180: ",hflip,vflip", 270: ",transpose=1"}.get(it["rot"], "")
            ch += f",scale={W}:{H}:force_original_aspect_ratio=increase:flags=bicubic,crop={W}:{H}"
        else:
            ch = f"movie={it['f']},format=yuv444p,loop=loop=-1:size=1,setpts=N/{fps}/TB+{max(0.0, b0 - (1 / fps if b0 > t0 else 0)):.4f}/TB"   # фон, що вже йде, — на кадр раніше: через округлення часу перший кадр міг лишитись без нього
            if not info.get("kenburns", True):
                ch += f",crop={W}:{H}"
            elif not many:                                   # одне фото: повільно «пливе» весь ролик
                ch += f",crop={W}:{H}:x='(iw-{W})/2*(1+0.85*sin(t*0.11))':y='(ih-{H})/2*(1+0.85*cos(t*0.08))'"
            else:                                            # кілька: кожне рухається у свій бік, поки на екрані
                D = max(2.0, min(t1 - t0, 9.0))
                sx, sy = ((1, 0.5), (-1, -0.5), (0.4, -1), (-0.4, 1))[k % 4]
                p = f"(min(t-{t0:.3f},{D:.3f})/{D:.3f}*2-1)"
                ch += (f",crop={W}:{H}:x='(iw-{W})/2+min((iw-{W})/2,{W * 0.055:.0f})*{sx}*{p}'"
                       f":y='(ih-{H})/2+min((ih-{H})/2,{H * 0.055:.0f})*{sy}*{p}'")
        if fresh and trans == "zoom" and a0 < t0 + 0.7:
            z = f"(1+if(gte(t,{t0:.3f}),0.14*exp(-(t-{t0:.3f})*7),0))"   # до появи фону t ще менше за t0 — масштаб не має «вибухнути»
            ch += f",scale=w='trunc({W}*{z}/2)*2':h='trunc({H}*{z}/2)*2':eval=frame:flags=bilinear,crop={W}:{H}"
        ch += f",{tone}"
        if fresh and fd and a0 < t0 + fd:
            g.append(f"{ch},format=yuva420p,fade=t=in:st={t0:.3f}:d={fd}:alpha=1[bm{n}]")
            g.append(f"[{cur}][bm{n}]overlay=eof_action=repeat:shortest=0:format=yuv420[bg{n}]")
        else:
            g.append(f"{ch},format=yuv420p[bm{n}]")
            g.append(f"[{cur}][bm{n}]overlay=eof_action=repeat:shortest=0[bg{n}]")
        cur = f"bg{n}"
    if many and trans == "flash":
        fl = [s[0] for k, s in enumerate(info["shots"]) if k and a0 - 0.6 < s[0] < a1]
        if fl:
            e = "+".join(f"gte(t,{t:.3f})*0.42*exp(-(t-{t:.3f})*9)" for t in fl)
            g.append(f"[{cur}]eq=brightness='{e}':eval=frame[bgf]")
            cur = "bgf"
    return cur


def music_levels(project, start, total, step=0.15):
    """Гучність музики (0..1) кожні 0,15 с — щоб стікер «танцював» під пісню."""
    try:
        import numpy as np
        x = E.load_pcm(project["song"], 8000, 1, start, total)
        x = x.reshape(-1)
        n = int(8000 * step)
        m = len(x) // n
        if m < 2:
            return None
        rms = np.sqrt((x[:m * n].reshape(m, n) ** 2).mean(axis=1))
        top = float(np.percentile(rms, 95)) or 1.0
        return [round(float(min(1.0, v / top)), 2) for v in rms]
    except Exception:
        return None


def make_disc_png(cover, out_png, D):
    """Круглий «диск» з обкладинки пісні (або темна платівка з доріжками, якщо обкладинки немає)."""
    r = D / 2
    alpha = f"if(lt(hypot(X-{r},Y-{r}),{r - 1:.1f}),if(lt(hypot(X-{r},Y-{r}),{D * 0.045:.1f}),0,255),0)"
    if cover and Path(cover).exists():
        src = ["-i", str(cover)]
        pre = f"scale={D}:{D}:force_original_aspect_ratio=increase,crop={D}:{D},format=rgba,"
        rgb = "r='r(X,Y)':g='g(X,Y)':b='b(X,Y)'"
        # світлий відблиск і кільця, щоб було схоже на диск
        rgb = (f"r='min(255,r(X,Y)*(0.93+0.07*sin(hypot(X-{r},Y-{r})/2.2))+if(lt(abs(hypot(X-{r},Y-{r})-{D * 0.16:.1f}),2),60,0))':"
               f"g='min(255,g(X,Y)*(0.93+0.07*sin(hypot(X-{r},Y-{r})/2.2))+if(lt(abs(hypot(X-{r},Y-{r})-{D * 0.16:.1f}),2),60,0))':"
               f"b='min(255,b(X,Y)*(0.93+0.07*sin(hypot(X-{r},Y-{r})/2.2))+if(lt(abs(hypot(X-{r},Y-{r})-{D * 0.16:.1f}),2),60,0))'")
    else:
        src = ["-f", "lavfi", "-i", f"color=c=0x151515:s={D}x{D}:d=0.1"]
        pre = "format=rgba,"
        grooves = f"22+10*sin(hypot(X-{r},Y-{r})/1.6)+18*(1-abs(sin(atan2(Y-{r},X-{r})*1)))"
        label = f"lt(hypot(X-{r},Y-{r}),{D * 0.17:.1f})"
        rgb = (f"r='if({label},200,{grooves})':g='if({label},70,{grooves})':b='if({label},80,{grooves})'")
    E.run([E.FFMPEG, "-y", "-v", "error", *src, "-vf", f"{pre}geq={rgb}:a='{alpha}'", "-frames:v", "1",
           str(Path(out_png).resolve())])
    # нерухомий відблиск: дві діагональні смуги світла лише в межах диска
    inside = f"lt(hypot(X-{r},Y-{r}),{r - 2:.1f})*gt(hypot(X-{r},Y-{r}),{D * 0.05:.1f})"
    ga = (f"{inside}*(75*exp(-pow((X+Y-{D * 0.62:.1f})/{D * 0.11:.1f},2))"
          f"+45*exp(-pow((X+Y-{D * 1.32:.1f})/{D * 0.05:.1f},2)))")
    E.run([E.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=white:s={D}x{D}:d=0.1", "-vf",
           f"format=rgba,geq=r=255:g=255:b=255:a='{ga}'", "-frames:v", "1", str((Path(out_png).parent / "disc_glare.png").resolve())])
    S = int(D * 1.16) // 2 * 2
    sa = f"150*pow(max(0,1-hypot(X-{S / 2},Y-{S / 2})/{S / 2}),1.6)"
    E.run([E.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s={S}x{S}:d=0.1", "-vf",
           f"format=rgba,geq=r=0:g=0:b=0:a='{sa}'", "-frames:v", "1", str((Path(out_png).parent / "disc_shadow.png").resolve())])


def _encoder_args(encoder):
    if encoder == "qsv":
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "21", "-pix_fmt", "nv12"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-tune", "animation", "-pix_fmt", "yuv420p"]


class ProcGroup:
    """Кілька процесів FFmpeg, які можна зупинити разом (кнопка «Скасувати»)."""
    def __init__(self):
        self.procs = []
        self.stopped = False

    def kill(self):
        self.stopped = True
        for p in self.procs:
            try:
                p.kill()
            except Exception:
                pass


SEG = 2.0                 # відео складається зі шматків по 2 с; при оновленні перемальовуються лише змінені
SEG_VER = "seg8"          # змінюється, якщо змінюється сам спосіб малювання — тоді старі шматки не підійдуть


def _ass_time(t):
    h, m, sec = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(sec)


_STATIC_BAD = ("\\move", "\\t(", "\\fad", "\\fade", "\\k", "\\K", "\\clip", "\\iclip")


_KEEP = {}                                               # готові заготовки кадру (віньєтка, нерухома графіка): ім'я -> файл
_KEEP_DIR = [None]


def _kept(wd, name):
    """Така сама заготовка вже малювалась — беремо її, а не запускаємо FFmpeg ще раз."""
    f = _KEEP.get(name)
    if f and Path(f).exists():
        _KEEP[name] = _KEEP.pop(name)
        shutil.copyfile(f, Path(wd) / name)
        return True
    return False


def _keep(wd, name):
    try:
        if not _KEEP_DIR[0] or not Path(_KEEP_DIR[0]).is_dir():
            import tempfile
            _KEEP_DIR[0] = tempfile.mkdtemp(prefix="avt_st_")
        shutil.copyfile(Path(wd) / name, Path(_KEEP_DIR[0]) / name)
        _KEEP[name] = str(Path(_KEEP_DIR[0]) / name)
        while len(_KEEP) > 40:
            Path(_KEEP.pop(next(iter(_KEEP)))).unlink(missing_ok=True)
    except OSError:
        pass


def _vignette_png(wd, W, H, below, fx):
    """Віньєтка (й нерухома графіка під нею) однією прозорою картинкою. Прозорість рахується точно і з дрібним
    «розсипом» перед округленням: інакше плавний перехід розпадався на видимі кільця."""
    import hashlib
    import subprocess
    import numpy as np
    k = hashlib.sha1(f"{W}x{H}|{fx.get('vignette')}|{fx.get('spot')}|{fx.get('ramp')}|{below or ''}".encode()).hexdigest()[:14]
    png = Path(wd) / f"vig_{k}.png"
    if png.exists() or _kept(wd, png.name):
        return png.name
    x0, y0 = (W * 0.45, H * 0.42) if fx.get("spot") else (W / 2, H / 2)
    yy, xx = np.ogrid[0:H, 0:W]
    n = np.hypot(xx - x0, yy - y0).astype(np.float32) / math.hypot(W / 2, H / 2)
    keep = np.where(n > 1, 0, np.cos((0.25 + 0.75 * float(fx["vignette"])) * n) ** 4).astype(np.float32) if fx.get("vignette") \
        else np.ones((H, W), np.float32)
    if fx.get("ramp"):                                    # світло з одного боку: [куди темнішає у градусах, сила]
        g, s = math.radians(float(fx["ramp"][0])), float(fx["ramp"][1])
        ux, uy = math.cos(g), math.sin(g)
        p = ((xx / W - 0.5) * ux + (yy / H - 0.5) * uy) / (abs(ux) + abs(uy)) + 0.5
        p = np.clip(p, 0, 1).astype(np.float32)
        keep = keep * (1 - s * p * p * (3 - 2 * p))
    out = np.zeros((H, W, 4), np.uint8)
    rnd = np.random.default_rng(3).random((H, W), dtype=np.float32)
    if below:
        r = subprocess.run([E.FFMPEG, "-v", "error", "-i", str(Path(wd) / below), "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                           capture_output=True, creationflags=E.NO_WINDOW)
        b = np.frombuffer(r.stdout, np.uint8).reshape(H, W, 4).astype(np.float32)
        ab = b[..., 3] / 255
        a = 1 - (1 - ab) * keep
        out[..., :3] = np.clip(b[..., :3] * (ab * keep / np.maximum(a, 1e-4))[..., None] + 0.5, 0, 255)
    else:
        a = 1 - keep
    out[..., 3] = np.clip(a * 255 + rnd, 0, 255)
    r = subprocess.run([E.FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-i", "-", "-frames:v", "1", str(png)],
                       input=out.tobytes(), capture_output=True, creationflags=E.NO_WINDOW)
    if r.returncode or not png.exists():
        return None
    _keep(wd, png.name)
    return png.name


def _bake_png(wd, W, H, head, lines, fonts, vig, prefix):
    """Малює набір подій ASS один раз у прозору PNG (дві відмальовки — на чорному і на білому — дають прозорість)."""
    import hashlib
    h = hashlib.sha1("\n".join([f"{W}x{H}", vig, *head, *lines]).encode("utf-8")).hexdigest()[:14]
    png = Path(wd) / f"{prefix}_{h}.png"
    if png.exists() or _kept(wd, png.name):
        return png.name
    name = f"{prefix}.ass"
    (Path(wd) / name).write_text("\n".join(head + lines) + "\n", encoding="utf-8")
    sub = f"subtitles=filename={name}{fonts}{vig}"
    fc = (f"[0]{sub},format=gbrp,split[b][b2];[1]{sub},format=gbrp[w];"
          "[w][b]blend=all_expr='255-(A-B)',format=gray[a];[b2][a]alphamerge,unpremultiply=inplace=1,format=rgba[o]")
    try:
        E.run([E.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}", "-f", "lavfi", "-i",
               f"color=c=white:s={W}x{H}", "-filter_complex", fc, "-map", "[o]", "-frames:v", "1", png.name], cwd=str(wd))
    except Exception:
        return None
    if not png.exists():
        return None
    _keep(wd, png.name)
    return png.name


def bake_static(info, wd, W, H, total, fonts):
    """Оптимізація: нерухома графіка на весь ролик малюється ОДИН раз у прозору картинку, а не в кожному кадрі.
    • під текстом (шари 0–3): растр «Коміксу», лінії зошита, смуги «Кінотитрів», смуга під текстом, зоряне небо,
      а також віньєтка;
    • над текстом (шари 9+): нерухомі краплі на склі «Зірки» тощо. Якщо такі події лише з'являються на початку
      (\\fad(N,0)), то перші N мс вони малюються як раніше, а далі — готовою картинкою.
    Порядок шарів зберігається; якщо щось не вдалося — усе лишається як було (повільніше, але правильно)."""
    import re as _re
    keep, below, above, above_fade = [], [], [], {}
    for line in info["events"]:
        try:
            layer = int(line.split(":", 1)[1].split(",", 1)[0])
            a, b = _event_span(line)
        except Exception:
            keep.append(line)
            continue
        whole = a <= 0.001 and b >= total - 0.05
        if whole and layer <= 3 and not any(t in line for t in _STATIC_BAD):
            below.append(line)
            continue
        if whole and layer >= 9:
            m = _re.search(r"\\fad\((\d+),0\)", line)
            rest = line.replace(m.group(0), "") if m else line
            if not any(t in rest for t in _STATIC_BAD):
                fin = int(m.group(1)) if m else 0
                above.append((fin, rest, line))
                continue
        keep.append(line)
    for k in ("static_file", "vig_baked", "grain_baked", "static_above", "static_above_from"):
        info.pop(k, None)
    fx = info.get("fx") or {}
    vig = ""
    if fx.get("vignette"):
        # віньєтка теж запікається: окремий фільтр рахувався в кожному кадрі (на шматок 2 с — до 1,5 с зайвих)
        ang = 0.25 + 0.75 * float(fx["vignette"])
        pos = ":x0=w*0.45:y0=h*0.42" if fx.get("spot") else ""
        vig = f",vignette=angle={ang:.3f}{pos}"
    if below or vig or fx.get("ramp"):
        f = None
        if vig or fx.get("ramp"):
            try:
                b0 = _bake_png(wd, W, H, info["head"], below, fonts, "", "static") if below else None
                f = _vignette_png(wd, W, H, b0, fx) if b0 or not below else None
            except Exception:
                f = None                                  # запасний шлях — як раніше
        f = f or _bake_png(wd, W, H, info["head"], below, fonts, vig, "static")
        if f:
            info["static_file"], info["vig_baked"] = f, bool(vig)
        else:
            keep += below
    else:
        keep += below
    if len(above) >= 20:                                   # лише коли їх багато — інакше виграшу немає
        fin = max(x[0] for x in above) / 1000
        fin = math.ceil(fin / SEG - 1e-9) * SEG if fin > 0 else 0.0   # до межі шматка — як раніше, далі картинкою
        f = _bake_png(wd, W, H, info["head"], [x[1] for x in above], fonts, "", "above")
        if f:
            info["static_above"], info["static_above_from"] = f, round(fin, 3)
            if fin > 0:                                     # поява на початку — як і раніше, подіями
                for x in above:                             # усі, і ті, що видно з першого кадру (рамка), — інакше спершу їх не було
                    f0 = x[2].split(",", 3)
                    keep.append(",".join([f0[0], f0[1], E.ass_time(fin), f0[3]]))
        else:
            keep += [x[2] for x in above]
    else:
        keep += [x[2] for x in above]
    # «м'які» плями (сильно розмиті, під текстом) малюються в 4 рази меншому кадрі й розтягуються: на око те саме,
    # а пікселів у 16 разів менше. Лише коли під ними немає фото/відео-фону чи платівки (тоді все як раніше)
    soft = []
    if not info.get("bgmedia") and not info.get("disc") and not info.get("grad") and not info.get("polaroid"):
        import re as _re2
        rest = []
        for line in keep:
            m = _re2.search(r"\\blur(\d+(?:\.\d+)?)", line)
            try:
                layer = int(line.split(":", 1)[1].split(",", 1)[0])
            except Exception:
                layer = 99
            (soft if (m and float(m.group(1)) >= 12 and layer <= 2) else rest).append(line)
        if len(soft) >= 3:
            keep = rest
            # розмиття в libass не масштабується разом із кадром — ділимо його на 4 вручну
            soft = [_re2.sub(r"\\blur(\d+(?:\.\d+)?)", lambda m_: f"\\blur{float(m_.group(1)) / 4:.1f}", l) for l in soft]
        else:
            soft = []
    info["soft_events"] = soft
    info["events"] = keep


def _event_span(line):
    f = line.split(",", 3)
    return _ass_time(f[1]), _ass_time(f[2])


def available_fonts():
    """Родини шрифтів з папки fonts, які справді читаються (пошкоджений файл сюди не потрапить)."""
    if "_all" not in _metrics:
        fams = set()
        if E.FONTS_DIR.is_dir():
            for f in E.FONTS_DIR.iterdir():
                if f.suffix.lower() in (".ttf", ".otf"):
                    try:
                        fam = E.font_family(f)
                    except Exception:
                        fam = None
                    if fam:
                        fams.add(fam)
        _metrics["_all"] = fams
    return _metrics["_all"]


def fix_fonts(st, info):
    """Шрифт, якого немає (видалили або файл пошкоджений), замінюється стандартним — відео не ламається."""
    fams = available_fonts()
    if not fams:
        return
    for k, default in (("font", LYRIC_FONT), ("font_small", ""), ("font_big", ""), ("font_accent", "")):
        v = st.get(k)
        if v and v not in fams:
            st[k] = default if (default in fams or not default) else sorted(fams)[0]
            info.setdefault("font_warn", []).append(v)


def _tr_text(ph, st):
    """Переклад рядків, які співаються у фразі («рядок // переклад» у тексті пісні)."""
    tr = st.get("_tr") or {}
    seen = []
    for w in ph.get("words", []):
        li = w.get("line")
        if li is not None and li in tr and tr[li] not in seen:
            seen.append(tr[li])
    return " / ".join(seen)


def _song_meta(project, st):
    """Назва і виконавець для фінальної заставки — з назви файлу «Виконавець - Пісня»."""
    import re as _re
    name = Path(project.get("song_name") or project.get("song") or "").stem
    name = _re.sub(r"\s*[\(\[].*?[\)\]]", "", name).strip()
    artist, title = (name.split(" - ", 1) if " - " in name else ("", name))
    st["_title"], st["_artist"] = title.strip(), artist.strip()
    st["_tr"] = E.lyric_translations(project.get("lyrics") or "")


def _beat_info(project, st, info, start, total):
    """Удари пісні (період і зсув відносно початку шматка) — для спалахів і «дихання» обкладинки."""
    if not st.get("beat_fx") or not project.get("song"):
        return
    try:
        b = E.beat_grid(project["song"], start, start + total)
    except Exception:
        b = []
    if len(b) >= 4:
        info["beats"] = [x - start for x in b]
        info["beat_fx"] = st["beat_fx"]


def _local_beat(info, a0, a1):
    """Крок і зсув ударів саме в цьому шматку: темп живої музики трохи гуляє, одна стала сітка на всю пісню запізнювалась би."""
    b = info.get("beats") or []
    if len(b) < 4:
        return None
    mid = (a0 + a1) / 2
    i = min(range(len(b)), key=lambda k: abs(b[k] - mid))
    u, v = max(0, i - 4), min(len(b) - 1, i + 4)
    per = (b[v] - b[u]) / max(1, v - u)
    k = max((x for x in range(len(b)) if b[x] <= a0 + 0.01), default=0)
    return round(per, 4), round(b[k], 3)


def _polaroid_src(project, st):
    """«Полароїд»: твоє фото йде в рамку, а не на весь кадр (відео — ні: беремо обкладинку)."""
    if not TEMPLATES.get(st.get("template") or "", {}).get("polaroid"):
        return None
    src = st.get("bg_media") or ""
    st["bg_media"], st["_bg_list"] = "", []
    st["bg_cover"] = False
    if not src or Path(src).suffix.lower() in (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v") or not Path(src).exists():
        src = project.get("cover") or ""
    return src if src and Path(src).exists() else ""


def _polaroid_prep(info, src, wd):
    if src is None or not info.get("polaroid"):
        info.pop("polaroid", None)
        return
    key = f"{src}|{Path(src).stat().st_mtime if src else 0}|{info['polaroid']['ph']}"
    import hashlib
    dst = Path(wd) / f"polaroid_{hashlib.sha1(key.encode()).hexdigest()[:10]}.png"
    if not dst.exists():
        try:
            make_polaroid_png(src, dst, info["polaroid"])
        except Exception as e:
            info.pop("polaroid", None)
            return
    info["polaroid_file"] = dst.name
    info["polaroid_key"] = key


def _cover_palette(project, st):
    """Н87: темний і світлий кольори теми — з обкладинки пісні."""
    st.pop("_cover_dark", None)
    st.pop("_cover_light", None)
    if not st.get("cover_colors"):
        return
    cov = project.get("cover") or ""
    if not cov or not Path(cov).exists():
        return
    import subprocess, colorsys
    try:
        r = subprocess.run([E.FFMPEG, "-v", "error", "-i", str(cov), "-frames:v", "1", "-vf", "scale=8:8,format=rgb24",
                            "-f", "rawvideo", "-"], capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        px = [tuple(r.stdout[i:i + 3]) for i in range(0, len(r.stdout) - 2, 3)]
    except Exception:
        return
    if not px:
        return
    # найнасиченіший помітний колір — основа; темний = він же, глибоко затемнений; світлий — дуже світлий відтінок
    def sat(c):
        h, l_, s_ = colorsys.rgb_to_hls(*(x / 255 for x in c))
        return s_ * (1 - abs(l_ - 0.5) * 1.6)
    base = max(px, key=sat)
    h, l_, s_ = colorsys.rgb_to_hls(*(x / 255 for x in base))
    to_hex = lambda rgb: "#" + "".join(f"{int(max(0, min(1, v)) * 255):02x}" for v in rgb)
    st["_cover_dark"] = to_hex(colorsys.hls_to_rgb(h, 0.13, min(0.65, s_ + 0.1)))
    st["_cover_light"] = to_hex(colorsys.hls_to_rgb(h, 0.9, min(0.7, s_)))


def _bg_norm(st):
    lst = bg_files(st)
    st["_bg_list"] = lst
    st["bg_media"] = lst[0] if lst else ""


def _cover_bg(project, st, wd, W, H):
    """Н80: розмита обкладинка пісні на весь кадр як фон (якщо свого фону немає)."""
    if not st.get("bg_cover") or st.get("bg_media"):
        return
    cov = project.get("cover") or ""
    if not cov or not Path(cov).exists():
        return
    dst = Path(wd) / f"bgcover_{int(Path(cov).stat().st_mtime)}_{W}x{H}.jpg"
    if not dst.exists():
        try:
            E.run([E.FFMPEG, "-y", "-v", "error", "-i", str(cov), "-vf",
                   f"scale={W // 6}:{H // 6}:force_original_aspect_ratio=increase,crop={W // 6}:{H // 6},"
                   f"boxblur=8:2,scale={W}:{H}:flags=bicubic,eq=saturation=1.2", "-frames:v", "1", "-q:v", "3", str(dst)])
        except Exception:
            return
    st["bg_media"], st["_bg_list"] = str(dst), [str(dst)]
    st.setdefault("kenburns", True)


def _laptop_bg(project, st, W, H):
    """«Екран ноутбука»: ноутбук — готова картинка на весь кадр. Твоє фото (якщо вибране) стає обкладинкою на його екрані."""
    if st.get("template") != "laptop":
        return
    import laptop
    own = st.get("bg_media") or ""
    photo = own if own and Path(own).suffix.lower() not in VIDEO_EXT and Path(own).exists() else ""
    pic = str(laptop.background(E.CACHE_DIR, W, H, photo or _full_cover(project) or project.get("cover") or "", E.FONTS_DIR))
    st.update(bg_media=pic, _bg_list=[pic], bg_dim=0.0, kenburns=False, bg_anim="", bg_cover=False, grade="")


def _full_cover(project):
    """Обкладинка з файлу пісні в повному розмірі (у бібліотеці лежить мініатюра 96×96 — на екрані ноутбука вона мутна)."""
    song = project.get("song") or project.get("_cover_song") or ""
    if not project.get("cover") or not song or not Path(song).is_file():
        return ""
    import hashlib
    dst = E.CACHE_DIR / f"cover_{hashlib.sha1(f'{song}|{Path(song).stat().st_mtime_ns}'.encode()).hexdigest()[:14]}.jpg"
    if not dst.exists():
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            E.run([E.FFMPEG, "-y", "-v", "error", "-i", str(song), "-an", "-frames:v", "1", "-vf", "scale=900:900:force_original_aspect_ratio=increase,crop=900:900", "-q:v", "3", str(dst)])
        except Exception:
            return ""
    return str(dst) if dst.exists() else ""


def _text_beats(project, st, start, total):
    """Сильні долі пісні (с від початку шматка) — для «пульсу» тексту."""
    st.pop("_beats", None)
    if not st.get("beat_text") or not project.get("song"):
        return
    try:
        b = E.beat_grid(project["song"], start, start + total)
    except Exception:
        b = []
    st["_beats"] = [round(x - start, 3) for x in b if start <= x <= start + total]


def _seed(project):
    """Однакове «випадкове» розташування для пісні між запусками програми (вбудований hash() щоразу інший —
    тоді після перезапуску перемальовувались усі шматки)."""
    import zlib
    return zlib.crc32(Path(project.get("song") or "demo").name.encode("utf-8")) % 10000


def render_lyric(project, out_path, workdir, encoder="x264", on_progress=None, group=None, cache_dir=None):
    """Рендер ліричного відео шматками по 2 с.
    • Кожен шматок має «відбиток» — усе, що на ньому видно (події субтитрів, фони, налаштування).
    • Готові шматки зберігаються; при «Оновити відео» перемальовуються лише ті, чий відбиток змінився,
      решта береться готовою, і все склеюється без перекодування.
    • Нові шматки малюються одночасно на кількох ядрах (libass сам по собі однопотоковий)."""
    import hashlib
    import shutil
    import subprocess
    import threading
    st = {**LYRIC_DEFAULTS, **(project.get("lyric") or {}), "_full": bool(project.get("full"))}
    W, H, _ = LYRIC_FORMATS.get(project.get("format", "vertical"), LYRIC_FORMATS["vertical"])
    if project.get("draft"):                       # чернетка: удвічі менший кадр — малюється в ~3 рази швидше
        W, H = W // 4 * 2, H // 4 * 2
    else:                                          # якість: 1080p / 2K / 4K — шаблони масштабуються від ширини кадру
        W, H = E.vq_scale(project, W, H)
    vq = E.vq_of(project)
    FPS = vq["fps"]
    enc_args = E.video_enc_args(project, encoder, "animation")
    start, total = E.song_span(project) if project.get("song") else (0.0, float(project["song_duration"]))
    wd = Path(workdir)
    cache = Path(cache_dir) if cache_dir else wd / "segs"
    cache.mkdir(parents=True, exist_ok=True)
    if project.get("song") and (st.get("sticker", True) or st.get("wave_bar")):
        st["_levels"] = music_levels(project, start, total)
    _song_meta(project, st)
    _text_beats(project, st, start, total)
    _bg_norm(st)
    _cover_bg(project, st, wd, W, H)
    _laptop_bg(project, st, W, H)
    pol_src = _polaroid_src(project, st)
    _cover_palette(project, st)
    info = write_lyric_ass(project.get("phrases", []), total, W, H, st, wd / "lyric.ass",
                           wm=project.get("style"), seed=_seed(project), native=True)
    _polaroid_prep(info, pol_src, wd)
    info["W"], info["H"], info["fps"] = W, H, FPS
    _bg_shots(project, st, info, start, total, FPS)
    _beat_info(project, st, info, start, total)
    fonts = ":fontsdir=fonts" if E._copy_fonts(workdir) else ""
    bake_static(info, wd, W, H, total, fonts)
    asset = prepare_bgmedia(info, wd)
    if info.get("disc"):
        cov = project.get("cover") or ""
        make_disc_png(cov, wd / "disc.png", int(info["disc"]["d"]))
        asset += f"|{cov}|{Path(cov).stat().st_mtime if cov and Path(cov).exists() else 0}"
    spans = [(_event_span(l), l) for l in info["events"]]
    sspans = [(_event_span(l), l) for l in info.get("soft_events") or []]
    frames = max(1, int(round(total * FPS)))
    per = int(round(SEG * FPS))
    segs = []
    for i, f0 in enumerate(range(0, frames, per)):
        n = min(per, frames - f0)
        a0, a1 = f0 / FPS, (f0 + n) / FPS
        evs = [l for (x, y), l in spans if x < a1 + 0.02 and y > a0 - 0.02]
        sev = [l for (x, y), l in sspans if x < a1 + 0.02 and y > a0 - 0.02]
        if sspans:
            evs = evs + ["#soft"] + sev                   # для відбитка шматка (див. нижче — пишуться окремо)
        vf = lyric_vf(info, a0, a1, fonts, ass=f"s{i}.ass")
        key = hashlib.sha1("\n".join([SEG_VER, encoder, " ".join(enc_args), f"{W}x{H}@{FPS}", info["base"], f"{a0:.4f}", str(n), asset,
                                      vf.replace(f"s{i}.ass", "x"), *info["head"], *evs]).encode("utf-8")).hexdigest()[:20]
        segs.append({"i": i, "n": n, "a0": a0, "a1": a1, "evs": evs, "vf": vf, "key": key,
                     "file": cache / f"{key}.ts"})
    todo = [g for g in segs if not g["file"].exists()]
    redraw = len(todo)
    group = group or ProcGroup()
    done = [sum(g["n"] for g in segs if g["file"].exists())]
    errs = []
    lock = threading.Lock()

    def report():
        if on_progress:
            on_progress(min(0.97, done[0] / frames))

    report()

    def work():
        while True:
            with lock:
                if not todo or group.stopped or errs:
                    return
                g = todo.pop(0)
            ev_main, ev_soft = (g["evs"][:g["evs"].index("#soft")], g["evs"][g["evs"].index("#soft") + 1:]) \
                if "#soft" in g["evs"] else (g["evs"], [])
            (wd / f"s{g['i']}.ass").write_text("\n".join(info["head"] + ev_main) + "\n", encoding="utf-8")
            if info.get("soft_events"):
                (wd / f"s{g['i']}_soft.ass").write_text("\n".join(info["head"] + ev_soft) + "\n", encoding="utf-8")
            tmp = cache / f"{g['key']}.part.ts"
            cmd = [E.FFMPEG, "-y", "-v", "error", "-f", "lavfi",
                   "-i", f"color=c={_hex(info['base'])}:s={W}x{H}:r={FPS}:d={g['n'] / FPS + 0.1:.3f}",
                   "-vf", g["vf"], "-frames:v", str(g["n"]), "-an", *enc_args, "-f", "mpegts", str(tmp)]
            p = subprocess.Popen([str(c) for c in cmd], cwd=wd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                 text=True, creationflags=E.NO_WINDOW)
            with lock:
                group.procs.append(p)
            err = p.communicate()[1]
            if p.returncode or group.stopped:
                with lock:
                    errs.append(err or "зупинено")
                try:
                    tmp.unlink()
                except OSError:
                    pass
                return
            os.replace(tmp, g["file"])
            with lock:
                done[0] += g["n"]
            report()

    ram = E.free_ram_gb()                          # на слабкій пам'яті — менше процесів одночасно
    cap = 4 if ram is None or ram >= 5 else (2 if ram >= 2.5 else 1)
    n_work = max(1, min(cap, os.cpu_count() or 2, len(todo)))
    ths = [threading.Thread(target=work, daemon=True) for _ in range(n_work)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    if group.stopped:
        raise RuntimeError("зупинено")
    if errs:
        raise RuntimeError("FFmpeg не зміг намалювати відео:\n" + errs[0][-1500:])
    # склеюємо готові шматки + звук
    lst = wd / "parts.txt"
    lst.write_text("".join(f"file '{g['file'].as_posix()}'\n" for g in segs), encoding="utf-8")
    if project.get("song"):
        aud = E.audio_args(project, start, total, 1)
    else:                                             # прев'ю шаблону — без звуку
        aud = ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=44100:cl=stereo", "-map", "0:v", "-map", "1:a"]
    cmd = [E.FFMPEG, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), *aud,
           "-c:v", "copy", "-c:a", "aac", "-b:a", E.audio_bitrate(project),
           "-t", f"{total:.3f}", "-movflags", "+faststart", str(Path(out_path).resolve())]
    p = subprocess.Popen([str(c) for c in cmd], cwd=wd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                         text=True, creationflags=E.NO_WINDOW)
    group.procs.append(p)
    err = p.communicate()[1]
    if p.returncode:
        raise RuntimeError("FFmpeg не зміг склеїти відео:\n" + err[-1500:])
    # прибираємо шматки, які вже не потрібні (лишаємо тільки поточні)
    keep = {g["file"].name for g in segs}
    for f in cache.glob("*.ts"):
        if f.name not in keep:
            try:
                f.unlink()
            except OSError:
                pass
    if on_progress:
        on_progress(1.0)
    return {"segments": len(segs), "redrawn": redraw, "total": total}


def render_lyric_frame(project, t, out_png, workdir):
    st = {**LYRIC_DEFAULTS, **(project.get("lyric") or {}), "_full": bool(project.get("full"))}
    W, H, _ = LYRIC_FORMATS.get(project.get("format", "vertical"), LYRIC_FORMATS["vertical"])
    if project.get("small") and st.get("template") not in ("comic",):      # для маленької картинки на сторінці досить половини
        W, H = W // 4 * 2, H // 4 * 2
    start, total = E.song_span(project) if project.get("song") else (0.0, float(project["song_duration"]))
    if project.get("song") and (st.get("sticker", True) or st.get("wave_bar")):
        st["_levels"] = music_levels(project, start, total)
    _song_meta(project, st)
    _text_beats(project, st, start, total)
    _bg_norm(st)
    _cover_bg(project, st, Path(workdir), W, H)
    _laptop_bg(project, st, W, H)
    pol_src = _polaroid_src(project, st)
    _cover_palette(project, st)
    info = write_lyric_ass(project.get("phrases", []), total, W, H, st, Path(workdir) / "lyric.ass",
                           wm=project.get("style"), seed=_seed(project), native=True)
    _polaroid_prep(info, pol_src, Path(workdir))
    info["W"], info["H"], info["fps"] = W, H, 30
    _bg_shots(project, st, info, start, total, 30)
    _beat_info(project, st, info, start, total)
    fonts = ":fontsdir=fonts" if E._copy_fonts(workdir) else ""
    bake_static(info, workdir, W, H, total, fonts)
    (Path(workdir) / "lyric.ass").write_text("\n".join(info["head"] + info["events"]) + "\n", encoding="utf-8")
    (Path(workdir) / "lyric_soft.ass").write_text("\n".join(info["head"] + (info.get("soft_events") or [])) + "\n", encoding="utf-8")
    if info.get("shots"):
        info["bg_only"] = {s[2] for s in info["shots"] if s[0] < float(t) + 0.2 and s[1] + 0.5 > float(t)}
    prepare_bgmedia(info, workdir)
    if info.get("disc"):
        make_disc_png(project.get("cover") or "", Path(workdir) / "disc.png", int(info["disc"]["d"]))
    # кадр малюється одразу в потрібний момент, а не «прокручується» з нуля
    t = round(max(0.0, float(t)) * 30) / 30
    E.run([E.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={_hex(info['base'])}:s={W}x{H}:r=30:d=0.1",
           "-vf", lyric_vf(info, t, t + 0.1, fonts), "-frames:v", "1", str(Path(out_png).resolve())], cwd=workdir)

# ------------------------------------------------------------- «живий» перегляд у редакторі
_FONT_FILES = {}


def font_files(family):
    """Файли шрифту за назвою родини (звичайний, курсив, жирний): свої — з папки програми, решта — з Windows."""
    if not _FONT_FILES:
        dirs = [E.FONTS_DIR]
        if os.name == "nt":
            dirs += [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
                     Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"]
        else:
            dirs += [Path("/usr/share/fonts")]
        for d in dirs:
            if not d.is_dir():
                continue
            own = d == E.FONTS_DIR
            for f in (d.iterdir() if own or os.name == "nt" else d.rglob("*")):
                if f.suffix.lower() in (".ttf", ".otf"):
                    fam = E.font_family(f)
                    if fam:
                        L_ = _FONT_FILES.setdefault(fam.lower(), [])
                        if own or not any(x[1] for x in L_):
                            L_.append((str(f), own))
        _FONT_FILES.setdefault("", [])
    hit = _FONT_FILES.get((family or "").lower())
    if hit is None and os.name == "nt":                    # .ttc (Cambria) — читаємо напряму за відомою назвою
        ttc = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / f"{(family or '').lower()}.ttc"
        hit = [(str(ttc), False)] if ttc.is_file() else None
    return [x[0] for x in hit or []]


def scene(project, wd, url):
    """Опис кадру для живого перегляду: той самий ASS, що й у готовому відео, і все, чим малюється фон.
    Самих картинок не готує (крім диска й полароїда) — тож відповідає за частки секунди."""
    import re as _re
    st = {**LYRIC_DEFAULTS, **(project.get("lyric") or {}), "_full": bool(project.get("full"))}
    W, H, _ = LYRIC_FORMATS.get(project.get("format", "vertical"), LYRIC_FORMATS["vertical"])
    start, total = E.song_span(project) if project.get("song") else (0.0, float(project["song_duration"]))
    wd = Path(wd)
    wd.mkdir(parents=True, exist_ok=True)
    if project.get("song") and (st.get("sticker", True) or st.get("wave_bar")):
        key = (str(project["song"]), round(start, 2), round(total, 2))
        if _LEVELS.get("k") != key:
            _LEVELS.update(k=key, v=music_levels(project, start, total))
        st["_levels"] = _LEVELS["v"]
    _song_meta(project, st)
    _text_beats(project, st, start, total)
    _bg_norm(st)
    _cover_bg(project, st, wd, W, H)
    _laptop_bg(project, st, W, H)
    pol_src = _polaroid_src(project, st)
    _cover_palette(project, st)
    info = write_lyric_ass(project.get("phrases", []), total, W, H, st, wd / "live.ass",
                           wm=project.get("style"), seed=_seed(project), native=True)
    _polaroid_prep(info, pol_src, wd)
    info["W"], info["H"], info["fps"] = W, H, 30
    _bg_shots(project, st, info, start, total, 30)
    _beat_info(project, st, info, start, total)
    items = []
    for src in info.get("bglist") or []:
        if not Path(src).is_file():
            continue
        video = Path(src).suffix.lower() in VIDEO_EXT
        it = {"url": url(src), "video": video}
        if video:
            k = (str(src), Path(src).stat().st_mtime)
            if k not in _VMETA:
                _VMETA[k] = _video_meta(src)
            it["dur"] = _VMETA[k][0]
        items.append(it)
    shots = info.get("shots") if len(items) > 1 else None
    disc = None
    if info.get("disc"):
        D = int(info["disc"]["d"])
        cov = project.get("cover") or ""
        dd = wd / f"disc_{D}_{int(Path(cov).stat().st_mtime) if cov and Path(cov).exists() else 0}"
        if not (dd / "ok").exists():
            dd.mkdir(exist_ok=True)
            make_disc_png(cov, dd / "disc.png", D)
            (dd / "ok").write_text("1")
        disc = {**info["disc"], "img": url(dd / "disc.png"), "glare": url(dd / "disc_glare.png"), "shadow": url(dd / "disc_shadow.png")}
    pol = None
    if info.get("polaroid") and info.get("polaroid_file"):
        pol = {**info["polaroid"], "img": url(wd / info["polaroid_file"])}
    logo = None
    if info.get("logo_img") and Path(info["logo_img"]).is_file():
        logo = {"img": url(info["logo_img"]), "pos": info.get("logo_pos", "br"),
                "op": max(0.1, min(1.0, info.get("logo_op", 0.85))), "size": max(0.06, min(0.5, info.get("logo_size", 0.2)))}
    ass = "\n".join(info["head"] + info["events"]) + "\n"
    fams = set(_re.findall(r"\\fn([^\\}]+)", ass)) | {st["font"]}
    fonts = []
    for f in sorted(fams):
        fonts += [url(x) for x in font_files(f.strip())]
    return {"W": W, "H": H, "total": total, "ass": ass, "fonts": fonts, "base": info["base"],
            "boxes": {c: [[cs_ms(a) / 1000, cs_ms(b) / 1000] for a, b in w] for c, w in info["boxes"].items()},
            "beats": [round(x, 3) for x in info.get("beats") or []] if info.get("beat_fx") else [],
            "vig_top": bool((info.get("fx") or {}).get("vignette") and _covering(info["events"], total)),
            "flicker": info["flicker"], "vhs": info["vhs"], "fx": info.get("fx") or {},
            "grad": info.get("grad") if not items else None,
            "bg": {"items": items, "shots": [[s[0], min(s[1], 1e6), s[2], s[3]] for s in shots or [(0, 1e6, 0, 0)]],
                   "dim": max(0.0, min(0.9, float(info.get("bg_dim", 0.45)))), "grade": info.get("grade") or "",
                   "trans": info.get("bg_trans") or "cut", "ken": bool(info.get("kenburns", True))} if items else None,
            "disc": disc, "pol": pol, "logo": logo}


_LEVELS, _VMETA = {}, {}


def _covering(events, total):
    """Чи є під текстом графіка на весь ролик (смуги, тло шаблону): тоді віньєтка лежить над нею, а не під нею."""
    for line in events:
        try:
            a, b = _event_span(line)
            if int(line.split(":", 1)[1].split(",", 1)[0]) <= 3 and a <= 0.001 and b >= total - 0.05:
                return True
        except Exception:
            continue
    return False


def render_overlay(project, out_path, workdir, on_progress=None, group=None):
    """Прозоре відео лише з текстом і графікою (без фону і звуку) — MOV ProRes 4444 з альфа-каналом,
    щоб накласти поверх свого відео в CapCut, Premiere чи DaVinci."""
    import subprocess
    st = {**LYRIC_DEFAULTS, **(project.get("lyric") or {})}
    st.update(drops=False, flicker=False, grunge=False, bg_media="", bg_list=[], bg_anim="", endcard=False)  # тло й плівкові ефекти без фону не мають сенсу
    W, H, _ = LYRIC_FORMATS.get(project.get("format", "vertical"), LYRIC_FORMATS["vertical"])
    start, total = E.song_span(project) if project.get("song") else (0.0, float(project["song_duration"]))
    wd = Path(workdir)
    if project.get("song") and (st.get("sticker", True) or st.get("wave_bar")):
        st["_levels"] = music_levels(project, start, total)
    write_lyric_ass(project.get("phrases", []), total, W, H, st, wd / "lyric.ass",
                    wm=project.get("style"), seed=_seed(project), native=True)
    fonts = ":fontsdir=fonts" if E._copy_fonts(workdir) else ""
    frames = max(1, int(round(total * 30)))
    cmd = [E.FFMPEG, "-y", "-v", "error", "-progress", "pipe:1", "-nostats", "-f", "lavfi",
           "-i", f"color=c=black@0.0:s={W}x{H}:r=30:d={total + 0.1:.3f},format=rgba",
           "-vf", f"subtitles=filename=lyric.ass{fonts}:alpha=1", "-frames:v", str(frames),
           "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le", "-vendor", "apl0", "-an",
           str(Path(out_path).resolve())]
    p = subprocess.Popen([str(c) for c in cmd], cwd=wd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, creationflags=E.NO_WINDOW)
    if group is not None:
        group.procs.append(p)
    for line in p.stdout:
        if line.startswith("frame=") and on_progress:
            try:
                on_progress(min(0.99, int(line.split("=")[1]) / frames))
            except ValueError:
                pass
    err = p.stderr.read()
    if p.wait() != 0:
        raise RuntimeError("FFmpeg не зміг зробити прозоре відео:\n" + err[-1500:])
    return out_path
