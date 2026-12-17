"""A sales-group payment card is a request for verification, not proof of payment.

Only Dilbar's explicit reply to the same card unlocks a single bot reminder.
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
_APPROVAL_RE = re.compile(r"(?:to'lov )?tasdiqlandi|to'lovni tasdiqlayman|tasdiqlayman|pul tushdi|to'lov tushdi")
_APPROVAL_NORMALIZE = str.maketrans({char: "'" for char in "‘’ʻʼ`"})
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


async def _send_as_oisha(chat_id: int, reply_to: int, text: str) -> Optional[int]:
    """Send as the bot only. Never use the personal Telegram session."""
    bot_client = getattr(app_ctx, "bot_client", None)
    if not bot_client:
        raise RuntimeError("bot_client unavailable")
    if hasattr(bot_client, "is_connected") and not bot_client.is_connected():
        await bot_client.connect()
    sent = await bot_client.send_message(chat_id, text, reply_to=reply_to, link_preview=False)
    return getattr(sent, "id", None)


def _is_dilbar(sender: Any) -> bool:
    staff = find_staff("dilbar")
    return bool(staff and staff.tg_user_id and getattr(sender, "id", None) == staff.tg_user_id)


async def sales_payment_congrats_handler(event: Any) -> None:
    """Track the request and acknowledge only an explicit, linked Dilbar reply."""
    text = getattr(event.message, "message", None) or ""
    card = parse_payment_card(text)
    normalized = text.casefold().translate(_APPROVAL_NORMALIZE).strip(" ✅☑️.!\n\t")
    approval = not card and bool(_APPROVAL_RE.fullmatch(normalized))
    if not card and not approval:
        return

    sender = await event.get_sender()
    if not sender or getattr(sender, "bot", False) or is_quiet_hours():
        return

    chat_id = int(event.chat_id)
    if approval:
        original_id = getattr(event.message, "reply_to_msg_id", None)
        if not original_id or not _is_dilbar(sender):
            return
    else:
        original_id = int(event.id)

    db = app_ctx.msg_controller.db if app_ctx.msg_controller else None
    if not db:
        logger.warning("[PAYMENT_REQUEST] DB unavailable; skipping acknowledgement.")
        return

    state_key = f"sales_payment_congrats:{chat_id}:{original_id}"
    async with _LOCKS[hash(state_key) % len(_LOCKS)]:
        state = await db.get_state(state_key)
        if approval:
            if state != "pending_verification":
                return
            response = CONFIRMED_MESSAGE
        else:
            if state:
                return
            # Track the card even if the bot cannot deliver the first notice.
            await db.set_state(state_key, "pending_verification")
            response = PENDING_MESSAGE
        try:
            sent_id = await _send_as_oisha(chat_id, original_id, response)
            if approval and sent_id:
                await db.set_state(state_key, "confirmed_notified")
        except Exception as exc:
            logger.warning("[PAYMENT_REQUEST] Reply not sent by bot", error_type=type(exc).__name__)
