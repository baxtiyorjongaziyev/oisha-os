"""Sotuvchilarga "#tekshiruv Nom" deb yozishni oʻrgatish.

1. Bir martalik yoʻriqnoma: deploydan keyingi birinchi ish kuni 10:00 da Sotuv guruhiga.
2. Eslatma: sotuvchi nomni tekshiruvga hashtagsiz bersa, Oisha xabariga javob qilib
   toʻgʻri shaklni koʻrsatadi. Har sotuvchiga kuniga koʻpi bilan bir marta.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from typing import Any, Iterable, Optional

from src.services.core.name_checks.models import expert_card

logger = logging.getLogger("TekshiruvCoach")

INTRO_KEY = "tekshiruv_coach_intro_sent"
REMIND_PREFIX = "tekshiruv_coach_reminded:"
POLL_KEY = "tekshiruv_coach_last_seen_id"
INTRO_HOUR = 10

_TAG_RE = re.compile(r"#tekshiruv\b", re.IGNORECASE)
_CHECK_RE = re.compile(r"tekshir|проверь|проверка|проверить", re.IGNORECASE)
_TOPIC_RE = re.compile(
    r"\bnom|\bism|naming|\bbrend|patent|\bbaza|hasan|название|имя", re.IGNORECASE
)


def enabled() -> bool:
    value = os.getenv("TEKSHIRUV_COACH_ENABLED", "1").strip().lower()
    return value not in {"0", "false", "no", "off"}


def looks_like_unlabeled_request(text: str) -> bool:
    """Nomni tekshiruvga berish, lekin #tekshiruv yozilmagan xabar."""
    body = (text or "").strip()
    if not body or _TAG_RE.search(body) or expert_card(body):
        return False
    if "tasdiqlash" in body.lower():
        return False
    return bool(_CHECK_RE.search(body) and _TOPIC_RE.search(body))


def reminder_text(first_name: str) -> str:
    return (
        f"{first_name}, nomni tekshiruvga berayotgan boʻlsangiz, xabarni shunday boshlang:\n"
        "#tekshiruv Nom\n"
        "Masalan: #tekshiruv Surfa\n"
        "Shunda nom ertalab Hasanboyning roʻyxatiga tushadi va javobsiz qolmaydi. "
        "Shu xabarni qayta yozib yuborsangiz kifoya."
    )


def intro_text(sellers: Iterable[str]) -> str:
    names = ", ".join(s for s in sellers if s)
    head = f"{names}, qisqa yoʻriqnoma 📝\n\n" if names else "Qisqa yoʻriqnoma 📝\n\n"
    return (
        head
        + "Hasanboyga nomni tekshiruvga berganda xabarni #tekshiruv bilan boshlang:\n"
        "#tekshiruv Nom\n"
        "Masalan: #tekshiruv Surfa\n\n"
        "Nega: shunday yozilgan nomlar har kuni 09:30 da Hasanboyning roʻyxatiga tushadi "
        "va unutilmaydi. Pullik ekspert tekshiruvi toʻlov kartasidan oʻzi olinadi, "
        "unga hashtag shart emas.\n\n"
        "Hashtagsiz yozsangiz, men eslatib qoʻyaman."
    )


def _first_name(member: Any) -> str:
    name = str(getattr(member, "name", "") or "").strip()
    return name.split()[0] if name else "Hurmatli hamkasb"


def _seller_for(sender_id: Optional[int]) -> Optional[Any]:
    if not sender_id:
        return None
    from src.services.core.crm.team_roster import find_staff

    member = find_staff(int(sender_id))
    return member if member and getattr(member, "role", "") == "seller" else None


