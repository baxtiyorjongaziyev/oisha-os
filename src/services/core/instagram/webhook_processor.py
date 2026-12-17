"""
Instagram / Meta Webhook Event Processor Submodule
Handles DMs, mentions, and comment entries asynchronously.
"""
from __future__ import annotations

import asyncio
import html
import os
import re
import time
from collections import defaultdict, deque
from typing import Any, Optional
import structlog

from src.settings import settings
from src.services.core.instagram.api_helpers import send_ig_message_payload
from src.services.core.instagram.agent_constants import (
    KEYWORD_AUTOMATION_PUBLIC_ACK,
    match_comment_keyword_automation as _match_comment_keyword_automation,
)
from src.services.core.instagram.backfill import _contains_sensitive_terms
from src.services.core.instagram.comment_ai import comment_ai_enabled
from src.services.core.instagram.reel_campaigns import (
    campaign_for_media,
    campaign_of_media,
    handle_reel_keyword,
    permalink_of_media,
    with_facts,
)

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
    """Bitta izohlovchiga soatiga ko'pi bilan AUTO_REPLY_LIMIT_PER_HOUR ta avto-javob."""
    now = time.time() if now is None else now
    log = _auto_reply_log[commenter_id]
    while log and now - log[0] > 3600:
        log.popleft()
    if len(log) >= AUTO_REPLY_LIMIT_PER_HOUR:
        return False
    log.append(now)
    return True


_seen_dm_ids: deque = deque(maxlen=2000)
_sender_locks: dict[str, asyncio.Lock] = {}
_ad_senders: set[str] = set()
_AD_SENDERS_DDL = (
    "CREATE TABLE IF NOT EXISTS ig_dm_ad_senders ("
    "sender_id TEXT PRIMARY KEY, ad_id TEXT, created_at INTEGER NOT NULL)"
)


def dm_autoreply_scope() -> str:
    """"ads" (default): faqat reklamadan kelgan suhbatlarga avto-DM; "all": hamma DMʼga."""
    scope = os.getenv("INSTAGRAM_DM_AUTOREPLY_SCOPE", "ads").strip().lower()
    return scope if scope in {"ads", "all"} else "ads"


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
    _ad_senders.add(sender_id)
    try:
        from src.database_pool import db_pool
        await db_pool.execute(_AD_SENDERS_DDL, [])
        await db_pool.execute(
            "INSERT OR IGNORE INTO ig_dm_ad_senders(sender_id, ad_id, created_at) VALUES (?, ?, ?)",
            [sender_id, ad_id, int(time.time())],
        )
        await db_pool.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[META] ad sender not persisted", error=type(exc).__name__)


async def _is_ad_sender(sender_id: str) -> bool:
    if sender_id in _ad_senders:
        return True
    try:
        from src.database_pool import db_pool
        await db_pool.execute(_AD_SENDERS_DDL, [])
        rows = await db_pool.execute(
            "SELECT 1 FROM ig_dm_ad_senders WHERE sender_id=?", [sender_id]
        )
    except Exception:  # noqa: BLE001
        return False
    if rows:
        _ad_senders.add(sender_id)
        return True
    return False


async def _best_effort_log(db: Optional[Any], user_id: str, text: str, is_ai: bool) -> None:
    """DB xatosi javob yoʻlini toʻxtatmaydi."""
    if not db:
        return
    try:
        await db.log_message(user_id, text, is_ai=is_ai)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[META] DM log failed", error=type(exc).__name__)


def _get_meta_credentials() -> tuple[str, str]:
    """Retrieves access token and account ID from environment or settings."""
    access_token = (
        os.environ.get("PAGE_ACCESS_TOKEN", "").strip()
        or os.environ.get("META_PAGE_ACCESS_TOKEN", "").strip()
        or (settings.PAGE_ACCESS_TOKEN.get_secret_value() if getattr(settings, "PAGE_ACCESS_TOKEN", None) else "")
        or (settings.META_PAGE_ACCESS_TOKEN.get_secret_value() if getattr(settings, "META_PAGE_ACCESS_TOKEN", None) else "")
    )
    my_ig_id = (
        os.environ.get("INSTAGRAM_USER_ID", "").strip()
        or os.environ.get("META_INSTAGRAM_USER_ID", "").strip()
        or getattr(settings, "INSTAGRAM_USER_ID", None)
        or getattr(settings, "META_INSTAGRAM_USER_ID", None)
        or getattr(settings, "META_INSTAGRAM_ACCOUNT_ID", None)
        or ""
    )
    return access_token, my_ig_id


