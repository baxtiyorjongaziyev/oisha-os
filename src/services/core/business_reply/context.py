"""Mijoz haqida toʻliq kontekst: yozishma tarixi, telefon, amoCRM, qoʻngʻiroq tahlillari, umumiy guruhlar.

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

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 40
GROUP_LIMIT = 3
SOURCE_TIMEOUT = 12.0
MAX_CHATS = 500
_MEMORY: "OrderedDict[int, Deque[Tuple[float, str, str]]]" = OrderedDict()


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
    style: List[str] = field(default_factory=list)  # egasining oʻxshash eski javoblari
    owner_replied_last: bool = False
    newer_incoming: bool = False
    history_verified: bool = False  # tarix trigger xabarni (yoki yangisini) koʻrsatdi
    sources: List[str] = field(default_factory=list)

    def to_prompt(self) -> str:
        unknown = "nomaʼlum"
        handle = f" (@{self.username})" if self.username else ""
        phone = f"+{self.phone}" if self.phone else unknown
        parts = [f"Mijoz: {self.name or unknown}{handle}, tel: {phone}"]
        for title, rows in (
            ("amoCRM", self.crm),
            ("Qoʻngʻiroqlar (zapis tahlili / transkript)", self.calls),
            ("Umumiy Telegram guruhlar va u yerda oxirgi gaplar", self.groups),
            ("Shu chatdagi yozishma (eskidan yangiga; Men = Baxtiyorjon)", self.history),
            ("Baxtiyorjonning oʻxshash holatlardagi haqiqiy javoblari (faqat uslub, mazmunini koʻchirma)", self.style),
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
    # Telegram sanasi butun soniya, oʻzimiz yozgani kasr: bir soniya ichida kelgan
    # xabarlar kelish tartibida qolsin (barqaror saralash, butun soniya boʻyicha).
    return sorted(_MEMORY.get(int(chat_id)) or [], key=lambda row: int(row[0]))


def _fmt_time(value: Any) -> str:
    if isinstance(value, (int, float)):
        value = datetime.fromtimestamp(value, timezone.utc)
    if isinstance(value, datetime):
        from src.time_utils import get_local_now

        tz = get_local_now().tzinfo
        return value.astimezone(tz).strftime("%d.%m %H:%M")
    return ""


def _digits(phone: str) -> str:
    return re.sub(r"\D+", "", str(phone or ""))


async def _guard(coro: Any, label: str, ctx: ClientContext) -> Any:
    try:
        result = await asyncio.wait_for(coro, SOURCE_TIMEOUT)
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


async def _load_history(client: Any, ctx: ClientContext, message_id: int) -> None:
    msgs = await client.get_messages(ctx.chat_id, limit=HISTORY_LIMIT)
    rows = []
    for msg in reversed(list(msgs or [])):
        text = (getattr(msg, "message", "") or "").strip()
        if not text:
            text = "[media]" if getattr(msg, "media", None) else ""
        if text:
            who = "Men" if getattr(msg, "out", False) else "Mijoz"
            rows.append(f"[{_fmt_time(getattr(msg, 'date', None))}] {who}: {text[:600]}")
    ctx.history = rows
    latest = list(msgs or [])[:1]
    if latest and message_id > 0:
        top = latest[0]
        top_id = int(getattr(top, "id", 0) or 0)
        ctx.history_verified = top_id >= message_id  # orqada qolgan tarix tasdiq emas
        newer = top_id > message_id
        ctx.owner_replied_last = newer and bool(getattr(top, "out", False))
        ctx.newer_incoming = newer and not getattr(top, "out", False)


async def _load_profile(client: Any, ctx: ClientContext) -> None:
    entity = await client.get_entity(ctx.chat_id)
    ctx.phone = ctx.phone or _digits(getattr(entity, "phone", "") or "")
    ctx.username = ctx.username or (getattr(entity, "username", "") or "")
    full = " ".join(x for x in (getattr(entity, "first_name", ""), getattr(entity, "last_name", "")) if x)
    ctx.name = ctx.name or full


async def _load_groups(client: Any, ctx: ClientContext) -> None:
    from telethon.tl.functions.messages import GetCommonChatsRequest

    common = await client(GetCommonChatsRequest(user_id=ctx.chat_id, max_id=0, limit=20))
    chats = list(getattr(common, "chats", []) or [])
    rows = ["Umumiy guruhlar: " + ", ".join(getattr(c, "title", "?") for c in chats[:10])] if chats else []
    for chat in chats[:GROUP_LIMIT]:
        title = getattr(chat, "title", "?")
        last = await client.get_messages(chat, limit=4)
        own = await client.get_messages(chat, limit=3, from_user=ctx.chat_id)
        for label, msgs in (("oxirgi", last), ("mijoz yozgan", own)):
            for msg in reversed(list(msgs or [])):
                text = (getattr(msg, "message", "") or "").strip()
                if text:
                    rows.append(f"[{title} | {label} | {_fmt_time(getattr(msg, 'date', None))}] {text[:300]}")
    ctx.groups = rows


def _crm_amo() -> Optional[Any]:
    from src.services.api_server.helpers import _get_amocrm_instance

    return _get_amocrm_instance()


_HANDLE_RE = re.compile(r"(?:(?:https?://)?(?:www\.)?t(?:elegram)?\.me/)?@?([A-Za-z0-9_]{5,32})/?")


def _mentions_username(contact: Dict[str, Any], username: str) -> bool:
    """Kontaktning maydon qiymatlaridan biri aynan shu Telegram username boʻlsa (izoh/ism emas)."""
    target = username.lower().lstrip("@")
    for cf in contact.get("custom_fields_values") or []:
        for item in cf.get("values") or []:
            match = _HANDLE_RE.fullmatch(str(item.get("value") or "").strip())
            if match and match.group(1).lower() == target:
                return True
    return False


async def _find_contacts(amo: Any, ctx: ClientContext) -> List[Dict[str, Any]]:
    if ctx.phone:
        found = await amo.find_contacts_by_phone_async(ctx.phone)  # oxirgi 9 raqam bilan tekshiradi
        if found:
            return found
    if len(ctx.username) >= 5:
        found = await amo.find_contacts_by_query_async(ctx.username)
        return [c for c in found or [] if _mentions_username(c, ctx.username)]
    return []


async def _load_crm(ctx: ClientContext) -> List[int]:
    amo = _crm_amo()
    if amo is None:
        return []
    contacts = await _find_contacts(amo, ctx)
    lead_ids = sorted(
        {int(lead["id"]) for c in contacts for lead in ((c.get("_embedded") or {}).get("leads") or []) if lead.get("id")},
        reverse=True,
    )[:2]
    rows = [f"Kontakt: {c.get('name', '')}" for c in contacts[:2]]
    for lead_id in lead_ids:
        lead = await amo.get_lead(lead_id) or {}
        status = {142: "yopilgan: sotildi", 143: "yopilgan: yoʻqotilgan"}.get(int(lead.get("status_id") or 0), "ochiq")
        rows.append(f"Bitim #{lead_id}: {lead.get('name', '')}, summa {lead.get('price') or 0}, holat {status}")
        rows.extend(_note_lines(await amo.get_lead_notes(lead_id) or []))
    ctx.crm = rows
    return lead_ids


def _note_lines(notes: List[Dict[str, Any]]) -> List[str]:
    rows = []
    for note in notes[:8]:
        params = note.get("params") or {}
        kind = str(note.get("note_type") or "")
        when = _fmt_time(int(note.get("created_at") or 0)) if note.get("created_at") else ""
        if kind in ("call_in", "call_out"):
            direction = "kiruvchi" if kind == "call_in" else "chiquvchi"
            rows.append(f"[{when}] qoʻngʻiroq {direction}, {params.get('duration', 0)} s")
        elif params.get("text"):
            rows.append(f"[{when}] izoh: {str(params['text'])[:400]}")
    return rows


async def _load_calls(ctx: ClientContext, lead_ids: List[int]) -> None:
    from src.services.api_server.helpers import _get_db_instance, _maybe_await

    db = await _maybe_await(_get_db_instance())
    tail = _digits(ctx.phone)[-9:]
    if db is None or not (tail or lead_ids):
        return
    first, second = (list(lead_ids) + [0, 0])[:2]
    conn = await _maybe_await(db.get_connection())
    cursor = await _maybe_await(conn.execute(
        "SELECT analyzed_at, summary, outcome, next_steps, transcript FROM call_analyses "
        "WHERE lead_id IN (?, ?) OR (? != '' AND caller_phone LIKE ?) "
        "ORDER BY analyzed_at DESC LIMIT 3",
        (int(first), int(second), tail, f"%{tail}"),
    ))
    rows = []
    fields = ("analyzed_at", "summary", "outcome", "next_steps", "transcript")
    for row in await _maybe_await(cursor.fetchall()) or []:
        values = [row[f] for f in fields] if isinstance(row, dict) else list(row)
        when, summary, outcome, next_steps, transcript = values
        rows.append(f"[{str(when or '')[:16]}] xulosa: {str(summary or '')[:500]}; natija: {outcome or '-'}; keyingi qadam: {next_steps or '-'}")
        if transcript:
            rows.append(f"transkript parchasi: {str(transcript)[:1200]}")
    ctx.calls = rows


async def still_latest(chat_id: int, *, owner_id: int, message_id: int, expected_text: str = "") -> bool:
    """Yuborishdan oldin: egasi javob bermagan va mijoz yangi xabar yozmaganmi."""
    client = await _owner_client(owner_id)
    if client is None:
        rows = _memory_rows(chat_id)
        return bool(rows) and rows[-1][1] == "Mijoz" and rows[-1][2] == (expected_text or rows[-1][2])
    ctx = ClientContext(chat_id=int(chat_id))
    await _guard(_load_history(client, ctx, message_id), "qayta tekshiruv", ctx)
    if "qayta tekshiruv" not in ctx.sources:
        return False  # tekshirib boʻlmasa yubormaymiz
    return ctx.history_verified and not (ctx.owner_replied_last or ctx.newer_incoming)


async def _start_style_harvest(client: Any) -> None:
    from src.services.core.business_reply import style_memory

    await style_memory.ensure_harvest(client)


async def gather(chat_id: int, *, owner_id: int, name: str = "", username: str = "", message_id: int = 0) -> ClientContext:
    """Barcha manbalardan mijoz kontekstini yigʻish. Hech qachon istisno chiqarmaydi."""
    ctx = ClientContext(chat_id=int(chat_id), name=name, username=username)
    client = await _owner_client(owner_id)
    if client is not None:
        await _guard(_start_style_harvest(client), "uslub", ctx)
        await _guard(_load_profile(client, ctx), "profil", ctx)
        await asyncio.gather(
            _guard(_load_history(client, ctx, message_id), "tarix", ctx),
            _guard(_load_groups(client, ctx), "guruhlar", ctx),
        )
    if not ctx.history and _MEMORY.get(ctx.chat_id):
        rows = _memory_rows(ctx.chat_id)
        ctx.history = [f"[{_fmt_time(ts)}] {who}: {text}" for ts, who, text in rows]
        ctx.owner_replied_last = rows[-1][1] == "Men"
        ctx.sources.append("xotira")
    lead_ids = await _guard(_load_crm(ctx), "amocrm", ctx) or []
    await _guard(_load_calls(ctx, lead_ids), "qoʻngʻiroqlar", ctx)
    return ctx
