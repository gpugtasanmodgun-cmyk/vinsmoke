# -*- coding: utf-8 -*-
# VINSMOKE web (Render: python web.py)  ต้องตั้ง SYNC_KEY, OWNER_PASSWORD, IT_PASSWORD
import asyncio, hmac, os, secrets, tempfile, time
from aiohttp import web, ClientSession

DIR = os.path.dirname(os.path.abspath(__file__))
MUSIC = os.path.join(tempfile.gettempdir(), "vinsmoke_music")
TEXT = ("tagline_th", "tagline_en", "server_th", "server_en", "gang_th", "gang_en")
S = {"members": [], "updated": 0, "ready": False,
     "content": {"ver": 0, "music": 0, "mime": "", "invite": "", "bots": True, "gmode": "members", "gallery": [],
                 **{k: "" for k in TEXT}}}
TOKENS, FAILS = {}, []
if os.path.exists(MUSIC):
    os.remove(MUSIC)

def same(a, b):
    return bool(b) and hmac.compare_digest(a.encode(), b.encode())

def deny(status, msg):
    return web.json_response({"error": msg}, status=status)

def bot_ok(req):
    return same(req.headers.get("X-Sync-Key", ""), os.getenv("SYNC_KEY", ""))

def admin_error(req):
    if TOKENS.get(req.headers.get("X-Token", ""), 0) < time.time():
        return deny(401, "login")
    if not S["ready"]:   # กันบันทึกทับข้อมูลที่บอทยังไม่ได้กู้คืน
        return deny(409, "wait")

async def state(req):
    c = {k: v for k, v in S["content"].items() if k != "gallery"}
    return web.json_response({**S, "content": c})

async def gallery(req):
    return web.json_response(S["content"].get("gallery", []))

async def login(req):
    now = time.time()
    FAILS[:] = [t for t in FAILS if now - t < 600]
    if len(FAILS) >= 10:
        return deny(429, "locked")
    pw = str((await req.json()).get("password", ""))
    ok = [same(pw, p) for p in (os.getenv("OWNER_PASSWORD", ""), os.getenv("IT_PASSWORD", "")) if len(p) >= 8]
    if not any(ok):
        FAILS.append(now)
        await asyncio.sleep(1)
        return deny(401, "password")
    token = secrets.token_urlsafe(32)
    TOKENS[token] = now + 7200
    return web.json_response({"token": token})

async def save(req):
    if err := admin_error(req):
        return err
    body, c = await req.json(), S["content"]
    for k in TEXT:
        c[k] = str(body.get(k, ""))[:3000]
    link = str(body.get("invite", "")).strip()
    ok = link.startswith(("https://discord.gg/", "https://discord.com/invite/"))
    if link and not ok:
        return deny(400, "invite")
    if body.get("gmode") in ("members", "custom"):
        c["gmode"] = body["gmode"]
    g = body.get("gallery")
    if isinstance(g, list):
        c["gallery"] = [x for x in g if isinstance(x, str) and x.startswith("data:image/") and len(x) < 150000][:12]
    c.update(invite=link, bots=bool(body.get("bots")), ver=time.time())
    if body.get("remove_music"):
        c.update(music=0, mime="")
        if os.path.exists(MUSIC):
            os.remove(MUSIC)
    return web.json_response({k: v for k, v in c.items() if k != "gallery"})

async def upload(req):
    if err := admin_error(req):
        return err
    data = await req.read()
    if not req.content_type.startswith("audio/") or not data:
        return deny(400, "audio")
    with open(MUSIC, "wb") as f:
        f.write(data)
    S["content"].update(music=int(time.time()), mime=req.content_type, ver=time.time())
    return web.json_response(S["content"])

async def music(req):
    if not os.path.exists(MUSIC):
        return deny(404, "none")
    return web.FileResponse(MUSIC, headers={"Content-Type": S["content"]["mime"],
                                            "X-Content-Type-Options": "nosniff"})

async def sync(req):
    if not bot_ok(req):
        return deny(401, "key")
    body = await req.json()
    saved = body.get("content")
    if saved and saved.get("ver", 0) > S["content"]["ver"]:
        S["content"].update(saved)
    S.update(members=body["members"], updated=int(time.time()), ready=True)
    c = S["content"]
    need = bool(c["music"]) and not os.path.exists(MUSIC) and body.get("have") == c["music"]
    return web.json_response({"content": c, "need_music": need})