def _record_chat_manager(sender_id: str, text: str, direction: str, author: str) -> None:
    """IG DM'ni AI Chat Manager dialoglariga yozadi; xato DM oqimini to'xtatmaydi."""
    if not (text or "").strip():
        return
    try:
        from src.services.core.chat_manager import store
        store.record_message("instagram", sender_id, text, direction=direction, author=author)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[META] chat-manager record failed", error=str(exc))



async def _handle_dm_event(
    sender_id: str, text: str, my_ig_id: str, db: Optional[Any], mid: str = "", ad_id: str = "",
) -> None:
    """Bitta mijoz xabarlari navbat bilan ishlanadi (javoblar tartibi buzilmasin)."""
    if is_duplicate_dm(mid):
        logger.info("[META] Duplicate DM delivery skipped", sender_id=sender_id)
        return
    if ad_id:
        await _mark_ad_sender(sender_id, ad_id)
    async with _sender_locks.setdefault(sender_id, asyncio.Lock()):
        await _process_dm(sender_id, text, my_ig_id, db)


async def _process_dm(sender_id: str, text: str, my_ig_id: str, db: Optional[Any]) -> None:
    """Processes a single incoming Instagram Direct Message."""
    from src.services.core.instagram_agent import strip_bracket_tags, notify_crm
    if my_ig_id and sender_id == str(my_ig_id):
        logger.info("[META] Skipping own DM (loop protection)", sender_id=sender_id)
        return

    user_id_str = f"ig_{sender_id}"
    logger.info("[META] Received Instagram DM", sender_id=sender_id, text=text[:50])
    # Joriy xabar tarixga yozilishidan oldin oldingi suhbatni oling.
    history: list[dict] = []
    if db:
        try:
            rows = await db.get_recent_messages(user_id_str, limit=12)
            for r in (rows or []):
                role = "assistant" if r.get("role") == "model" else "user"
                parts = r.get("parts") or []
                content = parts[0].get("text", "") if parts else r.get("content", "")
                if content:
                    history.append({"role": role, "content": content})
        except Exception:
            history = []

    await _best_effort_log(db, user_id_str, text, False)
    _record_chat_manager(sender_id, text, "in", "client")

    from src.services.core.instagram import follow_gate
    if await follow_gate.handle_message(sender_id, text, _get_meta_credentials()[0]):
        return

    from src.services.core.instagram import dm_manager
    ai_reply, _lead, outcome = await dm_manager.handle_dm(sender_id, text, history)

    clean_reply = strip_bracket_tags(ai_reply)
    in_scope = dm_autoreply_scope() == "all" or await _is_ad_sender(sender_id)
    if dm_manager.autoreply_enabled() and not in_scope:
        logger.info("[META] DM auto-reply skipped: not an ad conversation", sender_id=sender_id)
    duplicate = False
    if dm_manager.autoreply_enabled() and in_scope:
        from src.services.core import instagram_agent
        from src.services.core.chat_manager import store as chat_store

        access_token, _ = _get_meta_credentials()
        claim = None
        if access_token and clean_reply.strip():
            try:
                claim = await asyncio.to_thread(chat_store.reserve_instagram_reply, sender_id, clean_reply)
                duplicate = claim is None
            except Exception as exc:  # noqa: BLE001
                logger.warning("[META] DM guard unavailable, kept as draft", error=type(exc).__name__)
        sent = bool(claim) and allow_dm_reply(sender_id) and await asyncio.to_thread(
            instagram_agent.send_ig_reply, sender_id, clean_reply, access_token
        )
        if sent and claim:
            try:
                await asyncio.to_thread(chat_store.confirm_instagram_reply, sender_id, claim)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[META] DM guard could not record confirmation", error=type(exc).__name__)
        if duplicate:
            logger.info("[META] Repeated automatic DM skipped", sender_id=sender_id)
        else:
            _record_chat_manager(sender_id, clean_reply, "out", "ai" if sent else "ai_draft")
    else:
        _record_chat_manager(sender_id, clean_reply, "out", "ai_draft")
    if not duplicate:
        await _best_effort_log(db, user_id_str, clean_reply, True)

    if outcome is None and not _lead.data:
        # Hali hech narsa yigʻilmagan birinchi xabar: eski "hali tayyor lid emas" xabari.
        notify_crm("Instagram DM", "Foydalanuvchi", sender_id, text, ai_reply)


