"""ChatGPT Dot ↔ Oisha koʻprigi (Google Sheets orqali).

Dot "Dot takliflari" varagʻiga ``holat=yangi`` qatorlar qoʻshadi. Oisha har 10 daqiqada
ularni oʻqiydi, menejerning leads topicʻiga "Tasdiqlash" / "Rad etish" tugmalari bilan
yuboradi va ``holat`` ni yangilaydi. Mijozga hech narsa avtomatik yuborilmaydi —
tasdiqdan keyin ham xabarni menejer oʻzi yuboradi.

Env: ``DOT_BRIDGE_ENABLED`` (default off), ``DOT_BRIDGE_SHEET_ID``,
``HISOBCHI_GSHEET_CREDS_FILE`` (service account, Hisobchi bilan umumiy).
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
from typing import Any, Dict, List, Optional

from src.time_utils import get_local_now, is_quiet_hours

logger = logging.getLogger(__name__)

SHEET_TITLE = "Dot takliflari"
HEADERS = [
    "id", "created_at", "mijoz", "amocrm_lead_id", "menejer",
    "kanal", "xabar_matni", "holat", "oisha_izoh",
]
STATUS_NEW = "yangi"
STATUS_SENT = "yuborildi_tasdiqqa"
STATUS_APPROVED = "tasdiqlandi"
STATUS_REJECTED = "rad_etildi"

SALES_GROUP_ID = -1003854308552
MANAGER_TOPICS = {"rayxona": 2976, "mumtozmaxal": 120, "shahnoza": 122}

CB_APPROVE = "dotok:"
CB_REJECT = "dotno:"
_GSHEET_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def is_enabled() -> bool:
    return os.getenv("DOT_BRIDGE_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}


def topic_for(manager: str) -> Optional[int]:
    return MANAGER_TOPICS.get(str(manager or "").strip().lower())


def _status_col() -> int:
    return HEADERS.index("holat") + 1


def _open_worksheet() -> Any:
    """Hisobchi bilan bir xil service-account orqali varaqni ochadi (sync)."""
    import gspread
    from google.oauth2.service_account import Credentials

    sheet_id = os.getenv("DOT_BRIDGE_SHEET_ID", "").strip()
    if not sheet_id:
        raise RuntimeError("DOT_BRIDGE_SHEET_ID yoʻq")
    cand = [
        os.getenv("HISOBCHI_GSHEET_CREDS_FILE", ""),
        "/home/ubuntu/.secrets/service_account.json",
        "data/service_account.json",
        "service_account.json",
    ]
    creds_file = next((p for p in cand if p and os.path.exists(p)), None)
    if not creds_file:
        raise RuntimeError("service account fayli topilmadi")
    creds = Credentials.from_service_account_file(creds_file, scopes=_GSHEET_SCOPES)
    book = gspread.authorize(creds).open_by_key(sheet_id)
    try:
        return book.worksheet(SHEET_TITLE)
    except gspread.WorksheetNotFound:
        ws = book.add_worksheet(title=SHEET_TITLE, rows=1000, cols=len(HEADERS))
        ws.append_row(HEADERS)
        return ws


def pending_rows(records: List[Dict[str, Any]]) -> List[tuple[int, Dict[str, Any]]]:
    """``holat=yangi`` qatorlar: (sheet qator raqami, yozuv). Sarlavha = 1-qator."""
    out = []
    for idx, rec in enumerate(records, start=2):
        if str(rec.get("holat") or "").strip().lower() == STATUS_NEW and str(rec.get("id") or "").strip():
            out.append((idx, rec))
    return out


def build_card(rec: Dict[str, Any]) -> str:
    lead = str(rec.get("amocrm_lead_id") or "").strip()
    lead_line = f"• <b>amoCRM:</b> <code>#{html.escape(lead)}</code>\n" if lead else ""
    return (
        "🤖 <b>Dot taklifi</b> — tasdiqlang\n\n"
        f"• <b>Mijoz:</b> {html.escape(str(rec.get('mijoz') or '-'))}\n"
        f"{lead_line}"
        f"• <b>Kanal:</b> {html.escape(str(rec.get('kanal') or '-'))}\n\n"
        f"<blockquote>{html.escape(str(rec.get('xabar_matni') or ''))}</blockquote>\n\n"
        "ℹ️ Tasdiqlangandan keyin ham mijozga xabarni <b>oʻzingiz</b> yuborasiz."
    )


def build_keyboard(row_id: str) -> Dict[str, Any]:
    return {"inline_keyboard": [[
        {"text": "✅ Tasdiqlash", "callback_data": f"{CB_APPROVE}{row_id}"[:64]},
        {"text": "❌ Rad etish", "callback_data": f"{CB_REJECT}{row_id}"[:64]},
    ]]}


def _default_bot() -> Any:
    from src import config
    from src.services.core.telegram.ai_features.bot_api_client import TelegramBotAPI10Client

    token = config.BOT_TOKEN
    token = token.get_secret_value() if hasattr(token, "get_secret_value") else str(token or "")
    return TelegramBotAPI10Client(token) if token else None


async def poll_and_dispatch(*, ws: Any = None, bot: Any = None, now: Any = None) -> int:
    """Yangi takliflarni menejerlarga yuboradi. Qaytaradi: yuborilganlar soni."""
    if not is_enabled():
        return 0
    if is_quiet_hours(now or get_local_now()):
        return 0
    ws = ws or await asyncio.to_thread(_open_worksheet)
    bot = bot or _default_bot()
    if bot is None:
        logger.warning("[DOT-BRIDGE] BOT_TOKEN yoʻq")
        return 0
    records = await asyncio.to_thread(ws.get_all_records)
    sent = 0
    for row_no, rec in pending_rows(records):
        topic = topic_for(rec.get("menejer"))
        if topic is None:
            await asyncio.to_thread(ws.update_cell, row_no, _status_col() + 1,
                                    f"nomaʼlum menejer: {rec.get('menejer')}")
            continue
        try:
            await bot.call("sendMessage", {
                "chat_id": SALES_GROUP_ID,
                "message_thread_id": topic,
                "text": build_card(rec),
                "parse_mode": "HTML",
                "reply_markup": build_keyboard(str(rec["id"]).strip()),
            })
        except Exception as exc:
            logger.warning("[DOT-BRIDGE] id=%s yuborilmadi: %s", rec.get("id"), type(exc).__name__)
            continue
        await asyncio.to_thread(ws.update_cell, row_no, _status_col(), STATUS_SENT)
        sent += 1
    if sent:
        logger.info("[DOT-BRIDGE] %s ta taklif tasdiqqa yuborildi", sent)
    return sent


def find_row(ws: Any, row_id: str) -> Optional[int]:
    ids = ws.col_values(HEADERS.index("id") + 1)
    for idx, value in enumerate(ids[1:], start=2):
        if str(value).strip() == row_id:
            return idx
    return None


async def apply_decision(row_id: str, approved: bool, who: str, *, ws: Any = None) -> bool:
    ws = ws or await asyncio.to_thread(_open_worksheet)
    row_no = await asyncio.to_thread(find_row, ws, row_id)
    if row_no is None:
        return False
    status = STATUS_APPROVED if approved else STATUS_REJECTED
    note = f"{status}: {who} {get_local_now():%Y-%m-%d %H:%M}"
    await asyncio.to_thread(ws.update_cell, row_no, _status_col(), status)
    await asyncio.to_thread(ws.update_cell, row_no, _status_col() + 1, note)
    return True


async def handle_callback(data: str, event: Any) -> None:
    """Telethon CallbackQuery: ``dotok:<id>`` / ``dotno:<id>``."""
    from telethon import Button

    approved = data.startswith(CB_APPROVE)
    row_id = data.split(":", 1)[1]
    sender = await event.get_sender()
    who = getattr(sender, "first_name", None) or str(getattr(event, "sender_id", ""))
    try:
        ok = await apply_decision(row_id, approved, who)
    except Exception as exc:
        logger.error("[DOT-BRIDGE] callback xatosi id=%s: %s", row_id, type(exc).__name__)
        await event.answer("⚠️ Jadvalga yozilmadi, qayta urining.")
        return
    if not ok:
        await event.answer("Taklif jadvalda topilmadi.")
        return
    label = "✅ Tasdiqlandi" if approved else "❌ Rad etildi"
    await event.answer(label)
    try:
        msg = await event.get_message()
        await event.edit(f"{msg.text}\n\n<b>{label}</b> — {html.escape(who)}",
                         parse_mode="html", buttons=None)
    except Exception as exc:
        logger.debug("[DOT-BRIDGE] edit xatosi: %s", exc)
