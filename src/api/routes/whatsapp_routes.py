"""WhatsApp Cloud API webhook (Meta) -> amoCRM chat bridge."""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse

from src.services.core.crm.wa_amo_bridge import cloud_api

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])
logger = logging.getLogger(__name__)
_bg_tasks: set = set()


@router.get("/webhook")
async def whatsapp_webhook_verify(request: Request):
    """Meta webhook verification handshake."""
    params = request.query_params
    mode = params.get("hub.mode", "")
    token = params.get("hub.verify_token", "")
    challenge = params.get("hub.challenge", "")
    expected = cloud_api.verify_token()
    if expected and mode == "subscribe" and token == expected:
        return PlainTextResponse(content=challenge)
    return PlainTextResponse(status_code=403, content="Verification token mismatch")


async def _process(body: dict) -> None:
    try:
        from src.services.core.crm.tg_amo_bridge import runtime
        from src.services.core.crm.wa_amo_bridge import bridge

        amojo = runtime.get_amojo()
        if amojo is None or not amojo.scope_id:
            logger.warning("[WA-AMO] amoJo channel not ready; WhatsApp message not forwarded")
            return
        await bridge.handle_webhook(body, amojo, runtime.get_store())
    except Exception as exc:
        logger.error("[WA-AMO] webhook processing failed: %s", type(exc).__name__)


@router.post("/webhook")
async def whatsapp_webhook(request: Request):
    raw = await request.body()
    if not cloud_api.verify_signature(raw, request.headers.get("X-Hub-Signature-256", "")):
        return PlainTextResponse(status_code=403, content="Invalid signature")
    if not cloud_api.enabled():
        return {"status": "ignored"}
    try:
        body = json.loads(raw)
    except ValueError:
        return PlainTextResponse(status_code=400, content="Invalid JSON")
    task = asyncio.create_task(_process(body))
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return {"status": "ok"}