async def _dispatch_comment_reply(
    comment_id: str,
    clean_reply: str,
    access_token: str,
    commenter_id: str,
    commenter_name: str,
    comment_text: str,
) -> None:
    """Ochiq javob 24/7 ketadi (egasi, 2026-12-06): faqat xavfsizlik va limit tekshiriladi."""
    from src.services.core.instagram_agent import reply_to_comment
    if (
        _contains_sensitive_terms(comment_text)
        or not is_safe_public_reply(clean_reply)
        or not allow_auto_reply(commenter_id)
    ):
        logger.warning(
            "[META] Auto-post skipped — sensitive/unsafe text or rate limit",
            comment_id=comment_id,
            commenter=commenter_name,
        )
    else:
        reply_to_comment(comment_id, clean_reply, access_token)


async def _handle_keyword_flow(
    comment_id: str,
    commenter_id: str,
    commenter_name: str,
    comment_text: str,
    keyword_template: str,
    field: Optional[str],
    value: dict,
    access_token: str,
    db: Optional[Any],
) -> None:
    """Executes keyword-triggered private reply and public ack."""
    from src.services.core.instagram_agent import send_ig_private_reply, reply_to_comment, notify_crm
    user_id_str = f"ig_comment_{commenter_id}"
    sent = send_ig_private_reply(comment_id, keyword_template, access_token)
    if sent:
        reply_to_comment(comment_id, KEYWORD_AUTOMATION_PUBLIC_ACK, access_token)
    if db:
        await db.log_message(user_id_str, keyword_template, is_ai=False)
    source = "Instagram Mention" if field in {"mentions", "mention"} else "Instagram Comment"
    ad_id = str((value.get("media") or {}).get("ad_id") or "")
    if ad_id:
        source = f"Instagram Reklama (ad_id: {ad_id})"
    notify_crm(f"{source} (keyword automation)", commenter_name, commenter_id, comment_text, keyword_template)


async def _handle_reel_campaign(
    media_id: str, comment_id: str, comment_text: str, commenter_id: str, commenter_name: str,
    access_token: str, db: Optional[Any],
) -> bool:
    """True: izoh reel qoidasiga tegishli, boshqa avtojavob yozilmaydi."""
    try:
        campaign = await campaign_for_media(media_id, comment_text, access_token)
    except LookupError as exc:
        logger.warning("[META] Permalink fetch failed, left for backfill", comment_id=comment_id, error=str(exc))
        return True
    return bool(await handle_reel_keyword(
        campaign, comment_id=comment_id, comment_text=comment_text, commenter_id=commenter_id,
        commenter_name=commenter_name, access_token=access_token, db=db,
    ))


async def _handle_follow_gate(
    media_id: str, comment_id: str, comment_text: str, commenter_id: str, commenter_name: str,
    access_token: str,
) -> bool:
    """True: izoh admin sahifasidagi obuna-darvoza oqimiga tegishli."""
    from src.services.core.instagram import follow_gate
    if not media_id or not await asyncio.to_thread(follow_gate.any_keyword, comment_text):
        return False
    try:
        permalink = await permalink_of_media(media_id, access_token)
    except LookupError as exc:
        logger.warning("[META] Permalink fetch failed, left for backfill", comment_id=comment_id, error=str(exc))
        return True
    return bool(await follow_gate.try_comment(
        permalink, comment_id=comment_id, comment_text=comment_text, commenter_id=commenter_id,
        commenter_name=commenter_name, access_token=access_token,
    ))


async def _post_context(media_id: str, access_token: str) -> str:
    """AI uchun post mazmuni, kampaniya reelida tasdiqlangan faktlar bilan."""
    if not media_id:
        return ""
    from src.services.core.instagram.video_analyzer import analyze_media_content
    caption = await analyze_media_content(media_id, access_token)
    try:
        return with_facts(await campaign_of_media(media_id, access_token), caption)
    except LookupError as exc:
        logger.warning("[META] Permalink fetch failed, reply without facts", error=str(exc))
        return caption


