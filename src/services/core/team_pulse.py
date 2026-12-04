"""Jamoaning jonli holati: Hamroh "kim nima qilyapti" savoliga faktlar bilan javob berishi uchun.

Manbalar: bugungi Moizvonki qoʻngʻiroqlari, sotuvchilarning bugungi check-in javoblari,
Airtableʼdagi faol loyihalar va Loyihalar guruhidagi oxirgi xabarlar.

Moliya guruhi ataylab yoʻq: bu matn jamoa guruhidagi javobga kiradi, moliya xabarlari
esa u yerga chiqmasligi kerak. Ulanmagan yoki javob bermagan manba tashlab ketiladi.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta
from typing import Any, Optional

logger = logging.getLogger(__name__)

PULSE_TTL_SECONDS = 120.0
SOURCE_TIMEOUT_SECONDS = 8.0
MAX_CHARS = 2400
FEED_LIMIT = 10
SOLID_CALL_SECONDS = 180

_CLOSED_STAGE_TOKENS = (
    "tugat", "tugal", "yakunlangan", "done", "completed", "topshirildi",
    "arxiv", "yetkazib berish", "toxtatilgan", "bekor", "cancel",
)
_APOSTROPHES = str.maketrans("", "", "'`ʻʼ‘’")

_cache: dict[str, Any] = {"ts": 0.0, "text": ""}


def reset_pulse_cache() -> None:
    _cache.update(ts=0.0, text="")


def projects_group_id(settings_obj: Any = None) -> Optional[int]:
    """Loyihalar guruhi; moliya guruhi bilan bir xil boʻlsa ``None``."""
    if settings_obj is None:
        from src.settings import settings as settings_obj
    try:
        group = int(getattr(settings_obj, "PROJECTS_GROUP_ID", None) or 0)
        finance = int(getattr(settings_obj, "HISOBCHI_FINANCE_GROUP_ID", None) or 0)
    except (TypeError, ValueError):
        return None
    return group if group and group != finance else None


def finance_group_id(settings_obj: Any = None) -> Optional[int]:
    if settings_obj is None:
        from src.settings import settings as settings_obj
    try:
        return int(getattr(settings_obj, "HISOBCHI_FINANCE_GROUP_ID", None) or 0) or None
    except (TypeError, ValueError):
        return None


def internal_group_ids(settings_obj: Any = None) -> set[int]:
    """Oisha murojaatga javob beradigan ichki guruhlar (moliya ham shu yerda)."""
    if settings_obj is None:
        from src.settings import settings as settings_obj
    ids = {finance_group_id(settings_obj), projects_group_id(settings_obj)}
    for name in ("TEAM_GROUP_ID", "CRM_GROUP_ID", "TASKS_GROUP_ID"):
        try:
            ids.add(int(getattr(settings_obj, name, None) or 0))
        except (TypeError, ValueError):
            continue
    return {group for group in ids if group}


def _calls_line(now: datetime) -> str:
    email = os.getenv("MOIZVONKI_EMAIL", "").strip()
    api_key = os.getenv("MOIZVONKI_API_KEY", "").strip()
    if not email or not api_key:
        return ""
    from scripts.daily_sales_calls_report import fetch_calls
    from src.schedulers.remote_staff_checkin_scheduler import get_reps

    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    calls = fetch_calls(
        email, api_key, int(midnight.timestamp()), int(now.timestamp()),
        os.getenv("MOIZVONKI_DOMAIN", "").strip(),
        deadline=time.monotonic() + SOURCE_TIMEOUT_SECONDS,
    )
    parts = []
    for rep in get_reps():
        emails = {str(e).lower() for e in rep.get("emails") or []}
        mine = [c for c in calls if (c.get("user_account") or "").lower() in emails]
        talks = [int(c.get("duration") or 0) for c in mine if int(c.get("answered") or 0) == 1]
        solid = sum(1 for d in talks if d >= SOLID_CALL_SECONDS)
        parts.append(
            f"{rep.get('name')}: {len(mine)} ta, {len(talks)} tasi javobli, "
            f"{solid} tasi 3 daqiqadan uzun"
        )
    return "Bugungi qoʻngʻiroqlar: " + "; ".join(parts) if parts else ""


def _rep_replies(now: datetime) -> str:
    from src.schedulers.remote_staff_checkin_scheduler import get_reps, rep_storage
    from src.services.core.checkin_composer import load_context

    lines = []
    for rep in get_reps():
        ctx = load_context(rep_storage(str(rep.get("key") or ""))[2])
        reply = " ".join(str(ctx.get("last_reply") or "").split())
        if reply and ctx.get("date") == f"{now:%Y-%m-%d}":
            lines.append(f"- {rep.get('name')}: {reply[:220]}")
    return "Sotuvchilarning bugungi oxirgi javobi:\n" + "\n".join(lines) if lines else ""


def format_active_projects(records: list[dict]) -> str:
    active = []
    for record in records or []:
        fields = record.get("fields") or {}
        name = str(fields.get("Loyiha nomi") or "").strip()
        stage = str(fields.get("Loyiha bosqichi") or fields.get("Jarayon bosqichi (V2)") or "").strip()
        normalized = stage.translate(_APOSTROPHES).lower()
        if not name or any(token in normalized for token in _CLOSED_STAGE_TOKENS):
            continue
        in_work = bool(stage) and "brief" not in normalized
        active.append((in_work, str(fields.get("Start sana") or ""), f"{name} ({stage})" if stage else name))
    if not active:
        return ""
    active.sort(key=lambda item: item[:2], reverse=True)
    return f"Airtable: {len(active)} ta faol loyiha, eng yangilari: " + ", ".join(a[2] for a in active[:6])


def _projects_line() -> str:
    # Alohida klient: get_transactions() umumiy klientning jadvalini vaqtincha almashtiradi.
    from src.services.core.airtable import AirtableSync

    client = AirtableSync()
    if not client.api_key or not client.base_id or "XXXX" in client.base_id:
        return ""
    return format_active_projects(client.get_projects())


async def _projects_feed(now: datetime, store: Any) -> str:
    group = projects_group_id()
    if group is None or store is None:
        return ""
    since = int((now - timedelta(hours=24)).timestamp())
    lines = []
    for item in await store.recent_messages(group, since, limit=FEED_LIMIT):
        stamp = datetime.fromtimestamp(item["created_at"], now.tzinfo)
        text = " ".join(item["text"].split())[:160]
        lines.append(f"- {stamp:%H:%M} {item['user_name'] or 'Aʼzo'}: {text}")
    return "Loyihalar guruhidagi oxirgi xabarlar:\n" + "\n".join(lines) if lines else ""


async def collect_team_pulse(store: Any = None, *, now: Optional[datetime] = None) -> str:
    """Jonli holat matni yoki manba topilmasa boʻsh satr. Hech qachon xato tashlamaydi."""
    if _cache["ts"] and time.monotonic() - _cache["ts"] < PULSE_TTL_SECONDS:
        return _cache["text"]
    if now is None:
        from src.time_utils import get_local_now

        now = get_local_now()
    sources = (
        asyncio.to_thread(_calls_line, now),
        asyncio.to_thread(_rep_replies, now),
        asyncio.to_thread(_projects_line),
        _projects_feed(now, store),
    )
    results = await asyncio.gather(
        *(asyncio.wait_for(source, SOURCE_TIMEOUT_SECONDS) for source in sources),
        return_exceptions=True,
    )
    sections = []
    for result in results:
        if isinstance(result, BaseException):
            logger.warning("[TEAM-PULSE] Manba oʻqilmadi: %s", type(result).__name__)
        elif result:
            sections.append(result)
    text = ""
    if sections:
        text = "\n".join([f"[JONLI HOLAT {now:%Y-%m-%d %H:%M}]", *sections])[:MAX_CHARS]
    _cache.update(ts=time.monotonic(), text=text)
    return text
