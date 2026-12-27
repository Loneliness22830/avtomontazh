# -*- coding: utf-8 -*-
"""
Автомонтаж — друга половина встановлення. Запускає AvtomontazhSetup.exe, коли Python і бібліотеки вже на місці:

    runtime\\python.exe -X utf8 setup_tasks.py --models fast|all|none --desktop 1 [--old "попередня папка"] [--drop-old 1]

Збирає вікно програми, ставить WebView2 (якщо немає), перевіряє програму, завантажує моделі, робить ярлики.
Про хід повідомляє рядками «@@{json}»: step (крок), text, p (0–1), warn (не вийшло, але не страшно), error, done.
"""
MODULE_VERSION = "100"
import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

APP = Path(__file__).resolve().parent
(APP / "models" / "hf").mkdir(parents=True, exist_ok=True)       # engine.py побачить папку і спрямує моделі сюди
import build_app as B  # noqa: E402
import engine as E     # noqa: E402

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
HUB = Path(os.environ["HF_HOME"]) / "hub"
# (сховище на HuggingFace, приблизно МБ, назва для людини)
WHISPER = {"small": ("Systran/faster-whisper-small", 486, "модель розпізнавання"),
           "large-v3-turbo": ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", 1620, "точну модель розпізнавання")}
VOICE = ("adefossez/HTDemucs", 84, "модель відділення голосу")
WEBVIEW2 = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"


def tell(**kw):
    print("@@" + json.dumps(kw, ensure_ascii=True), flush=True)


def folder_mb(p):
    n = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                n += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return n / 2 ** 20


# ============================================================ вікно програми ==
def host_code(exe):
    """0 — усе гаразд; 10 — вікно працює, але немає WebView2; інше — exe не запускається."""
    try:
        return subprocess.run([str(exe), "--check"], cwd=str(APP), timeout=60, creationflags=NO_WINDOW).returncode
    except (OSError, subprocess.TimeoutExpired):
        return -1


def window():
    """Збираємо exe тут, на цьому комп'ютері; не вийшло — лишається готовий, який приніс інсталятор."""
    tell(step="check", text="Готую вікно програми…", p=0.05)
    exe, new = APP / "Avtomontazh.exe", APP / "Avtomontazh.new.exe"
    try:
        B.compile_host(APP, new)
        if host_code(new) in (0, 10):
            os.replace(new, exe)
    except Exception as e:
        print("exe:", e, flush=True)
    new.unlink(missing_ok=True)
    code = host_code(exe)
    if code == 10:
        code = webview2(exe)
    if code == 10:
        tell(warn="Не вдалось поставити компонент WebView2, тому програма відкриється у вікні Edge. Його можна поставити пізніше.")
    elif code != 0:
        raise B.Stop(f"Avtomontazh.exe не запускається (код {code}). Можливо, його заблокував антивірус.")


def webview2(exe):
    tell(step="check", text="Ставлю компонент Windows WebView2…", p=0.1)
    from urllib.request import urlopen
    f = APP / "_setup" / "MicrosoftEdgeWebview2Setup.exe"
    f.parent.mkdir(exist_ok=True)
    try:
        with urlopen(os.environ.get("AVT_WEBVIEW2_URL") or WEBVIEW2, timeout=60) as r:
            f.write_bytes(r.read())
        ps = f"$s=Get-AuthenticodeSignature -LiteralPath '{str(f).replace(chr(39), chr(39) * 2)}'; if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {{ exit 1 }}"
        if not B.powershell(ps):
            print("webview2: підпис не підтверджено", flush=True)
            return 10
        subprocess.run([str(f), "/silent", "/install"], timeout=1200, creationflags=NO_WINDOW)
    except Exception as e:
        print("webview2:", e, flush=True)
    return host_code(exe)


# ============================================================ перевірка ==
def verify():
    py = APP / "runtime" / "python.exe"
    bad = []
    for i, m in enumerate(B.LIBS):
        tell(step="check", text=f"Перевіряю бібліотеки: {m.split('.')[0]}…", p=0.15 + 0.5 * i / len(B.LIBS))
        e = B.import_ok(py, APP, m)
        if e:
            bad.append(f"{m}: {e}")
    if bad and not os.environ.get("AVT_SETUP_SOFT"):
        raise B.Stop("Не працюють бібліотеки:\n" + "\n".join(bad))
    if bad:
        print("бібліотеки:", bad, flush=True)
    tell(step="check", text="Збираю пробне відео…", p=0.7)
    res = B.check_build(APP)
    for i in res["test"]:
        print("✓" if i["ok"] else "✗", i["name"], i["msg"], flush=True)
    out = [i["name"] + ": " + i["msg"] for i in res["test"] if not i["ok"] and i["name"] not in ("Моделі", "Місце і пам'ять")]
    if out:
        raise B.Stop("Перевірка програми не пройшла:\n" + "\n".join(out))
    tell(step="check", text="Програма працює", p=1)


# ============================================================ моделі ==
def have(repo, need):
    return any(all((s / n).exists() for n in need) for s in (HUB / ("models--" + repo.replace("/", "--")) / "snapshots").glob("*"))


def copy_old(repo, need, places):
    """Модель уже завантажена раніше (попередня копія програми) — копіюємо її, а не качаємо."""
    name = "models--" + repo.replace("/", "--")
    for p in places:
        src = p / name
        rev = src / "refs" / "main"
        try:
            sha = rev.read_text().strip()
            snap = src / "snapshots" / sha
            if not all((snap / n).exists() for n in need):
                continue
            dst = HUB / name
            tmp = HUB / (name + ".copy")
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.copytree(snap, tmp / "snapshots" / sha)            # посилання перетворюються на самі файли
            (tmp / "refs").mkdir()
            (tmp / "refs" / "main").write_text(sha)
            shutil.rmtree(dst, ignore_errors=True)
            os.replace(tmp, dst)
            return True
        except OSError:
            continue
    return False


def fetch(repo, files):
    from huggingface_hub import snapshot_download
    snapshot_download(repo, allow_patterns=files)


def models(which, old):
    if which == "none":
        return
    todo = [(VOICE, ["htdemucs.yaml", "955717e8.safetensors"], ["htdemucs.yaml", "955717e8.safetensors"])]
    names = ["small"] + (["large-v3-turbo"] if which == "all" else [])
    todo = [(WHISPER[n], ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"], ["config.json", "model.bin"]) for n in names] + todo
    places = [Path(old) / "models" / "hf" / "hub"] if old else []
    places += [Path.home() / ".cache" / "huggingface" / "hub"]
    todo = [t for t in todo if not have(t[0][0], t[2])]
    total, base = sum(t[0][1] for t in todo) or 1, 0
    for (repo, mb, title), files, need in todo:
        tell(step="models", text=f"Беру {title}…", p=base / total)
        if copy_old(repo, need, places):
            base += mb
            continue
        folder, stop = HUB / ("models--" + repo.replace("/", "--")), [False]

        def watch(folder=folder, mb=mb, title=title, base=base, stop=stop):
            t0, was = time.time(), folder_mb(folder)
            while not stop[0]:
                got = max(0.0, folder_mb(folder) - was)
                sp = got / max(1.0, time.time() - t0)
                tell(step="models", text=f"Завантажую {title}: {min(got, mb):.0f} з {mb} МБ" + (f" · {sp:.1f} МБ/с".replace(".", ",") if got > 1 else ""),
                     p=(base + min(got, mb * 0.99)) / total)
                time.sleep(0.7)
        threading.Thread(target=watch, daemon=True).start()
        err = None
        for i in range(3):
            try:
                fetch(repo, files)
                if not have(repo, need):
                    raise OSError("файли моделі не записались на диск")
                err = None
                break
            except Exception as e:
                err = e
                print("модель:", repo, type(e).__name__, str(e)[:300], flush=True)
                time.sleep(3 * (i + 1))
        stop[0] = True
        time.sleep(0.8)
        if err is not None:
            tell(warn=f"Не вдалось завантажити {title}. Вона завантажиться сама під час першого ролика.")
        base += mb
    tell(step="models", text="Моделі на місці", p=1)


# ============================================================ завершення ==
def carry_fonts(old):
    """Свої шрифти з попередньої копії."""
    src = Path(old or "") / "fonts"
    if not old or not src.is_dir():
        return
    for f in src.iterdir():
        if f.suffix.lower() in (".ttf", ".otf") and not (APP / "fonts" / f.name).exists():
            shutil.copy2(f, APP / "fonts" / f.name)


def finish(a):
    tell(step="finish", text="Створюю ярлики…", p=0.2)
    (APP / "installed.txt").write_text(f"Автомонтаж {MODULE_VERSION}\nВстановлено {time.strftime('%d.%m.%Y %H:%M')}\n", encoding="utf-8")
    if not B.shortcuts(APP, desktop=a.desktop):
        tell(warn=f"Ярлик не створився. Програму можна відкрити файлом {APP / 'Avtomontazh.exe'}")
    try:
        B.register(APP)
    except Exception as e:
        print("реєстр:", e, flush=True)
    old = Path(a.old) if a.old else None
    if a.drop_old and old and old.resolve() != APP and (old / "installed.txt").exists() and (old / "app.py").exists():
        tell(step="finish", text="Прибираю попередню копію…", p=0.6)
        shutil.rmtree(old, ignore_errors=True)
        if old.exists():
            tell(warn=f"Попередню копію прибрано не повністю: {old}")
    shutil.rmtree(APP / "_setup", ignore_errors=True)
    tell(step="finish", text="Готово", p=1)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--models", default="fast", choices=("none", "fast", "all"))
    p.add_argument("--desktop", type=int, default=1)
    p.add_argument("--old", default="")
    p.add_argument("--drop-old", type=int, default=0)
    a = p.parse_args()
    try:
        carry_fonts(a.old)
        window()
        verify()
        models(a.models, a.old)
        finish(a)
        tell(done=True)
    except B.Stop as e:
        tell(error=str(e))
        sys.exit(1)
    except Exception:
        tell(error=traceback.format_exc()[-1500:])
        sys.exit(1)


if __name__ == "__main__":
    main()