async def restore(req):
    if not bot_ok(req):
        return deny(401, "key")
    with open(MUSIC, "wb") as f:
        f.write(await req.read())
    return web.json_response({"ok": True})

def file(name):
    async def handler(req):
        return web.FileResponse(os.path.join(DIR, name))
    return handler

# ---------- ยืนยันตัวตน: เว็บรับคำขอ แล้วบอท (รันที่เครื่อง) มาดึงไปตรวจและให้ยศ ----------
V = {"app_id": "", "seen": 0, "jobs": {}, "queue": [], "hits": []}
V_NEW = asyncio.Event()

def bot_online():
    return time.time() - V["seen"] < 40

async def v_config(req):
    return web.json_response({"client_id": V["app_id"] if bot_online() else ""})

async def v_submit(req):
    now = time.time()
    V["hits"] = [t for t in V["hits"] if now - t < 60]
    V["jobs"] = {k: j for k, j in V["jobs"].items() if now - j["at"] < 180}
    if len(V["hits"]) >= 60:
        return deny(429, "busy")
    if not bot_online():
        return deny(503, "offline")
    try:
        body = await req.json()
        token, guild = str(body["token"]), str(body["guild"])
    except Exception:
        return deny(400, "expired")
    if not (guild.isdigit() and len(guild) <= 20 and 10 <= len(token) <= 200):
        return deny(400, "expired")
    V["hits"].append(now)
    jid = secrets.token_urlsafe(24)
    V["jobs"][jid] = {"at": now, "state": "wait"}
    V["queue"].append({"id": jid, "token": token, "guild": guild})
    V_NEW.set()
    return web.json_response({"id": jid})

async def v_status(req):
    job = V["jobs"].get(req.query.get("id", ""))
    if not job:
        return deny(404, "expired")
    return web.json_response({k: v for k, v in job.items() if k != "at"})

async def v_bot(req):
    if not bot_ok(req):
        return deny(401, "key")
    body = await req.json()
    V.update(app_id=str(body.get("app_id", "")), seen=time.time())
    for r in body.get("results", []):
        if job := V["jobs"].get(r.get("id")):
            job.update({k: r[k] for k in ("state", "name", "avatar") if k in r})
    if not V["queue"]:
        V_NEW.clear()
        try:
            await asyncio.wait_for(V_NEW.wait(), 20)
        except asyncio.TimeoutError:
            pass
    V["seen"] = time.time()
    jobs, V["queue"] = [j for j in V["queue"] if j["id"] in V["jobs"]], []
    return web.json_response({"jobs": jobs})

STATIC = [web.get("/" + n, file(n)) for n in
          ("logo.png", "icon.png", "banner.jpg", "poster.jpg") if os.path.exists(os.path.join(DIR, n))]

async def keepalive(app):
    url = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
    async def loop():
        async with ClientSession() as s:
            while url:
                await asyncio.sleep(600)
                try:
                    async with s.get(url + "/ping") as r:
                        print("ping", r.status, flush=True)
                except Exception as e:
                    print("ping error", type(e).__name__, flush=True)
    task = asyncio.create_task(loop())
    yield
    task.cancel()

async def ping(req):
    return web.Response(text="pong")

app = web.Application(client_max_size=12 * 1024 * 1024)
app.add_routes([
    web.get("/", file("index.html")), *STATIC, web.get("/api/members", state), web.get("/api/gallery", gallery),
    web.get("/api/music", music), web.get("/ping", ping),
    web.post("/api/login", login), web.post("/api/admin/save", save),
    web.post("/api/admin/music", upload), web.post("/api/sync", sync),
    web.post("/api/music-restore", restore),
    web.get("/api/verify/config", v_config), web.post("/api/verify", v_submit),
    web.get("/api/verify/status", v_status), web.post("/api/verify/bot", v_bot)])
app.cleanup_ctx.append(keepalive)
web.run_app(app, host="0.0.0.0", port=int(os.getenv("PORT", "10000")))
