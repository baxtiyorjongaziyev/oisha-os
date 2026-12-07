import asyncio
from datetime import datetime

from src.services.core import dot_bridge as db


class FakeWS:
    def __init__(self, records):
        self.records = records
        self.updates = []

    def get_all_records(self):
        return self.records

    def update_cell(self, row, col, value):
        self.updates.append((row, col, value))

    def col_values(self, col):
        return ["id"] + [r["id"] for r in self.records]


class FakeBot:
    def __init__(self):
        self.calls = []

    async def call(self, method, payload):
        self.calls.append((method, payload))
        return {}


def _rec(i, menejer="Rayxona", holat="yangi"):
    return {"id": i, "mijoz": "Ali <b>", "amocrm_lead_id": 42, "menejer": menejer,
            "kanal": "telegram", "xabar_matni": "Salom", "holat": holat, "oisha_izoh": ""}


DAY = datetime(2026, 12, 6, 12, 0)


def test_dispatch_sends_only_new_rows(monkeypatch):
    monkeypatch.setenv("DOT_BRIDGE_ENABLED", "1")
    ws = FakeWS([_rec("a"), _rec("b", holat="tasdiqlandi"), _rec("c", menejer="Shahnoza")])
    bot = FakeBot()
    assert asyncio.run(db.poll_and_dispatch(ws=ws, bot=bot, now=DAY)) == 2
    topics = [p["message_thread_id"] for _, p in bot.calls]
    assert topics == [2976, 122]
    assert "&lt;b&gt;" in bot.calls[0][1]["text"]
    assert (2, 8, db.STATUS_SENT) in ws.updates and (4, 8, db.STATUS_SENT) in ws.updates


def test_unknown_manager_not_sent(monkeypatch):
    monkeypatch.setenv("DOT_BRIDGE_ENABLED", "1")
    ws = FakeWS([_rec("a", menejer="Boshqa")])
    bot = FakeBot()
    assert asyncio.run(db.poll_and_dispatch(ws=ws, bot=bot, now=DAY)) == 0
    assert bot.calls == [] and ws.updates[0][1] == 9


def test_disabled_and_quiet_hours(monkeypatch):
    ws, bot = FakeWS([_rec("a")]), FakeBot()
    monkeypatch.setenv("DOT_BRIDGE_ENABLED", "0")
    assert asyncio.run(db.poll_and_dispatch(ws=ws, bot=bot, now=DAY)) == 0
    monkeypatch.setenv("DOT_BRIDGE_ENABLED", "1")
    assert asyncio.run(db.poll_and_dispatch(ws=ws, bot=bot, now=datetime(2026, 12, 6, 23, 30))) == 0
    assert bot.calls == []


def test_apply_decision():
    ws = FakeWS([_rec("a"), _rec("b")])
    assert asyncio.run(db.apply_decision("b", True, "Rayxona", ws=ws))
    assert ws.updates[0] == (3, 8, db.STATUS_APPROVED)
    assert not asyncio.run(db.apply_decision("zzz", False, "x", ws=ws))


def test_keyboard_has_both_buttons():
    kb = db.build_keyboard("abc")["inline_keyboard"][0]
    assert [b["callback_data"] for b in kb] == ["dotok:abc", "dotno:abc"]


def test_admin_callback_handler_ignores_dot_buttons_for_non_admin():
    """Menejer (admin emas) Dot tugmasini bossa, admin handler "Kirish rad etildi" demasligi kerak."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from src.services.core.admin_bot import handlers_callbacks as mod

    registered = []
    bot = SimpleNamespace(
        bot_client=SimpleNamespace(on=lambda _ev: (lambda fn: registered.append(fn) or fn)),
        access_manager=SimpleNamespace(is_admin=MagicMock(return_value=False)),
    )
    mod.register_callback_handlers(bot)
    event = SimpleNamespace(data=b"dotok:42", sender_id=111, answer=AsyncMock())
    asyncio.run(registered[0](event))
    event.answer.assert_not_called()
