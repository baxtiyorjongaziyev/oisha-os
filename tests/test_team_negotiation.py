import datetime as dt
import sqlite3

import pytest

from src.services.core.team_negotiation import DeadlineNegotiator, classify_reply, parse_date

TZ = dt.timezone(dt.timedelta(hours=5))
TUE = dt.datetime(2026, 12, 1, 12, 0, tzinfo=TZ)  # seshanba
FRI = dt.date(2026, 12, 4)


class FakeDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY, deadline TEXT)")
        self.conn.execute("INSERT INTO tasks (id, deadline) VALUES (7, NULL)")

    async def execute(self, q, p=None):
        cur = self.conn.execute(q, p or [])
        return cur.fetchall()

    async def commit(self):
        self.conn.commit()


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def make(now=TUE):
    group, owner = [], []

    async def g(t):
        group.append(t)

    async def o(t):
        owner.append(t)

    clock = Clock(now)
    db = FakeDB()
    return DeadlineNegotiator(db, g, o, now_fn=clock), group, owner, clock, db


async def _propose(n):
    return await n.propose(title="Logo eskizi", assignee_id=11, assignee_name="Ali",
                           deadline=FRI, task_id=7)


def test_parse_and_classify():
    today = TUE.date()
    assert parse_date("dushanbaga", today) == dt.date(2026, 12, 7)
    assert parse_date("yakshanba", today) == dt.date(2026, 12, 6)
    assert parse_date("ertaga", today) == dt.date(2026, 12, 2)
    assert parse_date("3 kun", today) == dt.date(2026, 12, 4)
    assert parse_date("15.12", today) == dt.date(2026, 12, 15)
    assert classify_reply("Xo‘p", today) == ("accept", None)
    assert classify_reply("yo‘q, bandman", today)[0] == "decline"
    assert classify_reply("band", today)[0] == "decline"
    assert classify_reply("salom", today)[0] == "unknown"


@pytest.mark.asyncio
async def test_accept_updates_task_deadline():
    n, group, owner, _, db = make()
    await _propose(n)
    assert "juma (04.12)" in group[0]
    assert await n.handle_reply(11, "ha") == "accepted"
    assert db.conn.execute("SELECT deadline FROM tasks WHERE id=7").fetchone()[0] == "2026-12-04"
    assert owner == []


@pytest.mark.asyncio
async def test_small_counter_auto_accepted():
    n, group, owner, _, db = make()
    await _propose(n)
    assert await n.handle_reply(11, "dushanba bo‘ladimi?") == "accepted"
    assert db.conn.execute("SELECT deadline FROM tasks WHERE id=7").fetchone()[0] == "2026-12-07"
    assert owner == []


@pytest.mark.asyncio
async def test_big_counter_and_decline_escalate():
    n, _, owner, _, _ = make()
    await _propose(n)
    assert await n.handle_reply(11, "20.12") == "escalated"
    assert "Qaror sizda" in owner[0]
    await _propose(n)
    assert await n.handle_reply(11, "yo‘q") == "escalated"
    assert len(owner) == 2


@pytest.mark.asyncio
async def test_unknown_or_no_open_is_ignored():
    n, group, _, _, _ = make()
    assert await n.handle_reply(11, "ha") is None
    await _propose(n)
    assert await n.handle_reply(11, "rahmat") is None
    assert len(group) == 1


@pytest.mark.asyncio
async def test_reminder_then_escalation():
    n, group, owner, clock, _ = make()
    await _propose(n)
    clock.now = TUE + dt.timedelta(hours=1)
    assert (await n.tick())["reminded"] == 0
    clock.now = TUE + dt.timedelta(hours=5)
    assert (await n.tick())["reminded"] == 1
    assert "kutyapman" in group[-1]
    clock.now = TUE + dt.timedelta(hours=10)
    assert (await n.tick())["escalated"] == 1
    assert owner and "javob boʻlmadi" in owner[0]


@pytest.mark.asyncio
async def test_quiet_hours_queue_then_send():
    n, group, _, clock, _ = make(now=TUE.replace(hour=23, minute=30))
    await _propose(n)
    assert group == []
    assert (await n.tick())["sent"] == 0
    clock.now = TUE.replace(hour=9) + dt.timedelta(days=1)
    assert (await n.tick())["sent"] == 1
    assert await n.handle_reply(11, "ok") == "accepted"


# --- Telegram ulanishi -------------------------------------------------------
from types import SimpleNamespace as NS

from src.handlers.team_negotiation_reply import try_handle_reply
from src.schedulers.team_negotiation_scheduler import max_task_id, propose_new_tasks

GROUP = -100500


def _msg(text, uid=11, chat=GROUP, reply_bot=False, is_bot=False):
    reply = NS(from_user=NS(is_bot=True)) if reply_bot else None
    return NS(text=text, chat=NS(id=chat), from_user=NS(id=uid, is_bot=is_bot),
              reply_to_message=reply)


@pytest.mark.asyncio
async def test_reply_router_filters():
    n, group, _, _, _ = make()
    await _propose(n)
    assert not await try_handle_reply(_msg("ha", chat=-1), n, GROUP)       # boshqa chat
    assert not await try_handle_reply(_msg("ha", is_bot=True), n, GROUP)   # bot
    assert not await try_handle_reply(_msg("ha", uid=99), n, GROUP)        # boshqa aʼzo
    long_text = "ha " + "juda uzun gap " * 5
    assert not await try_handle_reply(_msg(long_text), n, GROUP)           # uzun, reply emas
    assert await try_handle_reply(_msg(long_text, reply_bot=True), n, GROUP)
    assert "Kelishildi" in group[-1]


@pytest.mark.asyncio
async def test_new_tasks_trigger_proposals_only_after_baseline():
    n, group, _, _, db = make()
    db.conn.execute("DROP TABLE tasks")
    db.conn.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT, assigned_to INTEGER, "
                    "deadline TEXT, status TEXT DEFAULT 'Pending')")
    db.conn.execute("CREATE TABLE jamoa_xabarlar (id INTEGER PRIMARY KEY, user_id INTEGER, user_name TEXT)")
    db.conn.execute("INSERT INTO jamoa_xabarlar (user_id, user_name) VALUES (11, 'Ali')")
    db.conn.execute("INSERT INTO tasks (title, assigned_to, deadline) VALUES ('Eski', 11, '2026-12-04')")
    base = await max_task_id(db)
    db.conn.execute("INSERT INTO tasks (title, assigned_to, deadline) VALUES ('Logo', 11, '2026-12-04 18:00')")
    db.conn.execute("INSERT INTO tasks (title, assigned_to, deadline) VALUES ('Egasiz', NULL, '2026-12-04')")
    db.conn.execute("INSERT INTO tasks (title, assigned_to, deadline) VALUES ('Oʻtgan', 11, '2026-11-01')")
    last = await propose_new_tasks(n, db, base, TUE.date())
    assert last == base + 3
    assert len(group) == 1 and group[0].startswith("Ali, «Logo»")
    assert await propose_new_tasks(n, db, last, TUE.date()) == last
    assert len(group) == 1
