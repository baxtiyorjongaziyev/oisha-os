"""DeadlineNegotiator: Oisha jamoa aʼzosi bilan vazifa muddatini kelishadi.

Oqim:
1. ``propose`` — aʼzoga muloyim soʻrov: "X ni juma kuni topshira olasizmi?"
2. ``handle_reply`` — "ha" → kelishildi; "dushanba" → yangi sana (``max_shift_days``
   ichida boʻlsa oʻzi qabul qiladi, aks holda egaga); "yoʻq / band" → egaga.
3. ``tick`` — javob boʻlmasa ``remind_after_hours`` dan keyin bitta eslatma,
   yana jim boʻlsa egaga koʻtaradi. Tun soatlarida (23:00–07:00) hech narsa yuborilmaydi.

Pul, ishdan boʻshatish, mijozga vaʼda — bu modul hal qilmaydi, faqat muddat.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

import structlog

from src.time_utils import get_local_now, is_quiet_hours

logger = structlog.get_logger()

SendFn = Callable[[str], Awaitable[Any]]

QUEUED, PROPOSED, REMINDED = "queued", "proposed", "reminded"
ACCEPTED, ESCALATED = "accepted", "escalated"
OPEN = (QUEUED, PROPOSED, REMINDED)

WEEKDAYS = ("dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba")
# Apostroflar olib tashlangan holda solishtiriladi: "xo‘p" -> "xop", "yo‘q" -> "yoq"
ACCEPT_WORDS = {"ha", "xa", "xop", "mayli", "ok", "okay", "boladi", "albatta", "+", "da", "ага"}
DECLINE_WORDS = {"yoq", "band", "ulgurmayman", "olmayman", "qila olmayman", "net", "-"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_handoffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    title TEXT NOT NULL,
    from_agent TEXT NOT NULL,
    assignee_id INTEGER NOT NULL,
    assignee_name TEXT,
    deadline TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


def _norm(text: str) -> str:
    text = re.sub(r"['`’‘ʻʼ]", "", (text or "").lower())
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s+\-./]", " ", text)).strip()


def fmt_date(d: dt.date) -> str:
    return f"{WEEKDAYS[d.weekday()]} ({d:%d.%m})"


def parse_date(text: str, today: dt.date) -> Optional[dt.date]:
    """"dushanba", "ertaga", "indinga", "3 kun", "15.12" -> sana."""
    t = _norm(text)
    tokens = t.split()
    if any(tok.startswith("ertaga") for tok in tokens):
        return today + dt.timedelta(days=1)
    if any(tok.startswith("indin") for tok in tokens):
        return today + dt.timedelta(days=2)
    m = re.search(r"\b(\d{1,2})\s*kun", t)
    if m:
        return today + dt.timedelta(days=int(m.group(1)))
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})\b", t)
    if m:
        try:
            d = dt.date(today.year, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
        return d if d >= today else d.replace(year=today.year + 1)
    for tok in tokens:
        for idx, name in enumerate(WEEKDAYS):
            if tok.startswith(name):
                ahead = (idx - today.weekday()) % 7 or 7
                return today + dt.timedelta(days=ahead)
    return None


def classify_reply(text: str, today: dt.date) -> Tuple[str, Optional[dt.date]]:
    """-> ("accept"|"decline"|"counter"|"unknown", sana)."""
    t = _norm(text)
    date = parse_date(text, today)
    if date is not None:
        return "counter", date
    words = set(t.split())
    if any(w in t for w in DECLINE_WORDS if " " in w) or words & DECLINE_WORDS:
        return "decline", None
    if words & ACCEPT_WORDS or t in ACCEPT_WORDS:
        return "accept", None
    return "unknown", None


class DeadlineNegotiator:
    def __init__(
        self,
        db: Any,
        send_fn: SendFn,
        owner_fn: SendFn,
        *,
        max_shift_days: int = 3,
        remind_after_hours: float = 4,
        now_fn: Callable[[], dt.datetime] = get_local_now,
    ) -> None:
        self.db = db
        self.send_fn = send_fn
        self.owner_fn = owner_fn
        self.max_shift_days = max_shift_days
        self.remind_after = dt.timedelta(hours=remind_after_hours)
        self.now_fn = now_fn
        self._ready = False

    # --- DB -------------------------------------------------------------
    async def _exec(self, sql: str, params: Optional[list] = None, write: bool = False) -> list:
        rows = await self.db.execute(sql, params or [])
        if write and getattr(self.db, "commit", None) is not None:
            await self.db.commit()
        return list(rows or [])

    async def _init(self) -> None:
        if not self._ready:
            await self._exec(_SCHEMA, write=True)
            self._ready = True

    async def _set(self, hid: int, status: str, *, deadline: Optional[str] = None,
                   note: Optional[str] = None) -> None:
        await self._exec(
            "UPDATE agent_handoffs SET status = ?, deadline = COALESCE(?, deadline), "
            "note = COALESCE(?, note), updated_at = ? WHERE id = ?",
            [status, deadline, note, self.now_fn().isoformat(), hid], write=True,
        )

    async def _open_for(self, assignee_id: int) -> Optional[Dict[str, Any]]:
        rows = await self._exec(
            "SELECT id, task_id, title, assignee_name, deadline, status FROM agent_handoffs "
            "WHERE assignee_id = ? AND status IN (?, ?, ?) ORDER BY id DESC LIMIT 1",
            [int(assignee_id), *OPEN],
        )
        if not rows:
            return None
        keys = ("id", "task_id", "title", "assignee_name", "deadline", "status")
        return dict(zip(keys, tuple(rows[0])))

    # --- Matnlar ----------------------------------------------------------
    @staticmethod
    def _ask_text(name: str, title: str, deadline: dt.date) -> str:
        return (
            f"{name}, «{title}» ni {fmt_date(deadline)} gacha topshira olasizmi?\n"
            "Javob: ha / yo‘q / boshqa kun (masalan: dushanba)"
        )

    async def _send_ask(self, hid: int, name: str, title: str, deadline: dt.date) -> bool:
        try:
            await self.send_fn(self._ask_text(name, title, deadline))
        except Exception as exc:
            logger.warning("team_negotiation.send_failed", error=str(exc))
            return False
        await self._set(hid, PROPOSED)
        return True

    async def _escalate(self, row: Dict[str, Any], reason: str) -> str:
        await self._set(row["id"], ESCALATED, note=reason)
        await self.owner_fn(
            f"⚠️ Muddat kelishilmadi: «{row['title']}» — {row['assignee_name']}\n"
            f"Sabab: {reason}\nQaror sizda."
        )
        return ESCALATED

    # --- Ommaviy API ------------------------------------------------------
    async def propose(self, *, title: str, assignee_id: int, assignee_name: str,
                      deadline: dt.date, task_id: Optional[int] = None,
                      from_agent: str = "oisha") -> int:
        await self._init()
        now = self.now_fn().isoformat()
        await self._exec(
            "INSERT INTO agent_handoffs (task_id, title, from_agent, assignee_id, assignee_name, "
            "deadline, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [task_id, title, from_agent, int(assignee_id), assignee_name,
             deadline.isoformat(), QUEUED, now, now], write=True,
        )
        hid = int(tuple((await self._exec("SELECT MAX(id) FROM agent_handoffs"))[0])[0])
        if not is_quiet_hours(self.now_fn()):
            await self._send_ask(hid, assignee_name, title, deadline)
        return hid

    async def handle_reply(self, assignee_id: int, text: str) -> Optional[str]:
        """Aʼzoning javobini qayta ishlaydi. Ochiq kelishuv yoki tushunarsiz javob → None."""
        await self._init()
        row = await self._open_for(assignee_id)
        if row is None or row["status"] == QUEUED:
            return None
        today = self.now_fn().date()
        kind, date = classify_reply(text, today)
        if kind == "unknown":
            return None
        if kind == "accept":
            await self._accept(row, row["deadline"])
            await self.send_fn(f"✅ Kelishildi: «{row['title']}» — {fmt_date(dt.date.fromisoformat(row['deadline']))}")
            return ACCEPTED
        if kind == "decline":
            await self.send_fn("Tushunarli, Baxtiyorjonga yetkazdim. 🙏")
            return await self._escalate(row, "aʼzo bu muddatga ulgurmasligini aytdi")
        shift = (date - dt.date.fromisoformat(row["deadline"])).days
        if shift <= self.max_shift_days:
            await self._accept(row, date.isoformat())
            await self.send_fn(f"✅ Kelishildi: «{row['title']}» — {fmt_date(date)}")
            return ACCEPTED
        await self.send_fn(f"{fmt_date(date)} — Baxtiyorjon bilan kelishib, javob beraman. 🙏")
        return await self._escalate(row, f"aʼzo {fmt_date(date)} ni taklif qildi (+{shift} kun)")

    async def _accept(self, row: Dict[str, Any], deadline: str) -> None:
        await self._set(row["id"], ACCEPTED, deadline=deadline)
        if row.get("task_id"):
            await self._exec("UPDATE tasks SET deadline = ? WHERE id = ?",
                             [deadline, int(row["task_id"])], write=True)

    async def tick(self) -> Dict[str, int]:
        """Navbatdagilarni yuboradi, eslatadi, javobsizlarni egaga koʻtaradi."""
        stats = {"sent": 0, "reminded": 0, "escalated": 0}
        now = self.now_fn()
        if is_quiet_hours(now):
            return stats
        await self._init()
        rows = await self._exec(
            "SELECT id, task_id, title, assignee_name, deadline, status, updated_at "
            "FROM agent_handoffs WHERE status IN (?, ?, ?)", list(OPEN),
        )
        keys = ("id", "task_id", "title", "assignee_name", "deadline", "status", "updated_at")
        for raw in rows:
            row = dict(zip(keys, tuple(raw)))
            age = now - dt.datetime.fromisoformat(row["updated_at"])
            if row["status"] == QUEUED:
                ok = await self._send_ask(row["id"], row["assignee_name"], row["title"],
                                          dt.date.fromisoformat(row["deadline"]))
                stats["sent"] += int(ok)
            elif age < self.remind_after:
                continue
            elif row["status"] == PROPOSED:
                await self.send_fn(f"{row['assignee_name']}, «{row['title']}» boʻyicha javobingizni kutyapman 🙂")
                await self._set(row["id"], REMINDED)
                stats["reminded"] += 1
            else:
                await self._escalate(row, "eslatmadan keyin ham javob boʻlmadi")
                stats["escalated"] += 1
        return stats
