# -*- coding: utf-8 -*-
"""Готує latest.json для нової версії.

  1. Збільшити номер збірки (MODULE_VERSION у всіх файлах, APP_VERSION у core.py) і, якщо треба, APP_NAME («1.0.1»).
  2. Записати новини в ui/index.html (NEWS) і зробити коміт з файлами програми.
  3. python tools/release.py <40-значний хеш того коміту> — новини беруться з ui/index.html; latest.json — окремим комітом.

Номер збірки лише зростає (112, 113…): за ним програма розуміє, що вийшло нове. Назву «1.0.0» бачить людина.
"""
import datetime
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "avtomontazh"
EXT = {".cs", ".dll", ".manifest", ".bat", ".py", ".html", ".ttf", ".otf", ".png", ".ico", ".txt", ".md", ".json", ".css", ".js"}     # як UPD_EXT в extras.py


def main(commit):
    core = (APP / "core.py").read_text(encoding="utf-8")
    build = re.search(r'APP_VERSION = .*or "(\d+)"', core)[1]
    name = re.search(r'APP_NAME = .*or "([\d.]+)"', core)[1]
    for f in APP.glob("*.py"):
        t = f.read_text(encoding="utf-8")
        compile(t, str(f), "exec")
        for pat, want in ((r'^MODULE_VERSION = "(.+?)"', build), (r'^APP_NAME = "(.+?)"', name)):
            for v in re.findall(pat, t, re.M):
                assert v == want, f"{f.name}: {v} замість {want}"
    assert f'!= "{build}":' in core, "core.py: перевірка версій модулів"
    old = json.loads((ROOT / "latest.json").read_text(encoding="utf-8"))
    assert int(old["version"]) <= int(build), "номер збірки має зростати"
    files = {}
    names = subprocess.run(["git", "-c", "core.quotepath=off", "ls-tree", "-r", "--name-only", commit, "avtomontazh/"], cwd=ROOT, capture_output=True, text=True, check=True, encoding="utf-8").stdout.split("\n")
    for n in sorted(x for x in names if x):               # вміст — саме з коміту: його й завантажить програма
        b = subprocess.run(["git", "show", f"{commit}:{n}"], cwd=ROOT, capture_output=True, check=True).stdout
        assert (ROOT / n).read_bytes() == b, f"{n} відрізняється від коміту"
        assert Path(n).suffix.lower() in EXT and "__pycache__" not in n, f"{n}: такий файл встановлені програми не приймуть"
        files[n[len("avtomontazh/"):]] = {"sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}
    ui = (APP / "ui/index.html").read_text(encoding="utf-8")
    block = re.search(r"const NEWS = \[\n(.*?)\n  \];", ui, re.S)[1]
    news = [[a.replace("\\'", "'"), b.replace("\\'", "'").rstrip(".") + "."] for a, b in re.findall(r"\['((?:[^'\\]|\\.)*)', '((?:[^'\\]|\\.)*)'\]", block)]
    assert news, "немає новин"
    day = datetime.date.today().isoformat()
    hist = [h for h in old["history"] if h["version"] != build]
    gone = [r for r in old["files"] if r not in files]
    new = {**old, "version": build, "name": name, "date": day, "commit": commit, "files": files,
           "remove": sorted(set(old.get("remove") or []) - set(files) | set(gone)),
           "history": [{"version": build, "name": name, "date": day, "news": news}] + hist}
    (ROOT / "latest.json").write_text(json.dumps(new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{name} (збірка {build}): файлів {len(files)}, новин {len(news)}")


if __name__ == "__main__":
    main(sys.argv[1])
