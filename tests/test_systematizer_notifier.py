import datetime as dt
import sqlite3

import pytest

from src.services.core.systematizer.notifier import RepeatWorkNotifier

TZ = dt.timezone(dt.timedelta(hours=5))
NOON = dt.datetime(2026, 12, 1, 12, 0, tzinfo=TZ)


class FakeDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")

    async def execute(self, query, params=None):
        cur = self.conn.execute(query, params or [])
        self.conn.commit()
        return cur.fetchall()


def _msgs(n, days_ago=1, text="narxi qancha?"):
    ts = (NOON - dt.timedelta(days=days_ago)).isoformat()
    return [{"text": text, "user_id": i, "created_at": ts} for i in range(n)]


def _notifier(now=NOON):
    sent = []

    async def send(text):
        sent.append(text)

    return RepeatWorkNotifier(FakeDB(), send, now_fn=lambda: now), sent


@pytest.mark.asyncio
async def test_sends_once_when_more_than_three_in_week():
    n, sent = _notifier()
    out = await n.run(messages=_msgs(4))
    assert len(out) == 1 and "🔁 Takroriy ish topildi" in out[0]
    assert "7 kunda 4 marta" in out[0]
    assert "Dasturchiga yetishmayapti" in out[0]
    # ikkinchi marta yuborilmaydi
    assert await n.run(messages=_msgs(6)) == []
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_three_times_is_not_enough():
    n, _ = _notifier()
    assert await n.run(messages=_msgs(3)) == []


@pytest.mark.asyncio
async def test_old_messages_ignored():
    n, _ = _notifier()
    assert await n.run(messages=_msgs(10, days_ago=8)) == []


@pytest.mark.asyncio
async def test_quiet_hours_no_send():
    n, sent = _notifier(now=NOON.replace(hour=23, minute=30))
    assert await n.run(messages=_msgs(5)) == []
    assert sent == []


@pytest.mark.asyncio
async def test_send_failure_retries_later():
    calls = {"n": 0}

    async def flaky(text):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("telegram down")

    n = RepeatWorkNotifier(FakeDB(), flaky, now_fn=lambda: NOON)
    assert await n.run(messages=_msgs(4)) == []
    assert len(await n.run(messages=_msgs(4))) == 1


class FakeStore:
    def __init__(self, items):
        self.items = items

    async def recent_messages(self, chat_id, since_ts, limit=300):
        return [m for m in self.items if m["created_at"] >= since_ts]


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text))


@pytest.mark.asyncio
async def test_scheduler_run_once_sends_to_team_group():
    from src.schedulers.repeat_work_scheduler import run_once

    ts = int((NOON - dt.timedelta(days=2)).timestamp())
    items = [{"text": "portfolio bormi", "role": "azo", "created_at": ts} for _ in range(4)]
    items += [{"text": "portfolio", "role": "ritm", "created_at": ts} for _ in range(9)]
    bot = FakeBot()
    db = FakeDB()
    db.conn.execute("CREATE TABLE tasks (title, description, assigned_to, created_at)")
    sent = await run_once(bot, now=NOON, db=db, store=FakeStore(items), group_id=-100123)
    assert len(sent) == 1 and bot.sent[0][0] == -100123
    assert "4 marta" in bot.sent[0][1]  # bot xabarlari hisoblanmadi
    # ertasi kuni qayta yuborilmaydi
    assert await run_once(bot, now=NOON + dt.timedelta(days=1), db=db,
                          store=FakeStore(items), group_id=-100123) == []


def test_run_due_once_per_day_after_10():
    from src.schedulers.repeat_work_scheduler import run_due

    assert not run_due(NOON.replace(hour=9), None)
    assert run_due(NOON, None)
    assert not run_due(NOON, NOON.date())


@pytest.mark.asyncio
async def test_claim_blocks_second_sender():
    db = FakeDB()
    sent = []

    async def send(t):
        sent.append(t)

    a = RepeatWorkNotifier(db, send, now_fn=lambda: NOON)
    b = RepeatWorkNotifier(db, send, now_fn=lambda: NOON)
    await a.run(messages=_msgs(4))
    await b.run(messages=_msgs(4))
    assert len(sent) == 1
