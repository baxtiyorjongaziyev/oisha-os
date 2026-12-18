"""Har izohga video mazmunidan javob. Standart holatda oʻchiq.

INSTAGRAM_COMMENT_AI_ENABLED=1 boʻlsa ishlaydi (INSTAGRAM_ bilan boshlangan
sozlamalar deployda saqlanadi).
"""
from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import structlog

from src.services.core.instagram import comment_brain as brain
from src.services.core.instagram.lead_dialog import (
    COMMENT_PHONE_THANKS,
    PHONE_HINT,
    ask_phone_in_comment,
    contact_phone,
    has_dialog,
    lead_dialog_enabled,
    open_dialog,
)
from src.services.core.instagram.reel_campaigns import (
    _CLAIM_JOB,
    ReelCampaign,
    _words,
    handle_reel_keyword,
    plan_reply,
)
from src.services.core.instagram.reel_transcripts import reel_context

logger = structlog.get_logger("InstagramCommentAI")

PUBLIC_ACK = "Rahmat! Directʼga yozdim."
_ACK_START = "Rahmat! Directʼga yozdim"  # botning oʻz javobi, jamoa javobi emas
_OWN_USERNAME = "baxtiyorjongaziyev"
_PRIVATE_REPLY_WINDOW = timedelta(days=7)  # Meta qoidasi
_FIRST_DM_JOB = "ig_lead_first_dm"  # bitta odamga bitta reel boʻyicha bitta DM
_AI_RETRY_SEC = 600
_ai_retry_at: dict[str, float] = {}
_ALERT_JOB = "ig_comment_alert"  # bitta izohga jamoaga bitta xabar
_alerted: set[str] = set()  # baza yozuvi yoʻqolsa ham bir jarayonda takror yoʻq


async def _alert_once(db: Any, comment_id: str, source: str, name: str, user_id: str, text: str, note: str) -> None:
    """Jamoaga izoh xabari, har izoh uchun bir marta (bazada va xotirada)."""
    if comment_id in _alerted:
        return
    _alerted.add(comment_id)
    try:
        if not await db.claim_job_run(_ALERT_JOB, comment_id):
            return
    except Exception as exc:  # noqa: BLE001 - holat saqlanmasa xabar yuborilmaydi
        logger.error("[IG-AI] Xabar holati saqlanmadi", comment_id=comment_id, error=str(exc))
        return
    from src.services.core.instagram_agent import notify_crm
    await asyncio.to_thread(notify_crm, source, name, user_id, text, note)


def comment_ai_enabled() -> bool:
    """Yagona yoʻl backfill, u oʻchiq boʻlsa eski webhook yoʻli ishlayveradi."""
    if os.getenv("IG_COMMENT_BACKFILL_ENABLED", "1").strip().lower() in {"0", "false", "no", "off"}:
        return False
    return os.getenv("INSTAGRAM_COMMENT_AI_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}


def parse_time(value: Any) -> Optional[datetime]:
    try:
        return datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc)
    except ValueError:
        return None


def is_recent(timestamp: Any) -> bool:
    written = parse_time(timestamp)
    return written is not None and datetime.now(timezone.utc) - written < _PRIVATE_REPLY_WINDOW


def thread_replies(comments: list[dict], own_id: str) -> list[dict]:
    """Izoh ostidagi javoblar alohida izoh koʻrinishida. Jamoa keyin oʻzi yozgan boʻlsa, olinmaydi."""
    def ours(reply: dict) -> bool:
        author = reply.get("from") or {}
        return str(author.get("id") or "") == own_id or author.get("username") == _OWN_USERNAME

    found = []
    for comment in comments:
        replies = (comment.get("replies") or {}).get("data") or []
        by_team = [
            str(r.get("timestamp") or "") for r in replies
            if ours(r) and not str(r.get("text") or "").startswith(_ACK_START)
        ]
        found += [
            {**r, "replies": {"data": []}, "in_thread": True} for r in replies
            if (r.get("from") or {}).get("id") and not ours(r) and is_recent(r.get("timestamp"))
            and not any(written > r["timestamp"] for written in by_team)
        ]
    return found


async def _dm_block(db: Any, user_id: str, comment_id: str, media_id: str, timestamp: Any) -> str:
    """DM yuborib boʻlmaslik sababi. Boʻsh qator: yuborish mumkin va joy band qilindi."""
    if not is_recent(timestamp):
        return "DM YUBORILMADI: izohga 7 kundan oshgan. Izohga qoʻlda javob bering."
    if await has_dialog(db, user_id) or not await db.claim_job_run(_FIRST_DM_JOB, f"{user_id or comment_id}:{media_id}"):
        return "Bu odamga DM oldin yuborilgan yoki urinib koʻrilgan, qaytarilmadi. Directʼni tekshiring."
    return ""


