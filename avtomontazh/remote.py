# -*- coding: utf-8 -*-
"""Автомонтаж — «Телефон як пульт» (Н30).
Окремий маленький сервер у домашній мережі: з телефона видно, що зараз робиться і що в черзі,
можна запустити чергу і забрати готові ролики просто на телефон. Без ключа з QR-коду — нічого не відкривається."""
import secrets
import socket
import mimetypes
from core import *
from production import list_outputs
from rqueue import QUEUE, queue_state, queue_save, ensure_queue_runner
from server import Handler, QuietServer

MODULE_VERSION = "112"
REMOTE = {"server": None, "port": 0, "token": "", "ip": ""}


def lan_ip():
    """Адреса комп'ютера в домашній мережі (пакет нікуди не надсилається — лише вибір мережевої карти)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


def remote_token(new=False):
    st = load_settings()
    tok = st.get("remote_token")
    if new or not tok:
        tok = secrets.token_urlsafe(9)
        set_setting("remote_token", tok)
    return tok


def remote_url():
    if not REMOTE["server"]:
        return ""
    return f"http://{REMOTE['ip']}:{REMOTE['port']}/m?k={REMOTE['token']}"


def start_remote():
    if REMOTE["server"]:
        return remote_url()
    want = int(load_settings().get("remote_port") or os.environ.get("AVT_REMOTE_PORT") or 8765)
    srv = None
    for p in (want, want + 1, want + 2, 0):
        try:
            srv = QuietServer(("0.0.0.0", p), RemoteHandler)
            break
        except OSError:
            continue
    if not srv:
        raise RuntimeError("Не вдалось відкрити пульт: зайнятий порт")
    REMOTE.update(server=srv, port=srv.server_address[1], token=remote_token(), ip=lan_ip())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log(f"Пульт для телефона: {remote_url()}")
    return remote_url()


def stop_remote():
    srv = REMOTE.get("server")
    REMOTE["server"] = None
    if srv:
        threading.Thread(target=lambda: (srv.shutdown(), srv.server_close()), daemon=True).start()


def remote_payload():
    with LOCK:
        busy, stage, msg, prog = JOB.get("busy"), JOB.get("stage"), JOB.get("message", ""), JOB.get("progress", 0)
    q = queue_state()
    outs = list_outputs()[:24]
    REMOTE["files"] = {o["video"].split("/")[-1]: o["path"] for o in outs}
    return {"busy": bool(busy), "stage": stage or "", "message": msg, "progress": prog,
            "queue": [{"title": (i.get("title") or "Ролик") + (f" · {i['template']}" if i.get("template") else ""), "status": i["status"]}
                      for i in q["items"]],
            "waiting": sum(1 for i in q["items"] if i["status"] == "waiting"), "running": bool(q["running"]),
            "start_at_text": q.get("start_at_text", ""),
            "videos": [{"id": o["video"].split("/")[-1], "title": o["title"], "time": o["time"], "size": o["size"],
                        "thumb": o["thumb"].split("/")[-1] if o["thumb"] else ""} for o in outs]}


class RemoteHandler(Handler):
    """Лише сторінка пульта і кілька запитів — решта програми з мережі недоступна."""

    def foreign(self):
        return False

    def _ok(self, q):
        k = (q.get("k") or [""])[0]
        if not k:
            ck = self.headers.get("Cookie") or ""
            m = re.search(r"avt_k=([\w-]+)", ck)
            k = m.group(1) if m else ""
        return bool(REMOTE["token"]) and secrets.compare_digest(k.encode("utf-8", "replace"), REMOTE["token"].encode())

    def do_GET(self):
        from urllib.parse import parse_qs
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if not self._ok(q):
            body = "<meta name=viewport content='width=device-width'><p style='font:18px sans-serif;padding:20px'>Відскануй QR-код у програмі (Налаштування → Телефон як пульт).</p>".encode()
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        try:
            if u.path in ("/m", "/m/"):
                body = MOBILE_HTML.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Set-Cookie", f"avt_k={REMOTE['token']}; Path=/; SameSite=Strict; Max-Age=31536000")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return self.wfile.write(body)
            if u.path == "/m/state":
                return self.send_json(remote_payload())
            if u.path.startswith("/m/v/") or u.path.startswith("/m/t/") or u.path.startswith("/m/d/"):
                fid = u.path.split("/")[3]
                info = FILES.get(fid)
                if not info:
                    return self.send_error(404)
                f = Path(info["path"])
                try:                                    # лише файли з папки роликів
                    f.resolve().relative_to(OUT_DIR.resolve())
                except ValueError:
                    return self.send_error(403)
                if u.path.startswith("/m/d/"):
                    return self._download(f)
                return self.send_media(f)
        except (BrokenPipeError, ConnectionResetError):
            return
        return self.send_error(404)

    def _download(self, f):
        size = f.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(str(f))[0] or "video/mp4")
        self.send_header("Content-Length", str(size))
        from urllib.parse import quote
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(f.name)}")
        self.end_headers()
        with open(f, "rb") as fh:
            shutil.copyfileobj(fh, self.wfile, 1024 * 1024)

    def do_POST(self):
        from urllib.parse import parse_qs
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        if not self._ok(parse_qs(u.query)) or not 0 <= n <= 65536:       # чуже не читаємо в пам'ять узагалі
            self.close_connection = True
            return self.send_error(403)
        self._body = self.rfile.read(n) if n else b""
        if u.path == "/m/queue/start":
            QUEUE["start_at"] = 0
            queue_save()
            ensure_queue_runner()
            return self.send_json({"ok": True})
        if u.path == "/m/cancel":
            cancel_job()
            return self.send_json({"ok": True})
        return self.send_error(404)


MOBILE_HTML = r"""<!DOCTYPE html><html lang="uk"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>Автомонтаж — пульт</title>
<meta name="theme-color" content="#16214a">
<style>
:root{--card:rgba(24,34,74,.72);--ln:rgba(164,187,255,.14);--chip:#0c1330;--tx:#f2f5ff;--mut:#a3b0d8;--acc:#4d6fff;--ok:#46d08a;--bad:#ff6b7a}
*{box-sizing:border-box}html{background:#101836}body{margin:0;min-height:100vh;background:radial-gradient(90% 40% at 50% 104%,rgba(214,140,80,.30),transparent 70%),radial-gradient(80% 40% at 85% -6%,rgba(96,130,255,.38),transparent 70%),linear-gradient(180deg,#16214a,#101836 60%,#141a36);color:var(--tx);font:15px/1.4 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding:max(14px,env(safe-area-inset-top)) 14px 40px}
h1{font-size:22px;font-weight:650;letter-spacing:-.02em;margin:6px 2px 16px;display:flex;align-items:center;gap:11px}h1 i{width:34px;height:34px;border-radius:12px;background:radial-gradient(circle at 28% 18%,#b9c8ff,#4d6fff 52%,#26348f);box-shadow:0 8px 20px -6px #4d6fff;display:inline-block}
h1 span{background:linear-gradient(95deg,#7d97ff,#dfe6ff 46%,#fff 78%);-webkit-background-clip:text;background-clip:text;color:transparent}
.card{background:var(--card);border:1px solid var(--ln);border-radius:24px;padding:16px;margin-bottom:14px}
.sh{font-size:15px;font-weight:600;margin-bottom:8px}
.bar{height:12px;border-radius:99px;background:rgba(242,245,255,.13);overflow:hidden;margin-top:10px}.bar b{display:block;height:100%;border-radius:99px;background:repeating-linear-gradient(112deg,#a6b7ff 0 4px,#6d88ff 4px 9px);transition:width .5s}
button,a.btn{font:inherit;font-weight:500;border:1px solid var(--ln);border-radius:99px;padding:11px 18px;background:var(--chip);color:var(--tx)}button.p,a.btn{background:linear-gradient(180deg,#718cff,#4d6fff 46%,#4159dc);border-color:transparent;color:#fff;font-weight:600;box-shadow:0 9px 24px -10px #4d6fff,inset 0 1px 0 rgba(255,255,255,.35)}
.row{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
.q{display:flex;justify-content:space-between;gap:12px;padding:9px 0;border-top:1px solid var(--ln);font-size:14px;color:var(--tx)}.q:first-of-type{border:0}
.st{color:var(--mut);flex:none}.st.done{color:var(--ok)}.st.error{color:var(--bad)}.st.running{color:#8fa5ff}
.v{display:grid;grid-template-columns:64px 1fr;gap:12px;padding:11px 0;border-top:1px solid var(--ln);align-items:center}.v:first-of-type{border:0}
.v img{width:64px;height:100px;object-fit:cover;border-radius:14px;background:#000}.v b{display:block;font-size:14.5px;font-weight:600;color:var(--tx);word-break:break-word}
.v small{color:var(--mut)}.v .row{margin-top:8px}.v button,.v a{padding:8px 13px;font-size:13px}
a.btn{display:inline-block;text-decoration:none}
video{width:100%;border-radius:18px;margin-top:10px;background:#000;max-height:70vh}
.mut{color:var(--mut);font-size:13px}
</style></head><body>
<h1><i></i><span>Автомонтаж</span></h1>
<div class="card"><div class="sh">Зараз</div><div id="now">…</div><div class="bar" id="bar" hidden><b id="barb" style="width:0"></b></div>
<div class="row" id="nowBtns"></div></div>
<div class="card"><div class="sh">Черга</div><div id="q" class="mut">порожня</div><div class="row" id="qBtns"></div></div>
<div class="card"><div class="sh">Готові ролики</div><div id="vids" class="mut">ще немає</div></div>
<p class="mut">Сторінка оновлюється сама. Телефон і комп'ютер мають бути в одній мережі Wi-Fi.</p>
<script>
const $=s=>document.querySelector(s);const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]);
const ST={waiting:'чекає',running:'робиться',done:'готово',error:'помилка',cancelled:'скасовано'};
const mb=n=>(n/1048576).toFixed(1)+' МБ';
const ago=t=>{const s=Date.now()/1000-t;return s<90?'щойно':s<3600?Math.round(s/60)+' хв тому':s<86400?Math.round(s/3600)+' год тому':new Date(t*1000).toLocaleDateString('uk')};
let open_=null,last='';
async function post(u){await fetch(u,{method:'POST',body:'{}'});tick()}
async function tick(){
  try{const r=await (await fetch('/m/state',{cache:'no-store'})).json();
    $('#now').textContent=r.busy?(r.message||'Робиться ролик…'):'Нічого не робиться';
    $('#bar').hidden=!r.busy;$('#barb').style.width=Math.round((r.progress||0)*100)+'%';
    $('#nowBtns').innerHTML=r.busy?'<button id="cnc">Скасувати</button>':'';
    if(r.busy)$('#cnc').onclick=()=>{if(confirm('Скасувати поточний ролик?'))post('/m/cancel')};
    $('#q').innerHTML=r.queue.length?r.queue.slice(-12).map(i=>`<div class="q"><span>${esc(i.title)}</span><span class="st ${i.status}">${ST[i.status]||i.status}</span></div>`).join(''):'порожня';
    $('#qBtns').innerHTML=r.waiting&&!r.running?`<button class="p" id="qs">▶ Почати чергу${r.start_at_text?' зараз (а не о '+r.start_at_text+')':''}</button>`:'';
    if($('#qs'))$('#qs').onclick=()=>post('/m/queue/start');
    const sig=r.videos.map(v=>v.id).join();
    if(sig!==last){last=sig;
      $('#vids').innerHTML=r.videos.length?r.videos.map(v=>`<div class="v"><img loading="lazy" src="${v.thumb?'/m/t/'+v.thumb:''}" alt="">
        <div><b>${esc(v.title)}</b><small>${ago(v.time)} · ${mb(v.size)}</small>
        <div class="row"><button data-p="${v.id}">▶ Дивитись</button><a class="btn" href="/m/d/${v.id}">⬇ На телефон</a></div><div id="pl_${v.id}"></div></div></div>`).join(''):'ще немає';
      document.querySelectorAll('[data-p]').forEach(b=>b.onclick=()=>{const id=b.dataset.p,box=$('#pl_'+id);
        if(open_&&open_!==id){const o=$('#pl_'+open_);if(o)o.innerHTML=''}
        if(box.innerHTML){box.innerHTML='';open_=null;return}
        box.innerHTML=`<video src="/m/v/${id}" controls playsinline autoplay></video>`;open_=id;});
    }
  }catch(e){$('#now').textContent='Немає зв\'язку з комп\'ютером…'}
}
tick();setInterval(tick,3000);
</script></body></html>"""