async def remind_if_needed(
    *, text: str, sender_id: Optional[int], chat_id: int, message_id: int, db: Any, send: Any, now: datetime,
) -> bool:
    """Hashtagsiz soʻrov boʻlsa sotuvchiga bir marta eslatadi. Yuborilsa True."""
    from src.time_utils import is_quiet_hours

    if not (enabled() and db) or is_quiet_hours(now):
        return False
    if not looks_like_unlabeled_request(text):
        return False
    seller = _seller_for(sender_id)
    if not seller:
        return False
    key = f"{REMIND_PREFIX}{seller.slug}:{now:%Y-%m-%d}"
    if await db.get_state(key):
        return False
    await db.set_state(key, "sent")
    try:
        await send(int(chat_id), int(message_id), reminder_text(_first_name(seller)))
    except Exception:
        logger.warning("[TEKSHIRUV_COACH] reminder not sent", exc_info=True)
        await db.set_state(key, None)  # yuborilmadi: keyingi soʻrovda qayta urinadi
        return False
    logger.info("[TEKSHIRUV_COACH] reminded %s msg=%s", seller.slug, message_id)
    return True


async def maybe_remind(event: Any, *, db: Any, send: Any, now: datetime) -> bool:
    """Telethon hodisasi uchun (userbot ulangan boʻlsa)."""
    text = getattr(getattr(event, "message", None), "message", None) or ""
    return await remind_if_needed(
        text=text, sender_id=getattr(event, "sender_id", None), chat_id=int(event.chat_id),
        message_id=int(event.id), db=db, send=send, now=now,
    )


async def poll_sales_group(*, now: datetime, userbot: Any, bot: Any, db: Any) -> int:
    """Userbot ulanmagan boʻlsa: Sotuv guruhining yangi xabarlarini Telegram MCP orqali oʻqiydi.

    Birinchi aylanishda faqat oxirgi xabar raqamini eslab qoladi (eski xabarlarga eslatmaydi).
    Qaytaradi: yuborilgan eslatmalar soni.
    """
    if not (enabled() and bot and db):
        return 0
    from src.schedulers.remote_staff_checkin_scheduler import SALES_GROUP_ID
    from src.services.core.name_checks.mcp_reader import McpTelegramReader, pick_reader

    reader = await pick_reader(userbot)
    if not isinstance(reader, McpTelegramReader):
        return 0  # userbot ulangan: Telethon handler ishlaydi
    messages = await reader.history(SALES_GROUP_ID, 60)
    if not messages:
        return 0
    last_seen = int(await db.get_state(POLL_KEY) or 0)
    newest = max(m.id for m in messages)
    await db.set_state(POLL_KEY, max(newest, last_seen))
    if not last_seen:
        return 0

    async def send(chat_id: int, reply_to: int, text: str) -> None:
        await bot.send_message(chat_id=chat_id, text=text, reply_to_message_id=reply_to)

    sent = 0
    for msg in sorted(messages, key=lambda m: m.id):
        if msg.id <= last_seen:
            continue
        if await remind_if_needed(text=msg.message, sender_id=msg.sender_id, chat_id=SALES_GROUP_ID,
                                  message_id=msg.id, db=db, send=send, now=now):
            sent += 1
    return sent


async def run_intro(*, now: datetime, bot: Any, db: Any) -> bool:
    """Bir martalik yoʻriqnoma, 10:00–10:14 oraligʻida. Yuborilsa True."""
    if not (enabled() and bot and db) or now.hour != INTRO_HOUR or now.minute >= 15:
        return False
    if await db.get_state(INTRO_KEY):
        return False
    from src.schedulers.remote_staff_checkin_scheduler import SALES_GROUP_ID
    from src.services.core.crm.team_roster import get_active_staff

    await db.set_state(INTRO_KEY, {"status": "sending"})
    sellers = get_active_staff(include_owner=False, roles=["seller"])
    labels = [m.tg_username or _first_name(m) for m in sellers]
    try:
        sent = await bot.send_message(chat_id=SALES_GROUP_ID, text=intro_text(labels))
    except Exception:
        logger.error("[TEKSHIRUV_COACH] intro send failed", exc_info=True)
        await db.set_state(INTRO_KEY, None)
        return False
    await db.set_state(INTRO_KEY, {"status": "sent", "message_id": getattr(sent, "message_id", None)})
    logger.info("[TEKSHIRUV_COACH] intro sent")
    return True