async def answer_comment(
    *, media_id: str, caption: str, campaign: Optional[ReelCampaign], comment: dict,
    commenter_name: str, token: str, db: Any,
) -> str:
    """"sent", "failed" yoki "held" (hech narsa yuborilmadi)."""
    if db is None:
        return "held"
    comment_id, text = str(comment["id"]), str(comment.get("text") or "").strip()
    user_id = str((comment.get("from") or {}).get("id") or "")
    try:
        if await db.is_job_run(_CLAIM_JOB, comment_id):
            return "held"  # koʻrilgan, AI qayta chaqirilmaydi
    except Exception as exc:  # noqa: BLE001 - holat oʻqilmasa yubormaymiz
        logger.error("[IG-AI] Izoh holati oʻqilmadi", comment_id=comment_id, error=str(exc))
        return "held"
    phone = contact_phone(text) if user_id else ""
    if phone:
        return await _capture_phone(comment, phone, user_id, commenter_name, token, db)
    plan = plan_reply(campaign, text) if campaign else None
    if plan and plan[0] and len(_words(text)) == 1:  # nom yoki savol ham yozilgan boʻlsa, AI ajratadi
        block = await _dm_block(db, user_id, comment_id, media_id, comment.get("timestamp"))
        if block:
            await db.claim_job_run(_CLAIM_JOB, comment_id)
            await _alert_once(db, comment_id, "Instagram izoh", commenter_name, user_id, text, block)
            return "held"
        outcome = await handle_reel_keyword(
            campaign, comment_id=comment_id, comment_text=text, commenter_id=user_id,
            commenter_name=commenter_name, access_token=token, db=db,
            in_dialog=lead_dialog_enabled() and bool(user_id),
        )
        if outcome == "sent":
            await open_dialog(db, user_id, commenter_name, media_id, caption, text, plan[0])
        return outcome or "held"

    if time.monotonic() < _ai_retry_at.get(comment_id, 0):
        return "held"
    decision = await brain.decide_comment(text, await reel_context(media_id, caption, token, db))
    if decision is None:
        _ai_retry_at[comment_id] = time.monotonic() + _AI_RETRY_SEC
        return "held"
    try:
        if not await db.claim_job_run(_CLAIM_JOB, comment_id):
            return "held"
    except Exception as exc:  # noqa: BLE001 - holat saqlanmasa yubormaymiz
        logger.error("[IG-AI] Izoh holati saqlanmadi", comment_id=comment_id, error=str(exc))
        return "held"
    if comment.get("in_thread") and decision.kind != brain.LEAD:
        return "held"  # odamlarning oʻzaro suhbatiga aralashilmaydi
    return await _send(decision, comment, media_id, caption, user_id, commenter_name, token, db)


async def _send(
    decision: brain.Decision, comment: dict, media_id: str, caption: str,
    user_id: str, name: str, token: str, db: Any,
) -> str:
    from src.services.core.instagram.webhook_processor import allow_auto_reply
    from src.services.core.instagram_agent import reply_to_comment, send_ig_private_reply
    comment_id, text, public = str(comment["id"]), str(comment.get("text") or ""), decision.public
    result, note = "held", ""
    if decision.kind == brain.LEAD:
        note = await _dm_block(db, user_id, comment_id, media_id, comment.get("timestamp"))
        if note:
            public = ""
        elif await asyncio.to_thread(send_ig_private_reply, comment_id, decision.dm, token):
            await open_dialog(db, user_id, name, media_id, caption, text, decision.dm)
            result, public = "sent", ask_phone_in_comment(PUBLIC_ACK)
            if not (lead_dialog_enabled() and user_id):  # suhbat ochiq: jamoa tayyor lidni kutadi
                note = f"Javobini Directʼda odam kutib oladi. {PHONE_HINT}\n\n{decision.dm}"
        else:
            result, public, note = "failed", "", "DM YUBORILMADI. Izohga qoʻlda javob bering."
    elif decision.kind == brain.TEAM:
        note = "AVTOJAVOB YOʻQ. Izohga qoʻlda javob bering."
    if public and not allow_auto_reply(user_id):
        note = note or "AVTOJAVOB CHEKLOVI. Izohga qoʻlda javob bering."
    elif public:
        if await asyncio.to_thread(reply_to_comment, comment_id, public, token):
            result = "sent"
        else:
            result = "failed" if result == "held" else result
            note = f"{note}\n\nOCHIQ JAVOB CHIQMADI. Izohga qoʻlda javob bering.".strip()
    if note:
        await _alert_once(db, comment_id, f"Instagram izoh: {decision.kind}", name, user_id, text, note)
    logger.info("[IG-AI] Izoh koʻrildi", comment_id=comment_id, kind=decision.kind, result=result)
    return result



