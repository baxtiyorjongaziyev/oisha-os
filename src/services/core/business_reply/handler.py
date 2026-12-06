"""Telegram Business xabari: kontekst -> javob -> qoralama (egaga) yoki yuborish (mijozga).

Rejim `MRJON_BUSINESS_MODE` bilan: `off` | `draft` (standart) | `live`.
- draft: javob mijozga EMAS, egasiga bot orqali "✅ Yuborish" tugmali qoralama boʻlib boradi;
  mijoz xabari oʻqilgan deb belgilanmaydi.
- live: mijozga Business ulanish orqali yuboriladi. Kill-switch, shikoyat soʻzlari, shaxsiy
  papka, tungi soatlar, "EGAGA" holati yoki ruxsat yoʻqligida qoralamaga tushadi.
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
from collections import OrderedDict
from typing import Any, Dict, Optional, Set

from src.services.core.business_reply import context as ctx_mod
from src.services.core.business_reply import llm

logger = logging.getLogger(__name__)

VALID_MODES = ("off", "draft", "live")
MAX_PARALLEL = 3
MAX_PENDING = 50
_MAX_PENDING_DRAFTS = 100
_PENDING_DRAFTS: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_tasks: Set[asyncio.Task] = set()
_seen: "OrderedDict[tuple, None]" = OrderedDict()
_slots = asyncio.Semaphore(MAX_PARALLEL)


def business_mode() -> str:
    mode = os.getenv("MRJON_BUSINESS_MODE", "draft").strip().lower()
    return mode if mode in VALID_MODES else "draft"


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
        return
    if chat_id and text:
        ctx_mod.record_message(int(chat_id), "Men" if owner else "Mijoz", text, message.get("date"))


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
        return True


async def _is_personal_contact(chat_id: int) -> bool:
    try:
        from src.entrypoint.filters import _excluded_folder_user_ids, _folder_exclusion_enabled

        if not _folder_exclusion_enabled():
            return False
        return int(chat_id) in await _excluded_folder_user_ids()
    except Exception:
        return False


async def _forced_draft_reason(
    chat_id: int, text: str, draft: llm.Draft, connection: Dict[str, Any]
) -> str:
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
    if await _is_personal_contact(chat_id):
        return "shaxsiy papkadagi kontakt"
    if not _can_reply(connection):
        return "botda javob yozish ruxsati yoʻq"
    if is_quiet_hours():
        return "tungi soat (23:00-07:00)"
    return ""


def _store_pending_draft(
    connection_id: str, chat_id: int, message_id: int, text: str, owner_id: int
) -> str:
    draft_id = secrets.token_hex(6)
    _PENDING_DRAFTS[draft_id] = {
        "connection_id": connection_id,
        "chat_id": int(chat_id),
        "message_id": int(message_id or 0),
        "text": text,
        "owner_id": int(owner_id or 0),
    }
    while len(_PENDING_DRAFTS) > _MAX_PENDING_DRAFTS:
        _PENDING_DRAFTS.popitem(last=False)
    return draft_id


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


async def _notify_owner(client: Any, owner_id: int, text: str, draft_id: str = "") -> bool:
    if not owner_id:
        return False
    payload: Dict[str, Any] = {"chat_id": owner_id, "text": text[:4000]}
    if draft_id:
        payload["reply_markup"] = {
            "inline_keyboard": [[
                {"text": "✅ Yuborish", "callback_data": f"bizdraft:send:{draft_id}"},
                {"text": "❌ Bekor", "callback_data": f"bizdraft:drop:{draft_id}"},
            ]]
        }
    return await _send(client, payload)


async def _send_live(
    client: Any, message: Dict[str, Any], connection_id: str, chat_id: int, text: str
) -> bool:
    sent = await _send(
        client, {"business_connection_id": connection_id, "chat_id": chat_id, "text": text}
    )
    msg_id = message.get("message_id")
    if sent and msg_id:
        try:
            await client.read_business_message(connection_id, int(chat_id), int(msg_id))
        except Exception as exc:
            logger.debug("[BIZ] read_business_message oʻtkazildi: %s", exc)
    if sent:
        ctx_mod.record_message(chat_id, "Men", text)
    return sent


async def execute_draft_action(
    action: str, draft_id: str, actor_id: int, *, client: Any = None
) -> Dict[str, Any]:
    """Egasi qoralama tugmasini bosganda yuborish yoki bekor qilish."""
    from src.services.core.telegram.telegram_ai_features import TelegramBotAPI10Client

    entry = _PENDING_DRAFTS.get(draft_id)
    if not entry:
        return {"ok": False, "message": "Qoralama eskirgan yoki topilmadi."}
    if entry.get("owner_id") and int(actor_id or 0) != int(entry["owner_id"]):
        return {"ok": False, "message": "Faqat egasi tasdiqlashi mumkin."}
    if action == "drop":
        _PENDING_DRAFTS.pop(draft_id, None)
        return {"ok": True, "status": "dropped", "message": "Qoralama bekor qilindi."}
    if action != "send":
        return {"ok": False, "message": "Nomaʼlum amal."}

    bot_client = client or TelegramBotAPI10Client(_bot_token())
    sent = await _send_live(
        bot_client, {"message_id": entry.get("message_id")}, entry["connection_id"], entry["chat_id"], entry["text"]
    )
    if sent:
        _PENDING_DRAFTS.pop(draft_id, None)
        return {"ok": True, "status": "sent", "message": "Javob mijozga yuborildi ✅"}
    return {"ok": False, "status": "failed", "message": "Yuborishda xatolik yuz berdi."}


async def process_business_message(
    message: Dict[str, Any], *, client: Any = None, mode: str = ""
) -> Dict[str, Any]:
    """Bitta mijoz xabarini toʻliq qayta ishlash. Natija holatini qaytaradi."""
    from src.services.core.telegram.telegram_ai_features import TelegramBotAPI10Client

    mode = mode or business_mode()
    connection_id = str(message.get("business_connection_id") or "")
    chat_id = _int((message.get("chat") or {}).get("id"))
    text = str(message.get("text") or message.get("caption") or "").strip()
    sender = message.get("from") or {}
    msg_id = _int(message.get("message_id"))
    msg_date = _int(message.get("date"))
    connection = _connection(connection_id)
    if not _authorized(connection):
        return {"status": "skipped", "reason": "unauthorized_connection"}
    owner_id = _owner_id(connection)
    client = client or TelegramBotAPI10Client(_bot_token())

    ctx = await ctx_mod.gather(
        chat_id, owner_id=owner_id, name=str(sender.get("first_name") or ""),
        username=str(sender.get("username") or ""), message_id=msg_id,
        message_date=msg_date, client_text=text,
    )
    if ctx.owner_replied_last:
        return {"status": "skipped", "reason": "owner_already_replied"}
    if ctx.newer_incoming:
        return {"status": "skipped", "reason": "newer_message_pending"}

    draft = await llm.generate(ctx.to_prompt(), text)
    if draft is None:
        card = _draft_card(ctx, text, None, "⚠️ Model javob bermadi, mijozga hech narsa yuborilmadi.")
        await _notify_owner(client, owner_id, card)
        return {"status": "silent", "reason": "all_models_failed"}
    if draft.silent:
        return {"status": "silent", "reason": "no_reply_needed", "provider": draft.provider}

    reason = "" if mode == "live" else "qoralama rejimi"
    reason = reason or await _forced_draft_reason(chat_id, text, draft, connection)
    fresh = reason or await ctx_mod.still_latest(
        chat_id, owner_id=owner_id, message_id=msg_id, expected_text=text[:1000]
    )
    if not fresh:
        return {"status": "skipped", "reason": "conversation_moved_on"}
    if not reason and await _kill_switch_pulled():
        reason = "avto-javob toʻxtatilgan (/pause_auto)"
    if not reason and await _send_live(client, message, connection_id, chat_id, draft.text):
        return {"status": "sent", "provider": draft.provider}
    note = reason or "yuborib boʻlmadi"
    draft_id = (
        _store_pending_draft(connection_id, chat_id, msg_id, draft.text, owner_id)
        if (draft.text and connection_id and _can_reply(connection))
        else ""
    )
    await _notify_owner(client, owner_id, _draft_card(ctx, text, draft, note), draft_id=draft_id)
    return {"status": "draft", "reason": note, "provider": draft.provider, "draft_id": draft_id}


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
        _release(message)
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
    record_business_message(message, owner=False)
    if len(_tasks) >= MAX_PENDING:
        logger.warning("[BIZ] navbat toʻla (%s), xabar oʻtkazildi", len(_tasks))
        return {"handled": False, "reason": "busy"}
    task = asyncio.create_task(_run_safely(message))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"ok": True, "handled": True, "update_type": "business_message", "queued": True, "mode": mode}


def register_business_draft_callbacks(dispatcher: Any) -> None:
    """Aiogram dispatcher uchun `bizdraft:send:<id>` va `bizdraft:drop:<id>` callback ulagichi."""
    from aiogram import F

    @dispatcher.callback_query(F.data.startswith("bizdraft:"))
    async def _on_bizdraft(query: Any) -> None:
        parts = str(query.data or "").split(":", 2)
        if len(parts) != 3:
            await query.answer("Notoʻgʻri tugma", show_alert=False)
            return
        _, action, draft_id = parts
        actor_id = _int(getattr(getattr(query, "from_user", None), "id", 0))
        res = await execute_draft_action(action, draft_id, actor_id)
        await query.answer(res.get("message", ""), show_alert=not res.get("ok", False))
        if res.get("ok") and getattr(query, "message", None):
            try:
                suffix = "\n\n✅ Mijozga yuborildi." if action == "send" else "\n\n❌ Bekor qilindi."
                orig = getattr(query.message, "text", "") or ""
                await query.message.edit_text((orig + suffix)[:4000], reply_markup=None)
            except Exception:
                logger.debug("[BIZ] qoralama xabarini tahrirlab boʻlmadi", exc_info=True)
