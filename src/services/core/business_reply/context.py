"""Mijoz haqida 360° kontekst: yozishma tarixi, telefon, amoCRM, zapis transkriptlari, umumiy guruhlar.

Har bir manba alohida va vaqt chegarasi bilan oʻqiladi. Bittasi yiqilsa qolganlari ishlayveradi,
hech qachon istisno tashqariga chiqmaydi. Telethon qismlari faqat userbot aynan Business
ulangan akkaunt (owner) boʻlsa ishlaydi, aks holda boshqa akkauntning chatlari aralashib ketadi.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional, Tuple

from src.services.core.business_reply import calls as calls_mod
from src.services.core.business_reply import crm_context as crm_mod

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 40
GROUP_LIMIT = 5
SOURCE_TIMEOUT = 12.0
CALLS_TIMEOUT = 45.0
MAX_CHATS = 500
_PHONE_CANDIDATE_RE = re.compile(r"(?:\+?998[\s\-()]*)?(?:\d[\s\-()]*){9,12}")
_MEMORY: "OrderedDict[int, Deque[Tuple[float, str, str]]]" = OrderedDict()
_mentions_username = crm_mod.mentions_username


@dataclass
class ClientContext:
    chat_id: int
    name: str = ""
    username: str = ""
    phone: str = ""
    history: List[str] = field(default_factory=list)
    groups: List[str] = field(default_factory=list)
    crm: List[str] = field(default_factory=list)
    calls: List[str] = field(default_factory=list)
    owner_replied_last: bool = False
    newer_incoming: bool = False
    history_verified: bool = False
    sources: List[str] = field(default_factory=list)

    def to_prompt(self) -> str:
        unknown = "nomaʼlum"
        handle = f" (@{self.username})" if self.username else ""
        phone = f"+{self.phone}" if self.phone else unknown
        parts = [f"Mijoz: {self.name or unknown}{handle}, tel: {phone}"]
        for title, rows in (
            ("amoCRM (kontakt, bitim, vazifa va izohlar)", self.crm),
            ("amoCRM qoʻngʻiroq zapislari va transkripsiyalari", self.calls),
            ("Umumiy Telegram guruhlar va u yerda oxirgi deyilgan gaplar", self.groups),
            ("Shu chatdagi yozishmalar tarixi (eskidan yangiga; Men = Baxtiyorjon)", self.history),
        ):
            parts.append(f"\n## {title}\n" + ("\n".join(rows) if rows else "maʼlumot yoʻq"))
        return "\n".join(parts)


def record_message(chat_id: int, who: str, text: str, ts: Optional[float] = None) -> None:
    """Business oqimidagi xabarni xotiraga yozish (userbot tarixini oʻqiy olmasa zaxira)."""
    if not text:
        return
    key = int(chat_id)
    buf = _MEMORY.pop(key, None) or deque(maxlen=HISTORY_LIMIT)
    buf.append((float(ts or datetime.now(timezone.utc).timestamp()), who, text[:1000]))
    _MEMORY[key] = buf
    while len(_MEMORY) > MAX_CHATS:
        _MEMORY.popitem(last=False)


def _memory_rows(chat_id: int) -> List[Tuple[float, str, str]]:
    return sorted(_MEMORY.get(int(chat_id)) or [], key=lambda row: int(row[0]))


def _fmt_time(value: Any) -> str:
    if isinstance(value, (int, float)) and value > 0:
        value = datetime.fromtimestamp(value, timezone.utc)
    if isinstance(value, datetime):
        from src.time_utils import get_local_now

        return value.astimezone(get_local_now().tzinfo).strftime("%d.%m %H:%M")
    return ""


def _digits(phone: str) -> str:
    return re.sub(r"\D+", "", str(phone or ""))


def _media_tag(msg: Any) -> str:
    if getattr(msg, "voice", None) or getattr(msg, "audio", None):
        return "[ovozli xabar]"
    if getattr(msg, "video_note", None) or getattr(msg, "video", None):
        return "[video]"
    if getattr(msg, "photo", None):
        return "[rasm]"
    doc = getattr(msg, "document", None) or getattr(msg, "media", None)
    fname = getattr(getattr(msg, "file", None), "name", None)
    if fname:
        return f"[fayl: {fname[:60]}]"
    return "[media]" if doc else ""


async def _guard(coro: Any, label: str, ctx: ClientContext, timeout: float = SOURCE_TIMEOUT) -> Any:
    try:
        result = await asyncio.wait_for(coro, timeout)
        if result is not False and result is not None:
            ctx.sources.append(label)
        return result
    except Exception as exc:
        logger.info("[BIZ-CTX] %s oʻqilmadi: %s", label, type(exc).__name__)
        return None


async def _owner_client(owner_id: int) -> Optional[Any]:
    """Userbot owner akkauntining oʻzi boʻlsa, Telethon klientini qaytaradi."""
    try:
        from src.context import app_ctx

        client = getattr(app_ctx, "client", None)
        if client is None or not owner_id:
            return None
        me = await asyncio.wait_for(client.get_me(), 8)
        return client if int(getattr(me, "id", 0) or 0) == int(owner_id) else None
    except Exception:
        logger.debug("[BIZ-CTX] userbot topilmadi", exc_info=True)
        return None


async def _load_history(
    client: Any, ctx: ClientContext, message_id: int, message_date: int = 0, client_text: str = ""
) -> bool:
    msgs = list(await client.get_messages(ctx.chat_id, limit=HISTORY_LIMIT) or [])
    by_id = {int(getattr(m, "id", 0) or 0): m for m in msgs if getattr(m, "id", None)}
    rows: List[str] = []
    for msg in reversed(msgs):
        body = (getattr(msg, "message", "") or "").strip()
        tag = _media_tag(msg)
        text = f"{tag} {body}".strip() if (tag and body) else (body or tag)
        if not text:
            continue
        reply_id = getattr(getattr(msg, "reply_to", None), "reply_to_msg_id", None)
        if reply_id and int(reply_id) in by_id:
            quoted = (getattr(by_id[int(reply_id)], "message", "") or "").strip()[:80]
            if quoted:
                text = f'(javoban: "{quoted}") {text}'
        who = "Men" if getattr(msg, "out", False) else "Mijoz"
        rows.append(f"[{_fmt_time(getattr(msg, 'date', None))}] {who}: {text[:600]}")

    if msgs:
        top = msgs[0]
        top_id = int(getattr(top, "id", 0) or 0)
        top_dt = getattr(top, "date", None)
        top_ts = top_dt.timestamp() if isinstance(top_dt, datetime) else 0.0
        top_out = bool(getattr(top, "out", False))
        top_text = (getattr(top, "message", "") or "").strip()
        if message_date > 0:
            ctx.history_verified = top_ts >= float(message_date) - 2.0 or (message_id > 0 and top_id >= message_id)
            ctx.owner_replied_last = top_out and top_ts >= float(message_date)
            ctx.newer_incoming = (not top_out) and top_ts > float(message_date) + 1.5 and top_text != client_text.strip()
        elif message_id > 0:
            ctx.history_verified = top_id >= message_id
            newer = top_id > message_id
            ctx.owner_replied_last = newer and top_out
            ctx.newer_incoming = newer and not top_out
    if client_text and (not rows or client_text[:80] not in rows[-1]):
        rows.append(f"[{_fmt_time(message_date or datetime.now(timezone.utc))}] Mijoz: {client_text[:600]}")
    ctx.history = rows
    return True


async def _load_profile(client: Any, ctx: ClientContext) -> bool:
    entity = await client.get_entity(ctx.chat_id)
    ctx.phone = ctx.phone or _digits(getattr(entity, "phone", "") or "")
    ctx.username = ctx.username or (getattr(entity, "username", "") or "")
    full = " ".join(x for x in (getattr(entity, "first_name", ""), getattr(entity, "last_name", "")) if x)
    ctx.name = ctx.name or full
    return True


def _rank_group(chat: Any, client_name: str, internal_ids: set[int]) -> Tuple[int, int]:
    cid = int(getattr(chat, "id", 0) or 0)
    if cid in internal_ids or (-1000000000000 - cid) in internal_ids:
        return (3, 999999)
    title = str(getattr(chat, "title", "") or "").lower()
    first = client_name.split()[0].lower() if client_name.strip() else ""
    name_hit = bool(first and len(first) >= 3 and first in title)
    members = int(getattr(chat, "participants_count", 0) or 0)
    is_mega = bool(getattr(chat, "megagroup", False) or getattr(chat, "broadcast", False))
    if name_hit:
        return (0, members)
    if not is_mega or (0 < members <= 40):
        return (1, members)
    return (2, members or 5000)


def _group_speaker(msg: Any, client_id: int) -> str:
    if getattr(msg, "out", False):
        return "Men"
    sid = getattr(msg, "sender_id", None)
    if sid is not None and int(sid) == int(client_id):
        return "Mijoz"
    sender = getattr(msg, "sender", None)
    name = " ".join(x for x in (getattr(sender, "first_name", ""), getattr(sender, "last_name", "")) if x)
    return name or getattr(sender, "title", "") or "Aʼzo"


async def _load_groups(client: Any, ctx: ClientContext) -> bool:
    from telethon.tl.functions.messages import GetCommonChatsRequest
    from src.settings import settings

    common = await client(GetCommonChatsRequest(user_id=ctx.chat_id, max_id=0, limit=30))
    raw_chats = [c for c in (getattr(common, "chats", None) or []) if not getattr(c, "broadcast", False)]
    if not raw_chats:
        return False
    internal_ids = {
        abs(int(x))
        for x in (
            getattr(settings, "TEAM_GROUP_ID", 0),
            getattr(settings, "CRM_GROUP_ID", 0),
            getattr(settings, "HISOBCHI_FINANCE_GROUP_ID", 0),
            getattr(settings, "TASKS_GROUP_ID", 0),
        )
        if x
    }
    chats = sorted(raw_chats, key=lambda c: _rank_group(c, ctx.name, internal_ids))
    rows = [f"Umumiy guruhlar ({len(chats)} ta): " + ", ".join(getattr(c, "title", "?") for c in chats[:12])]
    for chat in chats[:GROUP_LIMIT]:
        title = getattr(chat, "title", "?")
        last = list(await client.get_messages(chat, limit=5) or [])
        own = list(await client.get_messages(chat, limit=3, from_user=ctx.chat_id) or [])
        merged = {int(getattr(m, "id", i)): m for i, m in enumerate(last + own)}
        ordered = sorted(
            merged.values(),
            key=lambda m: (
                getattr(m, "date", None).timestamp() if isinstance(getattr(m, "date", None), datetime) else 0.0,
                int(getattr(m, "id", 0) or 0),
            ),
        )[-7:]
        for msg in ordered:
            body = (getattr(msg, "message", "") or "").strip()
            tag = _media_tag(msg)
            text = f"{tag} {body}".strip() if (tag and body) else (body or tag)
            if text:
                rows.append(
                    f"[{title} | {_fmt_time(getattr(msg, 'date', None))}] {_group_speaker(msg, ctx.chat_id)}: {text[:320]}"
                )
    ctx.groups = rows
    return True


def _extract_history_phone(history: List[str]) -> str:
    from src.services.core.crm.tg_amo_bridge.analyzer import is_internal_team_phone, normalize_uz_phone

    for row in reversed(history):
        if "] Mijoz:" not in row:
            continue
        for match in _PHONE_CANDIDATE_RE.findall(row):
            norm = normalize_uz_phone(match)
            if norm and not is_internal_team_phone(norm):
                return norm
    return ""


async def _load_db_links_and_history(db: Any, ctx: ClientContext) -> Tuple[Optional[int], Optional[int]]:
    from src.services.api_server.helpers import _maybe_await

    if db is None:
        return None, None
    linked_cid: Optional[int] = None
    linked_lid: Optional[int] = None
    try:
        from src.services.core.crm.tg_amo_bridge.store import MessageStore

        pool = getattr(db, "pool", None)
        link = await MessageStore(pool=pool).get_chat_link(ctx.chat_id) if pool is not None else None
        if link is None and hasattr(db, "get_connection"):
            conn = await _maybe_await(db.get_connection())
            cur = await _maybe_await(conn.execute(
                "SELECT phone, username, linked_contact_id, linked_lead_id "
                "FROM tg_amo_chat_links WHERE tg_user_id = ? LIMIT 1",
                (int(ctx.chat_id),),
            ))
            row = await _maybe_await(cur.fetchone())
            if row:
                link = (
                    row if isinstance(row, dict)
                    else {"phone": row[0], "username": row[1], "linked_contact_id": row[2], "linked_lead_id": row[3]}
                )
        if link:
            ctx.phone = ctx.phone or _digits(link.get("phone") or "")
            ctx.username = ctx.username or str(link.get("username") or "").lstrip("@")
            linked_cid = int(link["linked_contact_id"]) if link.get("linked_contact_id") else None
            linked_lid = int(link["linked_lead_id"]) if link.get("linked_lead_id") else None
    except Exception:
        logger.debug("[BIZ-CTX] tg_amo_chat_links mavjud emas", exc_info=True)

    if not ctx.phone and hasattr(db, "get_user_info"):
        info = await _maybe_await(db.get_user_info(ctx.chat_id)) or {}
        ctx.phone = ctx.phone or _digits(info.get("phone") or "")
    if not ctx.history and hasattr(db, "get_recent_messages"):
        recent = await _maybe_await(db.get_recent_messages(ctx.chat_id, limit=20)) or []
        db_rows = [
            f"{'Men' if it.get('role') == 'model' else 'Mijoz'}: {str((it.get('parts') or [{}])[0].get('text', '')).strip()[:500]}"
            for it in recent
            if (it.get("parts") or [{}])[0].get("text", "").strip()
        ]
        if db_rows:
            ctx.history = db_rows
            ctx.sources.append("db_tarix")
    return linked_cid, linked_lid


async def _load_crm(
    ctx: ClientContext, linked_cid: Optional[int] = None, linked_lid: Optional[int] = None
) -> Tuple[List[int], List[Dict[str, Any]]]:
    from src.services.api_server.helpers import _get_amocrm_instance

    return await crm_mod.load_crm_for_context(_get_amocrm_instance(), ctx, linked_cid, linked_lid)


async def _load_calls(
    ctx: ClientContext, lead_ids: List[int], crm_notes: Optional[List[Dict[str, Any]]] = None
) -> bool:
    from src.services.api_server.helpers import _get_amocrm_instance, _get_db_instance, _maybe_await

    db = await _maybe_await(_get_db_instance())
    amo = _get_amocrm_instance() if crm_notes is not None else None
    ctx.calls = await calls_mod.load_call_context(
        db=db, amo=amo, phone=ctx.phone, lead_ids=lead_ids, crm_notes=crm_notes or []
    )
    return bool(ctx.calls)


async def still_latest(chat_id: int, *, owner_id: int, message_id: int, expected_text: str = "") -> bool:
    """Yuborishdan oldin: egasi javob bermagan va mijoz yangi xabar yozmaganmi."""
    client = await _owner_client(owner_id)
    if client is None:
        rows = _memory_rows(chat_id)
        return bool(rows) and rows[-1][1] == "Mijoz" and rows[-1][2] == (expected_text or rows[-1][2])
    ctx = ClientContext(chat_id=int(chat_id))
    await _guard(_load_history(client, ctx, message_id), "qayta tekshiruv", ctx)
    if "qayta tekshiruv" not in ctx.sources:
        return False
    return ctx.history_verified and not (ctx.owner_replied_last or ctx.newer_incoming)


async def gather(
    chat_id: int,
    *,
    owner_id: int,
    name: str = "",
    username: str = "",
    message_id: int = 0,
    message_date: int = 0,
    client_text: str = "",
) -> ClientContext:
    """Barcha manbalardan mijoz kontekstini yigʻish. Hech qachon istisno chiqarmaydi."""
    from src.services.api_server.helpers import _get_db_instance, _maybe_await

    ctx = ClientContext(chat_id=int(chat_id), name=name, username=username.lstrip("@"))
    client = await _owner_client(owner_id)
    if client is not None:
        await _guard(_load_profile(client, ctx), "profil", ctx)
        await asyncio.gather(
            _guard(_load_history(client, ctx, message_id, message_date, client_text), "tarix", ctx),
            _guard(_load_groups(client, ctx), "guruhlar", ctx),
        )
    if not ctx.history and _MEMORY.get(ctx.chat_id):
        rows = _memory_rows(ctx.chat_id)
        ctx.history = [f"[{_fmt_time(ts)}] {who}: {text}" for ts, who, text in rows]
        ctx.owner_replied_last = rows[-1][1] == "Men"
        ctx.sources.append("xotira")

    db = await _maybe_await(_get_db_instance())
    linked_cid, linked_lid = await _guard(_load_db_links_and_history(db, ctx), "db_aloqa", ctx) or (None, None)
    if not ctx.phone and ctx.history:
        ctx.phone = _extract_history_phone(ctx.history)

    crm_res = await _guard(_load_crm(ctx, linked_cid, linked_lid), "amocrm", ctx)
    lead_ids, crm_notes = crm_res if crm_res else ([], [])
    await _guard(_load_calls(ctx, lead_ids, crm_notes), "qoʻngʻiroqlar", ctx, timeout=CALLS_TIMEOUT)
    return ctx