async def dispatch_webhook_decision(
    decision: brain.Decision, *, comment_id: str, text: str, user_id: str, name: str,
    media_id: str, caption: str, source: str, token: str, db: Any,
) -> None:
    """Route webhook-only lead/team decisions without relying on the media backfill."""
    from src.services.core.instagram.webhook_events import allow_dm_reply
    from src.services.core.instagram_agent import notify_crm, send_ig_private_reply

    note = "AVTOJAVOB YOʻQ. Izohga qoʻlda javob bering."
    if db is None:
        await asyncio.to_thread(notify_crm, source, name, user_id, text, note)
        return
    try:
        if not await db.claim_job_run(_CLAIM_JOB, comment_id):
            return
    except Exception as exc:  # noqa: BLE001 - never send without a durable claim
        logger.warning("[IG-AI] Webhook claim failed", error=type(exc).__name__)
        await asyncio.to_thread(notify_crm, source, name, user_id, text, note)
        return

    if decision.kind == brain.LEAD:
        try:
            # Webhook changes do not always carry a comment timestamp. Meta enforces
            # private-reply eligibility; never fabricate a timestamp or a public ack.
            if not token or not brain.clean_reply(decision.dm):
                note = "DM YUBORILMADI. Directʼni qoʻlda tekshiring."
            elif await has_dialog(db, user_id) or (
                media_id and not await db.claim_job_run(_FIRST_DM_JOB, f"{user_id}:{media_id}")
            ):
                note = "Bu odamga DM oldin yuborilgan yoki urinib koʻrilgan. Directʼni tekshiring."
            elif not allow_dm_reply(user_id):
                note = "AVTOJAVOB CHEKLOVI. Directʼni qoʻlda tekshiring."
            elif await asyncio.to_thread(send_ig_private_reply, comment_id, decision.dm, token):
                await open_dialog(db, user_id, name, media_id, caption, text, decision.dm)
                note = "Directʼga javob yuborildi. " + decision.dm
            else:
                note = "DM YUBORILMADI. Directʼni qoʻlda tekshiring."
        except Exception as exc:  # noqa: BLE001 - preserve the lead for manual handling
            logger.warning("[IG-AI] Webhook private reply failed", error=type(exc).__name__)
            note = "DM holati tasdiqlanmadi. Directʼni qoʻlda tekshiring."
    await asyncio.to_thread(notify_crm, f"{source}: {decision.kind}", name, user_id, text, note)


async def _capture_phone(comment: dict, phone: str, user_id: str, name: str, token: str, db: Any) -> str:
    """Izohda raqam: izoh yashiriladi, lid amoCRM ga va «Kim oladi?» guruhiga tushadi."""
    from src.database_pool import db_pool
    from src.services.core.instagram.api_helpers import hide_comment
    from src.services.core.instagram.lead_qualifier import sync_lead_to_amocrm
    from src.services.core.instagram_agent import notify_crm, send_ig_private_reply
    from src.services.core.leads.ready_leads import add_ready_lead

    comment_id, text = str(comment["id"]), str(comment.get("text") or "")
    try:
        if not await db.claim_job_run(_CLAIM_JOB, comment_id):
            return "held"
    except Exception as exc:  # noqa: BLE001 - holat saqlanmasa keyingi aylanishda qayta uriniladi
        logger.error("[IG-AI] Raqamli izoh holati saqlanmadi", comment_id=comment_id, error=str(exc))
        return "held"
    notes = []
    if not await asyncio.to_thread(hide_comment, comment_id, token):
        notes.append("IZOH YASHIRILMADI: raqam ochiq turibdi, Instagramʼda qoʻlda yashiring.")
    details = f"Instagram izohi: {text[:300]}"
    amo_id = await sync_lead_to_amocrm(name, phone, f"Instagram izoh: {name}", details, ig_user_id=user_id)
    try:
        added = await add_ready_lead(db_pool, client_id=user_id, name=name, phone=phone,
                                     details=details, amo_id=amo_id)
    except Exception as exc:  # noqa: BLE001 - lid yoʻqolmasin, jamoaga raqam bilan boradi
        logger.error("[IG-AI] Tayyor lid saqlanmadi", comment_id=comment_id, error=type(exc).__name__)
        added = False
    if is_recent(comment.get("timestamp")):
        await asyncio.to_thread(send_ig_private_reply, comment_id, COMMENT_PHONE_THANKS, token)
    if not added:  # xato yoki raqam oldin qoʻshilgan
        notes.insert(0, f"TELEFON: {phone}. " + (f"AmoCRM: {amo_id}" if amo_id else "AMOCRMʼGA TUSHMADI"))
    if notes:
        await asyncio.to_thread(notify_crm, "Instagram izoh", name, user_id, text, "\n".join(notes))
    logger.info("[IG-AI] Izohdan raqam olindi", comment_id=comment_id, ready=added)
    return "sent"
