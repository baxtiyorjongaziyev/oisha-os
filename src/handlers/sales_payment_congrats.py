"""A sales-group payment card is a request for verification, not proof of payment.

Only Dilbar's button press on the bot's own notice unlocks a single reminder.
This flow does not verify bank data or write to Airtable or amoCRM.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, Optional

import structlog

from src.context import app_ctx
from src.services.core.crm.team_roster import find_staff
from src.time_utils import is_quiet_hours

logger = structlog.get_logger()

_FIELD_RE = re.compile(r"^[^\w]*(?P<label>[^:\n]+?)\s*:\s*(?P<value>.*?)\s*$")
_LOCKS = tuple(asyncio.Lock() for _ in range(64))
_CARD_MARKER_RE = re.compile(r"to.?lov tasdiqlash")
PENDING_MESSAGE = (
    "Tekshiruvda. Toʻlovni tekshirish soʻrovi olindi. "
    "Pul tushgani ham, Airtable’ga kiritilgani ham hali tasdiqlanmagan."
)


def parse_payment_card(text: str) -> Optional[Dict[str, Optional[str]]]:
    """Kartani oʻqiydi; karta boʻlmasa yoki summasi boʻsh boʻlsa None qaytaradi."""
    normalized = text or ""
    lowered = normalized.lower()
    if not _CARD_MARKER_RE.search(lowered):
        return None

    card: Dict[str, Optional[str]] = {"amount": None, "project": None, "seller": None}
    for line in normalized.splitlines():
        match = _FIELD_RE.match(line)
        if not match or not match.group("value"):
            continue
        label = match.group("label").lower()
        value = match.group("value")
        if "summa" in label:
            has_currency = re.search(r"so.?m|sum|uzs|usd|\$", value, re.IGNORECASE)
            unit = "USD" if re.search(r"usd|\$|dollar", label) else "soʻm"
            card["amount"] = value if has_currency else f"{value} {unit}"
        elif "mijoz" in label or "loyiha" in label:
            card["project"] = value
        elif "sotuvchi" in label:
            card["seller"] = value

    if not card["amount"] or not re.search(r"\d", card["amount"]):
        return None
    return card


CONFIRMED_MESSAGE = (
    "Tabriklaymiz! Dilbar toʻlovni tasdiqladi. "
    "Iltimos, toʻlovni amoCRM’dagi tegishli bitimga kiritib qoʻying."
)


CALLBACK_PREFIX = "salespayok:"
BUTTON_TEXT = "Toʻlovni tasdiqlaysizmi?"


async def _send_as_oisha(
    chat_id: int, reply_to: int, text: str, *, original_id: Optional[int] = None,
) -> Optional[int]:
    """Use the configured bot-account runtime, never the user session."""
    runtime = getattr(app_ctx, "bot_runtime", None)
    if runtime is None:
        raise RuntimeError("bot runtime unavailable")
    extra = {}
    if original_id is not None:
        extra["buttons"] = [[{"text": BUTTON_TEXT, "callback_data": f"{CALLBACK_PREFIX}{original_id}"}]]
    sent = await runtime.send_message(
        chat_id, text, reply_to_message_id=reply_to, disable_web_page_preview=True, **extra,
    )
    return sent.message_id


def _is_dilbar(sender_id: int) -> bool:
    staff = find_staff("dilbar")
    return bool(staff and staff.tg_user_id and sender_id == staff.tg_user_id)


def _state_key(chat_id: int, original_id: int) -> str:
    return f"sales_payment_congrats:{chat_id}:{original_id}"


async def confirm_sales_payment(data: str, *, chat_id: int, prompt_id: int, sender_id: int) -> str:
    """Validate the bot notice and approver before sending the reminder."""
    match = re.fullmatch(r"salespayok:([1-9][0-9]{0,10})", data)
    if not match or not chat_id or not prompt_id:
        return "Tasdiqlash tugmasi yaroqsiz."
    if not _is_dilbar(sender_id):
        return "Toʻlovni faqat Dilbar tasdiqlay oladi."
    original_id = int(match.group(1))
    db = app_ctx.msg_controller.db if app_ctx.msg_controller else None
    if not db:
        return "Hozir tasdiqlab boʻlmadi. Qayta urinib koʻring."
    key = _state_key(chat_id, original_id)
    async with _LOCKS[hash(key) % len(_LOCKS)]:
        state = await db.get_state(key)
        if state == f"confirmed_button:{prompt_id}":
            return "Bu toʻlov allaqachon tasdiqlangan."
        if state != f"pending_button:{prompt_id}":
            return "Bu tugma aynan shu toʻlov xabariga bogʻlanmagan."
        try:
            sent_id = await _send_as_oisha(chat_id, original_id, CONFIRMED_MESSAGE)
            if not sent_id:
                return "Bot eslatmani yubora olmadi."
            await db.set_state(key, f"confirmed_button:{prompt_id}")
        except Exception as exc:
            logger.warning("[PAYMENT_REQUEST] Confirmation reply not sent", error_type=type(exc).__name__)
            return "Bot eslatmani yubora olmadi. Qayta urinib koʻring."
    return "Toʻlov tasdiqlandi."


async def sales_payment_congrats_handler(event: Any) -> None:
    """Send a verification request without treating the card as received funds."""
    if not parse_payment_card(getattr(event.message, "message", None) or ""):
        return
    sender = await event.get_sender()
    if not sender or getattr(sender, "bot", False) or is_quiet_hours():
        return
    db = app_ctx.msg_controller.db if app_ctx.msg_controller else None
    if not db:
        logger.warning("[PAYMENT_REQUEST] DB unavailable; skipping acknowledgement.")
        return
    chat_id, original_id = int(event.chat_id), int(event.id)
    key = _state_key(chat_id, original_id)
    async with _LOCKS[hash(key) % len(_LOCKS)]:
        if await db.get_state(key):
            return
        await db.set_state(key, "pending_verification")
        try:
            prompt_id = await _send_as_oisha(
                chat_id, original_id, PENDING_MESSAGE + "\n\nDilbar, iltimos, tasdiqlang.",
                original_id=original_id,
            )
            if prompt_id:
                await db.set_state(key, f"pending_button:{prompt_id}")
        except Exception as exc:
            logger.warning("[PAYMENT_REQUEST] Reply not sent by bot", error_type=type(exc).__name__)
