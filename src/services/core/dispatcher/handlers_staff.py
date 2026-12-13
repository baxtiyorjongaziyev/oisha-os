"""@jonairobot: rahbar xodimni ishga oladi yoki ishdan boʻshatadi.

Faqat rahbar (``OWNER_ID``), faqat shaxsiy chatda. Boshqa chatdagi xuddi shunday
matn bu handlerga tushmaydi (filtr dekoratorda), boshqa handlerlar ishlayveradi.

- "Aziza Karimova ishga kirdi, lavozimi sotuv menejeri, @aziza_jb" — darhol qoʻshiladi.
- "Aziza ishdan ketdi" — avval nima oʻzgarishi koʻrsatiladi, ✅ bosilsa bajariladi
  (egasi, 2026-12-11: "Avval tasdiq soʻrasin").
"""
from __future__ import annotations

import logging
import secrets
import time
from typing import Any, Dict, Tuple

from src.services.core.crm import staff_lifecycle as lifecycle

logger = logging.getLogger("StaffHandler")

CONFIRM_TTL_SEC = 30 * 60
TRIGGER_RE = (
    r"(?is)^\s*(/ishga_ol|/bo.?shat|[^,\n]+?\s+ishga\s+(kirdi|olindi|qabul\s+qilindi)\b"
    r"|[^,\n]+?\s+ishdan\s+(ketdi|chiqdi|bo.?shatildi|bo.?shadi|haydaldi)\b)"
)
USAGE = (
    "Namuna:\n"
    "• <code>Aziza Karimova ishga kirdi, lavozimi sotuv menejeri, @aziza_jb</code>\n"
    "• <code>Aziza Karimova ishdan ketdi</code>"
)

_pending: Dict[str, Tuple[str, str, float]] = {}  # token -> (slug, name, expires_at)


def _new_token(slug: str, name: str) -> str:
    now = time.time()
    for key in [k for k, v in _pending.items() if v[2] < now]:
        _pending.pop(key, None)
    token = secrets.token_hex(6)
    _pending[token] = (slug, name, now + CONFIRM_TTL_SEC)
    return token


def _take_token(token: str) -> Tuple[str, str] | None:
    item = _pending.pop(token, None)
    if item is None or item[2] < time.time():
        return None
    return item[0], item[1]


def _actor(obj: Any) -> str:
    return f"tg:{getattr(getattr(obj, 'from_user', None), 'id', '')}"


async def handle_staff_message(message: Any, *, answer_buttons: Any = None) -> None:
    cmd = lifecycle.parse_staff_command(getattr(message, "text", "") or "")
    if cmd is None:
        await message.answer(USAGE, parse_mode="HTML")
        return
    if cmd.kind == "hire":
        result = await lifecycle.apply_hire(cmd, actor=_actor(message))
        await message.answer("\n".join(result.lines))
        return
    found = lifecycle.resolve_for_fire(cmd.name)
    if not found.ok or found.member is None:
        await message.answer("\n".join(found.lines))
        return
    member = found.member
    token = _new_token(member.slug, member.name)
    text = "\n".join(lifecycle.fire_preview(member)) + "\n\nTasdiqlaysizmi? (30 daqiqa amal qiladi)"
    await message.answer(text, reply_markup=answer_buttons(token) if answer_buttons else None)


async def handle_staff_decision(callback: Any) -> None:
    pieces = str(getattr(callback, "data", "") or "").split(":")
    if len(pieces) != 3:
        await callback.answer()
        return
    _, decision, token = pieces
    item = _take_token(token)
    msg = getattr(callback, "message", None)
    if item is None:
        await callback.answer("Tasdiq muddati oʻtgan. Buyruqni qayta yozing.", show_alert=True)
        return
    slug, name = item
    if decision != "yes":
        await callback.answer("Bekor qilindi")
        if msg is not None:
            await msg.edit_text(f"❌ {name}: hech narsa oʻzgarmadi.")
        return
    found = lifecycle.resolve_for_fire(name)
    if not found.ok or found.member is None or found.member.slug != slug:
        await callback.answer("Xodim allaqachon roʻyxatda yoʻq.", show_alert=True)
        return
    await callback.answer("Bajarilmoqda…")
    try:
        result = await lifecycle.apply_fire(found.member, actor=_actor(callback))
        text = "\n".join(result.lines)
    except Exception:
        logger.exception("[STAFF] boʻshatish xatosi: %s", slug)
        text = f"❌ {name}: xato chiqdi, roʻyxatlarni tekshiring."
    if msg is not None:
        await msg.edit_text(text)


def register_staff_handlers(dp: Any, *, owner_id: int) -> None:
    if not owner_id:
        logger.warning("[STAFF] OWNER_ID yoʻq: xodim buyruqlari yoqilmadi")
        return
    from aiogram import F
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    def buttons(token: str) -> Any:
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Ha, boʻshatilsin", callback_data=f"staff:yes:{token}"),
            InlineKeyboardButton(text="❌ Yoʻq", callback_data=f"staff:no:{token}"),
        ]])

    owner_private = (F.from_user.id == int(owner_id)) & (F.chat.type == "private")

    @dp.message(owner_private, F.text.regexp(TRIGGER_RE))
    async def _staff_cmd(message: Any) -> None:
        await handle_staff_message(message, answer_buttons=buttons)

    @dp.callback_query(F.data.startswith("staff:"), F.from_user.id == int(owner_id))
    async def _staff_decision(callback: Any) -> None:
        await handle_staff_decision(callback)
