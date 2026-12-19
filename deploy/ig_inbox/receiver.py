"""Single-worker signed Instagram inbox. Persist before ACK, never log bodies."""
import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import time
from contextlib import closing

import httpx
from fastapi import FastAPI, Request, Response

DB = os.path.join(os.getenv("STATE_DIRECTORY", "/var/lib/oisha-ig"), "inbox.db")
PATH = "/api/instagram/webhook"
TARGET = "http://127.0.0.1:8080" + PATH
HEADER = "X-Hub-Signature-256"
log = logging.getLogger("uvicorn.error")
app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)


def query(sql, args=()):
    with closing(sqlite3.connect(DB, timeout=3)) as db, db:
        return db.execute(sql, args).fetchone()


def init():
    query("""CREATE TABLE IF NOT EXISTS inbox(
        digest TEXT PRIMARY KEY, created INTEGER, body BLOB, sig TEXT, state TEXT)""")
    query("UPDATE inbox SET state='uncertain' WHERE state='sending'")


def enqueue(raw, sig):
    data = json.loads(raw)
    entries = data.get("entry", [])
    fields = {c.get("field") for e in entries for c in e.get("changes", [])}
    count = sum(len(e.get("messaging", [])) for e in entries)
    digest = hashlib.sha256(raw).hexdigest()
    query("INSERT OR IGNORE INTO inbox VALUES(?,?,?,?,'ready')",
          (digest, int(time.time()), raw, sig))
    log.info("ig event=%s messaging=%d messages=%s comments=%s standby=%s",
             digest[:12], count, "messages" in fields, "comments" in fields,
             any(e.get("standby") for e in entries))


@app.post(PATH)
async def receive(request: Request):
    from src.services.core.instagram.webhook_verifier import verify_signature
    raw = await request.body()
    sig = request.headers.get(HEADER, "")
    if not verify_signature(raw, sig):
        return Response(status_code=403)
    try:
        enqueue(raw, sig)
    except (ValueError, TypeError, AttributeError):
        return Response(status_code=400)
    return {"status": "queued"}


@app.get(PATH)
async def challenge(request: Request):
    from src.api.routes.instagram_routes import instagram_webhook_verify
    return await instagram_webhook_verify(request)


async def drain(client):
    now = int(time.time())
    query("DELETE FROM inbox WHERE created <= ?", (now - 86400,))
    row = query("SELECT digest, body, sig FROM inbox WHERE state='ready' ORDER BY rowid LIMIT 1")
    if not row:
        return 1
    key, raw, sig = row
    query("UPDATE inbox SET state='sending' WHERE digest=?", (key,))
    try:
        result = await client.post(TARGET, content=raw, headers={
            HEADER: sig, "Content-Type": "application/json", "Host": "oisha.jonbranding.uz",
            "X-Forwarded-Proto": "https"})
        if result.status_code == 503:
            state = "ready"
        elif result.status_code == 200 and result.json() == {"status": "ok"}:
            state = "acked"
        else:
            state = "uncertain"
    except (httpx.ConnectError, httpx.ConnectTimeout):
        state = "ready"
    except (httpx.HTTPError, ValueError):
        state = "uncertain"
    if state == "acked":
        query("UPDATE inbox SET state='acked',body=NULL,sig=NULL WHERE digest=?", (key,))
    else:
        query("UPDATE inbox SET state=? WHERE digest=?", (state, key))
    log.info("ig event=%s state=%s", key[:12], state)
    return 5 if state == "ready" else 0


async def worker():
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        while True:
            try:
                delay = await drain(client)
            except sqlite3.Error:
                log.exception("ig queue database failure")
                delay = 5
            await asyncio.sleep(delay)


@app.on_event("startup")
async def start():
    from src.services.core.instagram.webhook_verifier import verify_signature
    from src.settings import settings
    if not settings.META_APP_SECRET or not callable(verify_signature):
        raise RuntimeError("Instagram signature verification unavailable")
    init()
    app.state.worker = asyncio.create_task(worker())
