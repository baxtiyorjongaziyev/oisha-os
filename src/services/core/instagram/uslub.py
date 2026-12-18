"""One requested brand checklist per Instagram user, without a subscription gate."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone

import requests

from src.services.core.instagram import follow_gate_store as store
from src.services.core.instagram.graph_version import graph_base

START = datetime(2026, 12, 18, 11, 31, tzinfo=timezone.utc)
CHECKLIST = """Vaʼda qilgan beshta savolim. Instagram sahifangiz, qadoq va reklamangizni yonma-yon qoʻyib koʻring.

1. Logotipni berkitsangiz, uchalasida ham sizni eslatadigan qaysi detal qoladi?
2. Bir xil asosiy ranglarni koʻryapsizmi?
3. Sarlavhalarda bir xil shrift ishlatilganmi?
4. Suratlarni yonma-yon qoʻysangiz, yorugʻligi va ranglari bir-biriga mosmi?
5. Yangi mahsulot chiqarsangiz, uni avvalgilari bilan bogʻlab turadigan qaysi belgini saqlaysiz?

Endi eng koʻp farq qilgan bitta joyni tanlang. Masalan, qadoqdagi naqshni keyingi postingizda ham ishlatib koʻring."""


def matches(text: str) -> bool:
    return bool(re.fullmatch(r"[^\w@#]*(?:uslub|услуб)[^\w@#]*", text or "", re.IGNORECASE))


def _creation_time(comment_id, token):
    if not str(comment_id).isdecimal():
        return None
    try:
        response = requests.get(
            f"{graph_base()}/{comment_id}", params={"fields": "timestamp"},
            headers={"Authorization": f"Bearer {token}"}, timeout=10,
        )
        if response.ok:
            return response.json().get("timestamp")
    except (requests.RequestException, ValueError):
        return None
    return None


async def deliver(comment_id, user_id, timestamp, token, post):
    if not comment_id or not user_id or not token:
        return "held"
    if timestamp is None:
        timestamp = await asyncio.to_thread(_creation_time, comment_id, token)
    from src.services.core.instagram.comment_ai import is_recent, parse_time
    if not is_recent(timestamp) or parse_time(timestamp) < START:
        return "held"
    key = f"uslub:v1:{user_id}"
    attempt_key = f"uslub:attempt:{comment_id}"
    if not await asyncio.to_thread(store.claim_checklist, key, attempt_key):
        return "held"
    sent = await asyncio.to_thread(
        post, {"comment_id": comment_id}, {"text": CHECKLIST}, token, "uslub"
    )
    await asyncio.to_thread(store.finish_checklist, key, attempt_key, sent)
    return "sent" if sent else "failed"
