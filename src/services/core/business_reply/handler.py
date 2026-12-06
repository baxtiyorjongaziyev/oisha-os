"""Telegram Business xabari: kontekst -> javob -> qoralama (egaga) yoki yuborish (mijozga).

Rejim `MRJON_BUSINESS_MODE` bilan: `off` | `draft` (standart) | `live`.
- draft: javob mijozga EMAS, egasiga bot orqali qoralama boʻlib boradi; mijoz xabari
  oʻqilgan deb belgilanmaydi (egasi oʻqilmagan chatni koʻrib turadi).
- live: mijozga Business ulanish orqali yuboriladi. Shikoyat soʻzlari, tungi soatlar,
  model "EGAGA" degan holat yoki "reply" ruxsati yoʻqligida baribir qoralamaga tushadi.
Model ishlamasa mijozga hech narsa yuborilmaydi, egasiga qisqa ogohlantirish boradi.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections import OrderedDict
from typing import Any, Dict, Optional, Set

from src.services.core.business_reply import context as ctx_mod
from src.services.core.business_reply import filters, llm

logger = logging.getLogger(__name__)

VALID_MODES = ("off", "draft", "live")
MAX_PARALLEL = 3
MAX_PENDING = 50
_tasks: Set[asyncio.Task] = set()
_seen: "OrderedDict[tuple, None]" = OrderedDict()
_slots = asyncio.Semaphore(MAX_PARALLEL)


def business_mode() -> str:
    mode = os.getenv("MRJON_BUSINESS_MODE", "draft").strip().lower()
    return mode if mode in VALID_MODES else "draft"


def _live_providers() -> Set[str]:
    """Javobi mijozga toʻgʻridan-toʻgʻri ketishi mumkin boʻlgan modellar (`MRJON_LIVE_PROVIDERS`).

    Asosiy model yiqilganda zaxiradagi kuchsiz model (masalan groq) mijozga bemaʼni gap
    yozgan (2026-12-06); endi uning javobi faqat egasiga qoralama boʻlib boradi.
    """
    raw = os.getenv("MRJON_LIVE_PROVIDERS", "anthropic,gemini")
    return {p.strip().lower() for p in raw.split(",") if p.strip()}


def _bot_token() -> str:
    from src.settings import settings

    token = settings.BOT_TOKEN.get_secret_value() if settings.BOT_TOKEN else ""
    return os.environ.get("BOT_TOKEN") or token


def _connection(connection_id: str) -> Dict[str, Any]:
    from src.api.routes.state import api_state

    return api_state.business_connections.get(connection_id) or {}


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _owner_id(connection: Dict[str, Any]) -> int:
    """Business ulanish egasi. Bot API: `user.id`; eski yozuvlar: `user_id`."""
    from src.settings import settings

    configured = _int(getattr(settings, "OWNER_ID", 0))
    connected = _int((connection.get("user") or {}).get("id")) or _int(connection.get("user_id"))
    return connected or configured


def _authorized(connection: Dict[str, Any]) -> bool:
    """Faqat OWNER_ID ulagan akkaunt CRM kontekstini oladi (begona ulanish rad etiladi)."""
    from src.settings import settings

    configured = _int(getattr(settings, "OWNER_ID", 0))
    connected = _int((connection.get("user") or {}).get("id")) or _int(connection.get("user_id"))
    # OWNER_ID shart va ulanish egasi aniq shu boʻlishi kerak (nomaʼlum ulanish rad etiladi).
    return bool(configured) and connected == configured


async def _resolve_connection(connection_id: str, client: Any = None) -> Dict[str, Any]:
    """Keshda boʻlmasa (restartdan keyin) ulanishni Bot API dan soʻrab olish."""
    from src.api.routes.state import api_state

    cached = _connection(connection_id)
    if cached or not connection_id:
        return cached
    try:
        if client is None:
            from src.services.core.telegram.telegram_ai_features import TelegramBotAPI10Client

            client = TelegramBotAPI10Client(_bot_token())
        fetched = await asyncio.wait_for(
            client.call("getBusinessConnection", {"business_connection_id": connection_id}), 10
        )
    except Exception as exc:
        logger.warning("[BIZ] getBusinessConnection xato: %s", str(exc)[:200])
        return {}
    if isinstance(fetched, dict) and fetched.get("is_enabled", True):
        api_state.business_connections[connection_id] = fetched
        return fetched
    return {}


def _can_reply(connection: Dict[str, Any]) -> bool:
    rights = connection.get("rights") or {}
    return bool(rights.get("can_reply", connection.get("can_reply", False)))


def record_business_message(message: Dict[str, Any], *, owner: bool) -> None:
    """Egasi yoki mijoz yozgan Business xabarini zaxira tarixga yozish."""
    chat_id = (message.get("chat") or {}).get("id")
    text = str(message.get("text") or message.get("caption") or "").strip()
    if not _authorized(_connection(str(message.get("business_connection_id") or ""))):
        return  # begona ulanish xabari umumiy tarixga tushmaydi
    if chat_id and text:
        if owner:
            peer = message.get("chat") or {}
            if not (filters.is_team(peer) or str(peer.get("username") or "").lower().endswith("bot")):
                _learn_from_owner(int(chat_id), text, message.get("date"))  # jamoa/bot suhbati kirmaydi
        ctx_mod.record_message(int(chat_id), "Men" if owner else "Mijoz", text, message.get("date"))


def _learn_from_owner(chat_id: int, reply: str, ts: Any = None) -> None:
    """Egasi oʻzi javob yozdi: oxirgi mijoz gapi bilan juftlikni uslub xotirasiga qoʻshish."""
    from src.services.core.business_reply import style_memory

    rows = ctx_mod._memory_rows(chat_id)
    client_lines = []
    for _, who, text in reversed(rows):
        if who != "Mijoz":
            break
        client_lines.insert(0, text)
    if not client_lines:
        return
    try:
        style_memory.spawn(style_memory.learn(chat_id, " ".join(client_lines), reply, ts))
    except RuntimeError:
        pass


async def _kill_switch_pulled() -> bool:
    """Oishaning umumiy avto-javob kill switch (/pause_auto) Business live ni ham toʻxtatadi."""
    from src.services.api_server.helpers import _get_db_instance, _maybe_await
    from src.services.core.auto_reply_gate import FLAG_KILL_SWITCH

    try:
        db = await asyncio.wait_for(_maybe_await(_get_db_instance()), 5)
        if db is None:
            return True
        stored = await asyncio.wait_for(db.get_state(FLAG_KILL_SWITCH), 5)
        return stored is not None and str(stored).lower() in ("0", "false", "off", "no")
    except Exception:
        return True  # holatni oʻqib boʻlmasa live yuborilmaydi


async def _forced_draft_reason(text: str, draft: llm.Draft, connection: Dict[str, Any]) -> str:
    from src.services.core.auto_reply_gate import ESCALATION_TRIGGERS
    from src.time_utils import is_quiet_hours

    if await _kill_switch_pulled():
        return "avto-javob toʻxtatilgan (/pause_auto)"
    lowered = text.lower()
    trigger = next((t for t in ESCALATION_TRIGGERS if t in lowered), "")
    if trigger:
        return f"shikoyat belgisi: {trigger}"
    if draft.owner_reason:
        return draft.owner_reason
    if draft.provider not in _live_providers():
        return f"zaxira model ({draft.provider}) javobi tekshiruvsiz yuborilmaydi"
    if not _can_reply(connection):
        return "botda javob yozish ruxsati yoʻq"
    if is_quiet_hours():
        return "tungi soat (23:00-07:00)"
    return ""


def _draft_card(ctx: ctx_mod.ClientContext, client_text: str, draft: Optional[llm.Draft], note: str) -> str:
    who = ctx.name or "Mijoz"
    if ctx.username:
        who += f" @{ctx.username}"
    if ctx.phone:
        who += f" +{ctx.phone}"
    lines = [f"✍️ Mr.Jon qoralamasi | {who}", f"Mijoz: {client_text[:700]}", ""]
    if draft and draft.text:
        lines += ["Taklif:", draft.text, ""]
    if note:
        lines.append(f"Izoh: {note}")
    lines.append("Kontekst: " + (", ".join(ctx.sources) or "topilmadi"))
    if draft:
        lines.append(f"Model: {draft.provider}")
    return "\n".join(lines)


async def _send(client: Any, payload: Dict[str, Any]) -> bool:
    try:
        return bool(await client.call("sendMessage", payload))
    except Exception as exc:
        logger.warning("[BIZ] sendMessage xato: %s", str(exc)[:200])
        return False


async def _notify_owner(client: Any, owner_id: int, text: str) -> bool:
    if not owner_id:
        return False
    return await _send(client, {"chat_id": owner_id, "text": text[:4000]})


async def _send_live(client: Any, message: Dict[str, Any], connection_id: str, chat_id: int, text: str) -> bool:
    sent = await _send(client, {"business_connection_id": connection_id, "chat_id": chat_id, "text": text})
    msg_id = message.get("message_id")
    if sent and msg_id:
        try:
            await client.read_business_message(connection_id, int(chat_id), int(msg_id))
        except Exception as exc:
            logger.debug("[BIZ] read_business_message oʻtkazildi: %s", exc)
    if sent:
        ctx_mod.record_message(chat_id, "Men", text)
    return sent


async def process_business_message(message: Dict[str, Any], *, client: Any = None, mode: str = "") -> Dict[str, Any]:
    """Bitta mijoz xabarini toʻliq qayta ishlash. Natija holatini qaytaradi."""
    from src.services.core.telegram.telegram_ai_features import TelegramBotAPI10Client

    mode = mode or business_mode()
    connection_id = str(message.get("business_connection_id") or "")
    chat_id = int((message.get("chat") or {}).get("id") or 0)
    text = str(message.get("text") or message.get("caption") or "").strip()
    sender = message.get("from") or {}
    connection = _connection(connection_id)
    if not _authorized(connection):
        return {"status": "skipped", "reason": "unauthorized_connection"}
    owner_id = _owner_id(connection)
    client = client or TelegramBotAPI10Client(_bot_token())

    ctx = await ctx_mod.gather(
        chat_id, owner_id=owner_id, name=str(sender.get("first_name") or ""),
        username=str(sender.get("username") or ""), message_id=int(message.get("message_id") or 0),
    )
    if ctx.owner_replied_last:
        return {"status": "skipped", "reason": "owner_already_replied"}
    if filters.is_staff_phone(ctx.phone):
        return {"status": "skipped", "reason": "team_member"}
    if ctx.newer_incoming:
        return {"status": "skipped", "reason": "newer_message_pending"}

    ctx.style = await _style_examples(text)
    draft = await llm.generate(ctx.to_prompt(), text)
    if draft is None:
        await _notify_owner(client, owner_id, _draft_card(ctx, text, None, "⚠️ Model javob bermadi, mijozga hech narsa yuborilmadi."))
        return {"status": "silent", "reason": "all_models_failed"}
    if draft.silent:
        return {"status": "silent", "reason": "no_reply_needed", "provider": draft.provider}

    reason = "" if mode == "live" else "qoralama rejimi"
    reason = reason or await _forced_draft_reason(text, draft, connection)
    fresh = reason or await ctx_mod.still_latest(
        chat_id, owner_id=owner_id, message_id=int(message.get("message_id") or 0), expected_text=text[:1000]
    )
    if not fresh:
        return {"status": "skipped", "reason": "conversation_moved_on"}
    if not reason and await _kill_switch_pulled():
        reason = "avto-javob toʻxtatilgan (/pause_auto)"
    if not reason and await _send_live(client, message, connection_id, chat_id, draft.text):
        return {"status": "sent", "provider": draft.provider}
    note = reason or "yuborib boʻlmadi"
    await _notify_owner(client, owner_id, _draft_card(ctx, text, draft, note))
    return {"status": "draft", "reason": note, "provider": draft.provider}


async def _style_examples(text: str):
    from src.services.core.business_reply import style_memory

    try:
        return await asyncio.wait_for(style_memory.examples(text), 10)
    except Exception:
        logger.debug("[BIZ] uslub namunalari olinmadi", exc_info=True)
        return []


def _claim(message: Dict[str, Any]) -> bool:
    """Telegram qayta yuborgan bir xil xabarga ikki marta ishlov bermaslik."""
    key = (message.get("business_connection_id"), (message.get("chat") or {}).get("id"), message.get("message_id"))
    if key[2] is None or key in _seen:
        return key[2] is None
    _seen[key] = None
    while len(_seen) > 2000:
        _seen.popitem(last=False)
    return True


def _release(message: Dict[str, Any]) -> None:
    key = (message.get("business_connection_id"), (message.get("chat") or {}).get("id"), message.get("message_id"))
    _seen.pop(key, None)


async def _run_safely(message: Dict[str, Any]) -> None:
    try:
        async with _slots:
            result = await process_business_message(message)
        logger.info("[BIZ] chat=%s natija=%s", (message.get("chat") or {}).get("id"), result)
    except Exception:
        _release(message)  # Telegram qayta yuborsa, yana ishlov berilsin
        logger.exception("[BIZ] Business xabarini qayta ishlashda xato (mijozga hech narsa ketmadi)")


async def handle_business_message(message: Dict[str, Any]) -> Dict[str, Any]:
    """Webhook uchun: xabarni fon vazifasiga qoʻyadi va darhol javob qaytaradi."""
    mode = business_mode()
    if mode == "off":
        return {"handled": False, "reason": "business_mode_off"}
    if not _authorized(await _resolve_connection(str(message.get("business_connection_id") or ""))):
        return {"handled": False, "reason": "unauthorized_connection"}
    if not _claim(message):
        return {"handled": False, "reason": "duplicate_update"}
    # Navbat toʻla boʻlsa ham yozib qoʻyamiz: eski qoralama yangi gapni koʻrmay ketmasin.
    record_business_message(message, owner=False)
    skip = filters.skip_reason(message)
    if skip:
        return {"handled": False, "reason": skip}  # tarixga yozildi, lekin qoralama kerak emas
    if len(_tasks) >= MAX_PENDING:
        logger.warning("[BIZ] navbat toʻla (%s), xabar oʻtkazildi", len(_tasks))
        return {"handled": False, "reason": "busy"}
    task = asyncio.create_task(_run_safely(message))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"ok": True, "handled": True, "update_type": "business_message", "queued": True, "mode": mode}
