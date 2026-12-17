from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from typing import Any, Optional

import structlog

logger = structlog.get_logger("InstagramWebhookProcessor")

_UNSAFE_PUBLIC_REPLY = re.compile(
    r"https?://|www\.|t\.me/|\b[\w-]+\.(?:com|uz|ru|net|org|io|me|link|app)\b|@\w{3,}|\+?\d[\d\s-]{7,}",
    re.IGNORECASE,
)
MAX_PUBLIC_REPLY_CHARS = 400
AUTO_REPLY_LIMIT_PER_HOUR = 3
_auto_reply_log: dict[str, deque] = defaultdict(deque)
DM_REPLY_LIMIT_PER_HOUR = 20
_dm_reply_log: dict[str, deque] = defaultdict(deque)


def allow_dm_reply(sender_id: str, now: Optional[float] = None) -> bool:
    """Bitta mijozga soatiga koʻpi bilan DM_REPLY_LIMIT_PER_HOUR ta avto-DM (sikl himoyasi)."""
    now = time.time() if now is None else now
    log = _dm_reply_log[sender_id]
    while log and now - log[0] > 3600:
        log.popleft()
    if len(log) >= DM_REPLY_LIMIT_PER_HOUR:
        return False
    log.append(now)
    return True


def is_safe_public_reply(text: str) -> bool:
    """AI javobini brend nomidan ommaviy joylashdan oldin tekshiradi."""
    t = (text or "").strip()
    return bool(t) and len(t) <= MAX_PUBLIC_REPLY_CHARS and not _UNSAFE_PUBLIC_REPLY.search(t)


def allow_auto_reply(commenter_id: str, now: Optional[float] = None) -> bool:
    """Bitta izohlovchiga soatiga koʻpi bilan AUTO_REPLY_LIMIT_PER_HOUR ta avto-javob."""
    now = time.time() if now is None else now
    log = _auto_reply_log[commenter_id]
    while log and now - log[0] > 3600:
        log.popleft()
    if len(log) >= AUTO_REPLY_LIMIT_PER_HOUR:
        return False
    log.append(now)
    return True


_seen_dm_ids: deque = deque(maxlen=2000)
_ad_senders: dict[str, int] = {}
_AD_WINDOW_SECONDS = 24 * 60 * 60
_AD_SENDERS_DDL = (
    "CREATE TABLE IF NOT EXISTS ig_dm_ad_senders ("
    "sender_id TEXT PRIMARY KEY, ad_id TEXT, created_at INTEGER NOT NULL)"
)


def is_duplicate_dm(mid: str) -> bool:
    """Meta bir xabarni qayta yuborsa, ikkinchi marta ishlanmaydi."""
    if not mid:
        return False
    if mid in _seen_dm_ids:
        return True
    _seen_dm_ids.append(mid)
    return False


async def _mark_ad_sender(sender_id: str, ad_id: str) -> None:
    """Reklamadan kelgan mijozni eslab qoladi (restartdan keyin ham)."""
    now = int(time.time())
    _ad_senders[sender_id] = now
    try:
        from src.database_pool import db_pool
        await db_pool.execute(_AD_SENDERS_DDL, [])
        await db_pool.execute(
            "INSERT INTO ig_dm_ad_senders(sender_id, ad_id, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT(sender_id) DO UPDATE SET ad_id=excluded.ad_id, created_at=excluded.created_at",
            [sender_id, ad_id, now],
        )
        await db_pool.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[META] ad sender not persisted", error=type(exc).__name__)


async def _is_ad_sender(sender_id: str) -> bool:
    cutoff = int(time.time()) - _AD_WINDOW_SECONDS
    if _ad_senders.get(sender_id, 0) > cutoff:
        return True
    _ad_senders.pop(sender_id, None)
    try:
        from src.database_pool import db_pool
        await db_pool.execute(_AD_SENDERS_DDL, [])
        rows = await db_pool.execute(
            "SELECT 1 FROM ig_dm_ad_senders WHERE sender_id=? AND created_at>?", [sender_id, cutoff]
        )
    except Exception:  # noqa: BLE001
        return False
    return bool(rows)


def _ad_id_of(*objs: Any) -> str:
    """Reklamadan kelgan xabarda Meta `referral` (source=ADS, ad_id) yuboradi."""
    for obj in objs:
        ref = (obj or {}).get("referral") if isinstance(obj, dict) else None
        if isinstance(ref, dict) and (ref.get("ad_id") or str(ref.get("source") or "").upper() == "ADS"):
            return str(ref.get("ad_id") or "ads")
    return ""


def _iter_dm_events(entry: dict) -> list[tuple[str, str, str, str]]:
    """(sender_id, text, message_id, ad_id) — echo (oʻzimiz yuborgan) xabarlarsiz."""
    dm_events: list[tuple[str, str, str, str]] = []
    for event in entry.get("messaging", []) or []:
        msg = event.get("message", {}) or {}
        if msg.get("is_echo"):
            continue
        s = str(event.get("sender", {}).get("id") or "")
        t = msg.get("text", "") or ""
        if s and t:
            dm_events.append((s, t, str(msg.get("mid") or ""), _ad_id_of(msg, event)))

    for change in entry.get("changes", []) or []:
        if change.get("field") not in ("messages", "message"):
            continue
        val = change.get("value", {}) or {}
        msgs = val.get("messages") or ([val] if val.get("message") or val.get("text") else [])
        for m in msgs:
            s = str((m.get("from") or {}).get("id") or m.get("sender_id") or val.get("sender", {}).get("id") or "")
            body = m.get("message") or m.get("text") or ""
            mid = str(m.get("mid") or m.get("id") or "") if m is not val else str(val.get("mid") or "")
            ad_id = _ad_id_of(m, val, body if isinstance(body, dict) else None)
            if isinstance(body, dict):
                if body.get("is_echo"):
                    continue
                mid = mid or str(body.get("mid") or "")
                body = body.get("text", "")
            if s and body:
                dm_events.append((s, body, mid, ad_id))
    return dm_events


def _iter_postbacks(entry: dict) -> list[tuple[str, str]]:
    """(sender_id, payload): DMʼdagi tugma bosilishi (messaging_postbacks)."""
    out: list[tuple[str, str]] = []
    for event in entry.get("messaging", []) or []:
        payload = (event.get("postback") or {}).get("payload")
        sender = str((event.get("sender") or {}).get("id") or "")
        if sender and payload:
            out.append((sender, str(payload)))
    return out
