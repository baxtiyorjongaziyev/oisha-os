"""A sales-group payment card is a request for verification, not proof of payment.

No celebration, accounting status, or CRM action is triggered by the request.
Keep the existing handler name and state key for registration and deduplication.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

import structlog

from src.context import app_ctx
from src.time_utils import is_quiet_hours

logger = structlog.get_logger()

_FIELD_RE = re.compile(r"^[^\w]*(?P<label>[^:\n]+?)\s*:\s*(?P<value>.*?)\s*$")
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


async def _send_as_oisha(chat_id: int, reply_to: int, text: str) -> Optional[int]:
    """Oisha nomidan xabar yuborish: bot_client (ConnectionError da reconnect), soʻng userbot fallback."""
    bot_client = getattr(app_ctx, "bot_client", None)
    if bot_client:
        try:
            sent = await bot_client.send_message(chat_id, text, reply_to=reply_to, link_preview=False)
            return getattr(sent, "id", None)
        except ConnectionError:
            try:
                await bot_client.connect()
                sent = await bot_client.send_message(chat_id, text, reply_to=reply_to, link_preview=False)
                return getattr(sent, "id", None)
            except Exception as reconnect_exc:
                logger.warning(
                    f"[SALES_CONGRATS] bot_client reconnect muvaffaqiyatsiz ({type(reconnect_exc).__name__}), userbot fallback..."
                )
        except Exception as exc:
            logger.warning(
                f"[SALES_CONGRATS] bot_client orqali yuborilmadi ({type(exc).__name__}), userbot fallback qoʻllanmoqda..."
            )
    user_client = getattr(app_ctx, "client", None)
    if user_client:
        sent = await user_client.send_message(chat_id, text, reply_to=reply_to, link_preview=False)
        return getattr(sent, "id", None)
    raise RuntimeError("Neither bot_client nor userbot client available")


async def sales_payment_congrats_handler(event: Any) -> None:
    """Acknowledge a valid card without treating it as payment confirmation."""
    text = getattr(event.message, "message", None) or ""
    if not parse_payment_card(text):
        return

    sender = await event.get_sender()
    if not sender or getattr(sender, "bot", False) or is_quiet_hours():
        return

    db = app_ctx.msg_controller.db if app_ctx.msg_controller else None
    if not db:
        logger.warning("[PAYMENT_REQUEST] DB unavailable; skipping acknowledgement.")
        return

    chat_id, message_id = int(event.chat_id), int(event.id)
    state_key = f"sales_payment_congrats:{chat_id}:{message_id}"
    if await db.get_state(state_key):
        return
    await db.set_state(state_key, "pending_verification")

    try:
        await _send_as_oisha(chat_id, message_id, PENDING_MESSAGE)
    except Exception as exc:
        logger.warning("[PAYMENT_REQUEST] Acknowledgement not sent", error_type=type(exc).__name__)