async def _handle_comment_event(
    change: dict,
    entry_id: str,
    my_ig_id: str,
    access_token: str,
    db: Optional[Any],
) -> None:
    """Processes a single incoming comment change event."""
    if comment_ai_enabled() and change.get("field") not in {"mentions", "mention"}:
        return  # yagona yoʻl: backfill har 20 soniyada koʻradi
    from src.services.core.instagram_agent import strip_bracket_tags, notify_crm, generate_comment_reply
    field = change.get("field")
    if field and field not in {"feed", "comments", "mentions", "mention"}:
        return
    value = change.get("value", {})
    if value.get("verb") and value.get("verb") != "add":
        return

    from_obj = value.get("from", {})
    commenter_id = str(from_obj.get("id") or "")
    commenter_name = from_obj.get("name") or from_obj.get("username") or "Foydalanuvchi"
    comment_text = value.get("text") or value.get("message") or ""
    comment_id = str(value.get("id") or value.get("comment_id") or "")

    if (my_ig_id and commenter_id == str(my_ig_id)) or (entry_id and commenter_id == entry_id):
        return
    if not (comment_text and comment_id and commenter_id):
        return

    user_id_str = f"ig_comment_{commenter_id}"
    logger.info("[META] Received Instagram Comment", commenter=commenter_name, text=comment_text[:50])
    if db:
        await db.log_message(user_id_str, f"COMMENT: {comment_text}", is_ai=False)

    media_id = str((value.get("media") or {}).get("id") or "")
    if await _handle_follow_gate(media_id, comment_id, comment_text, commenter_id, commenter_name, access_token):
        return
    if await _handle_reel_campaign(media_id, comment_id, comment_text, commenter_id, commenter_name, access_token, db):
        return
    keyword_template = _match_comment_keyword_automation(comment_text)
    if keyword_template:
        await _handle_keyword_flow(
            comment_id, commenter_id, commenter_name, comment_text,
            keyword_template, field, value, access_token, db
        )
        return

    post_caption = await _post_context(media_id, access_token)

    from src.services.core.instagram.emoji_utils import get_mirror_emoji_reply
    emoji_mirror = get_mirror_emoji_reply(comment_text)
    clean_reply = ai_reply = emoji_mirror if emoji_mirror else strip_bracket_tags(
        await generate_comment_reply(comment_text=comment_text, post_caption=post_caption, commenter_name=commenter_name)
    )

    if db:
        await db.log_message(user_id_str, clean_reply, is_ai=True)

    await _dispatch_comment_reply(comment_id, clean_reply, access_token, commenter_id, commenter_name, comment_text)
    source = "Instagram Mention" if field in {"mentions", "mention"} else "Instagram Comment"
    notify_crm(source, commenter_name, commenter_id, comment_text, ai_reply)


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


async def _handle_postback(sender_id: str, payload: str, access_token: str) -> None:
    from src.services.core.instagram import follow_gate
    async with _sender_locks.setdefault(sender_id, asyncio.Lock()):
        if not await follow_gate.handle_postback(sender_id, payload, access_token):
            logger.info("[META] Unknown postback ignored", sender_id=sender_id)


def _extract_dm_events(entry: dict) -> list[tuple[str, str]]:
    """Extracts direct messaging event tuples from a webhook entry."""
    return [(s, t) for s, t, _mid, _ad in _iter_dm_events(entry)]


async def process_instagram_webhook(payload: dict, db: Optional[Any] = None) -> None:
    """Asynchronously processes entry events from Meta webhook payload."""
    if not payload:
        return

    if db is None:
        try:
            from src.api.routes.state import api_state
            db = api_state.db_instance
        except Exception:
            db = None

    access_token, my_ig_id = _get_meta_credentials()

    for entry in payload.get("entry", []):
        entry_id = str(entry.get("id") or "")
        # Tugma va undan keyingi xabar bitta paketda kelsa, asl tartibda ishlanadi.
        for event in entry.get("messaging", []) or []:
            for sender_id, postback in _iter_postbacks({"messaging": [event]}):
                await _handle_postback(sender_id, postback, access_token)
            for sender_id, text, mid, ad_id in _iter_dm_events({"messaging": [event]}):
                await _handle_dm_event(sender_id, text, my_ig_id, db, mid=mid, ad_id=ad_id)
        for sender_id, text, mid, ad_id in _iter_dm_events({"changes": entry.get("changes") or []}):
            await _handle_dm_event(sender_id, text, my_ig_id, db, mid=mid, ad_id=ad_id)

        for change in entry.get("changes", []):
            await _handle_comment_event(change, entry_id, my_ig_id, access_token, db)
