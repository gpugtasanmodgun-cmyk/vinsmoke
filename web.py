# -*- coding: utf-8 -*-
# เว็บรายชื่อแก๊ง VINSMOKE (รันบน Render ด้วยคำสั่ง: python web.py)
import os as _os
import hmac, time
import asyncio
from aiohttp import web, ClientSession, ClientTimeout
_DIR = _os.path.dirname(_os.path.abspath(__file__))
_data = {"server": "VINSMOKE", "members": [], "updated": 0}

async def _index(req):
    return web.FileResponse(_os.path.join(_DIR, "index.html"))

async def _banner(req):
    return web.FileResponse(_os.path.join(_DIR, "banner.jpg"))

async def _logo(req):
    return web.FileResponse(_os.path.join(_DIR, "logo.jpg"))

async def _members(req):
    return web.json_response(_data)

async def _sync(req):
    key = _os.getenv("SYNC_KEY", "")
    if not key or not hmac.compare_digest(req.headers.get("X-Sync-Key", "").encode(), key.encode()):
        return web.json_response({"error": "unauthorized"}, status=401)
    body = await req.json()
    _data.update(server=body["server"], members=body["members"], updated=int(time.time()))
    return web.json_response({"ok": True})

async def _ping(req):
    return web.Response(text="pong")

async def _keepalive(app):
    # ยิงปิงเข้า URL สาธารณะของตัวเองทุก 10 นาที (Render พักเว็บเมื่อเงียบ 15 นาที)
    url = _os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")

    async def loop():
        async with ClientSession(timeout=ClientTimeout(total=60)) as session:
            while True:
                await asyncio.sleep(600)
                try:
                    async with session.get(url + "/ping") as r:
                        print(f"ping {r.status}", flush=True)
                except Exception as e:
                    print(f"ping error: {type(e).__name__}", flush=True)

    task = asyncio.create_task(loop()) if url else None
    yield
    if task:
        task.cancel()

_app = web.Application(client_max_size=8 * 1024 * 1024)
_app.add_routes([web.get("/", _index), web.get("/banner.jpg", _banner),
                 web.get("/api/members", _members), web.post("/api/sync", _sync),
                 web.get("/ping", _ping), web.get("/logo.jpg", _logo)])
_app.cleanup_ctx.append(_keepalive)
web.run_app(_app, host="0.0.0.0", port=int(_os.getenv("PORT", "10000")))
