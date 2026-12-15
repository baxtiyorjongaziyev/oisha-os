"""Serverdagi Telegram MCP (egasining ulangan akkaunti) orqali faqat oʻqish.

Oisha userboti ulanmagan boʻlsa (`userbot_unauthorized`), nom tekshiruvi roʻyxati va
#tekshiruv eslatmasi Telegram tarixini shu yerdan oʻqiydi. Collector kutgan Telethon
usullarining kichik qismini beradi: `iter_messages` va `iter_dialogs`.
Faqat oʻqish asboblari chaqiriladi: get_history, search_messages, list_chats.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, AsyncIterator, Dict, List, Optional

logger = logging.getLogger("NameCheckMcpReader")

READ_TOOLS = frozenset({"get_history", "search_messages", "list_chats", "list_messages"})
FROM_USER_SCAN_LIMIT = 8000  # 30 kunlik Sotuv guruhi (~3–4 ming xabar) toʻliq sigʻadi
_EMPTY_PREFIXES = ("No messages found",)
_PDF_SUFFIX = ".pdf"


@dataclass
class McpMessage:
    id: int
    date: datetime
    message: str
    sender_id: Optional[int]
    reply_to: Any
    document: Any
    file: Any


def _parse_date(raw: Any) -> datetime:
    try:
        value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _sender_id(record: Dict[str, Any]) -> Optional[int]:
    raw = record.get("sender_id")
    if raw is None and isinstance(record.get("sender"), str) and "[id=" in record["sender"]:
        raw = record["sender"].rsplit("[id=", 1)[1].rstrip("]")
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def to_message(record: Dict[str, Any]) -> McpMessage:
    text = record.get("text") or ""
    if text == "[empty]":
        text = ""
    media = str(record.get("media") or "")
    document = file = None
    if media.startswith("document"):
        name = media.split(":", 1)[1].strip() if ":" in media else ""
        mime = "application/pdf" if name.lower().endswith(_PDF_SUFFIX) else ""
        document = True
        file = SimpleNamespace(name=name or None, mime_type=mime)
    reply = record.get("reply_to")
    return McpMessage(
        id=int(record["id"]),
        date=_parse_date(record.get("date")),
        message=text,
        sender_id=_sender_id(record),
        reply_to=SimpleNamespace(reply_to_msg_id=int(reply)) if reply else None,
        document=document,
        file=file,
    )


class McpReadError(RuntimeError):
    """Telegram MCP oʻqishi muvaffaqiyatsiz: boʻsh natija deb hisoblanmaydi."""


def parse_records(result: Any) -> List[Dict[str, Any]]:
    """CallToolResult yoki matndan `results` roʻyxatini oladi.

    Xato yoki tushunarsiz javob `McpReadError` koʻtaradi, chunki u "xabar yoʻq" degani emas.
    Faqat tasdiqlangan boʻsh javob ("No messages found...") boʻsh roʻyxat beradi.
    """
    if getattr(result, "isError", False):
        raise McpReadError("Telegram MCP returned an error")
    chunks = getattr(result, "content", None)
    raw = "".join(getattr(c, "text", "") for c in chunks) if chunks is not None else str(result or "")
    if raw.strip().startswith(_EMPTY_PREFIXES):
        return []
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise McpReadError("Telegram MCP returned a non-JSON answer") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise McpReadError("Telegram MCP answer has no results list")
    return [r for r in payload["results"] if isinstance(r, dict)]


class McpTelegramReader:
    """Collector uchun Telethon oʻrnini bosuvchi, faqat oʻqiydigan oʻqigich."""

    def __init__(self, upstream: Any):
        self.upstream = upstream

    async def _call(self, tool: str, arguments: Dict[str, Any]) -> List[Dict[str, Any]]:
        if tool not in READ_TOOLS:
            raise ValueError(f"read-only reader refuses {tool}")
        return parse_records(await self.upstream.call_tool(tool, arguments))

    async def history(self, chat: Any, limit: int) -> List[McpMessage]:
        return [to_message(r) for r in await self._call("get_history", {"chat_id": chat, "limit": int(limit)})]

    async def iter_messages(
        self, chat: Any, *, search: Optional[str] = None, limit: int = 100, from_user: Optional[int] = None,
    ) -> AsyncIterator[McpMessage]:
        if search:
            records = await self._call("search_messages", {"chat_id": chat, "query": search, "limit": int(limit)})
            messages = [to_message(r) for r in records]
        elif from_user is not None:
            # Serverda yuboruvchi boʻyicha filtr yoʻq: butun oraliqni (LOOKBACK_DAYS) oʻqib,
            # shu yerda ajratamiz, shunda eski replyʼlar ham tushib qolmaydi.
            from src.services.core.name_checks.collector import LOOKBACK_DAYS

            start = (datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d")
            records = await self._call("list_messages", {
                "chat_id": chat, "from_date": start, "limit": FROM_USER_SCAN_LIMIT,
            })
            messages = [to_message(r) for r in records]
        else:
            messages = await self.history(chat, limit)
        messages.sort(key=lambda m: m.date, reverse=True)
        for msg in messages:
            if from_user is not None and msg.sender_id != int(from_user):
                continue
            yield msg

    async def iter_dialogs(self, limit: int = 500) -> AsyncIterator[Any]:
        for row in await self._call("list_chats", {"limit": int(limit)}):
            chat_id = row.get("chat_id")
            if chat_id is None:
                continue
            title = row.get("title") or row.get("name") or ""
            yield SimpleNamespace(id=int(chat_id), name=title, entity=int(chat_id))


async def _userbot_ready(client: Any) -> bool:
    if client is None:
        return False
    try:
        return bool(await client.is_user_authorized())
    except Exception:
        return False


async def pick_reader(userbot: Any) -> Any:
    """Userbot ulangan boʻlsa uni, aks holda Telegram MCP oʻqigichini qaytaradi (yoki None)."""
    if await _userbot_ready(userbot):
        return userbot
    try:
        from src.services.core.telegram_mcp.upstream import UpstreamClient
        from src.settings import settings

        return McpTelegramReader(UpstreamClient(settings.TELEGRAM_MCP_UPSTREAM_URL))
    except Exception:
        logger.warning("[NAME_CHECK] Telegram MCP reader unavailable", exc_info=True)
        return None
