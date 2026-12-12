from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

import src.schedulers.frog_scheduler as frog_scheduler
from src.services.core.telegram.bot_runtime import AiogramBotRuntime


@pytest.fixture(autouse=True)
def _isolated_frog_state(tmp_path, monkeypatch):
    path = tmp_path / "frog_brief_state.json"
    monkeypatch.setattr(frog_scheduler, "STATE_FILE", path, raising=False)
    return path


class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def fetchall(self):
        return self._rows

    async def fetchone(self):
        return self._rows[0] if self._rows else None


class _Conn:
    def __init__(self, rows):
        self.rows = rows
        self.executed = []

    async def execute(self, query, params=None):
        self.executed.append((query, params))
        return _Cursor(self.rows)

    async def commit(self):
        return None


class _Db:
    def __init__(self, rows):
        self.conn = _Conn(rows)

    async def get_connection(self):
        return self.conn


class _BotClient:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return SimpleNamespace(id=99)


class _Frog:
    most_important_task_id = 7
    profit_estimate = 1500
    motivation_message = "Bugun shu qurbaqani yeymiz!"


@pytest.mark.asyncio
async def test_frog_brief_uses_bot_client(monkeypatch):
    db = _Db([(7, "Task", "Desc", 1, 1500)])
    bot_client = _BotClient()

    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    monkeypatch.setattr(
        frog_scheduler,
        "FrogAgent",
        lambda: SimpleNamespace(identify_frog=lambda tasks: _async_value(_Frog())),
    )

    await frog_scheduler.send_daily_frog_brief(bot_client=bot_client, team_group_id=-100123)

    assert len(bot_client.sent) == 1
    assert bot_client.sent[0][0] == -100123
    assert "Qurbaqani yeymiz!" in bot_client.sent[0][1]
    assert bot_client.sent[0][2]["parse_mode"] == "html"


class _AiogramBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return SimpleNamespace(message_id=100)


@pytest.mark.asyncio
async def test_frog_brief_accepts_aiogram_runtime(monkeypatch):
    db = _Db([(7, "Task", "Desc", 1, 1500)])
    aiogram_bot = _AiogramBot()

    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    monkeypatch.setattr(
        frog_scheduler,
        "FrogAgent",
        lambda: SimpleNamespace(identify_frog=lambda tasks: _async_value(_Frog())),
    )

    await frog_scheduler.send_daily_frog_brief(
        bot_client=AiogramBotRuntime(aiogram_bot),
        team_group_id=-100123,
    )

    assert len(aiogram_bot.sent) == 1
    assert aiogram_bot.sent[0]["chat_id"] == -100123
    assert aiogram_bot.sent[0]["parse_mode"] == "HTML"


class _MockComposioService:
    async def fetch_tasks(self):
        return [
            {
                "title": "Uchrashuv Buyurtmachi A $1500",
                "description": "Important call",
                "priority": "High",
                "profit_estimate": 1500,
                "external_task_id": "trello_123",
                "source_manager": "trello",
            }
        ]


@pytest.mark.asyncio
async def test_frog_brief_with_composio(monkeypatch):
    db = _Db([])
    bot_client = _BotClient()

    class MockSettings:
        FROG_SOURCE = "composio"
        COMPOSIO_API_KEY = "test_key"
        COMPOSIO_GOOGLE_TASKLIST_ID = None
        COMPOSIO_TRELLO_BOARD_ID = None

    import src.settings as src_settings
    monkeypatch.setattr(src_settings, "settings", MockSettings())
    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    import src.services.core.composio_tasks as composio_tasks
    monkeypatch.setattr(
        composio_tasks,
        "ComposioTaskService",
        _MockComposioService,
    )
    monkeypatch.setattr(
        frog_scheduler,
        "FrogAgent",
        lambda: SimpleNamespace(identify_frog=lambda tasks: _async_value(_Frog())),
    )

    await frog_scheduler.send_daily_frog_brief(bot_client=bot_client, team_group_id=-100123)

    assert len(db.conn.executed) > 0
    queries = [q[0] for q in db.conn.executed]
    assert any("INSERT INTO tasks" in q for q in queries)


async def _async_value(value):
    return value


@pytest.mark.asyncio
async def test_example_task_is_never_sent(monkeypatch):
    db = _Db([(7, "Buyurtmachi A bilan uchrashuv", "", 1, 1500)])
    bot = _BotClient()
    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    await frog_scheduler.send_daily_frog_brief(bot, -100123)
    assert not bot.sent


@pytest.mark.asyncio
async def test_frog_text_uses_source_not_generated_claims(monkeypatch):
    db = _Db([(7, "Atlas bilan uchrashuv", "", 1, 0)])
    bot = _BotClient()
    frog = _Frog()
    frog.motivation_message = "Buyurtmachi A sizga $1500 foyda keltiradi"
    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    monkeypatch.setattr(frog_scheduler, "FrogAgent", lambda: SimpleNamespace(
        identify_frog=lambda tasks: _async_value(frog)))
    await frog_scheduler.send_daily_frog_brief(bot, -100123)
    assert "Atlas bilan uchrashuv" in bot.sent[0][1]
    assert "1500" not in bot.sent[0][1]
    assert "Buyurtmachi A" not in bot.sent[0][1]


@pytest.mark.asyncio
async def test_demo_tasks_are_never_sent(monkeypatch):
    db = _Db([
        (1, "Buyurtmachi A bilan uchrashuv", "", 1, 1500),
        (2, "Dastur xatolarini tuzatish", "", 1, 200),
        (3, "Sotuvchilar uchun qo'llanma yozish", "", 1, 500),
    ])
    bot = _BotClient()
    called = False

    def _fail_if_called():
        nonlocal called
        called = True
        return SimpleNamespace(identify_frog=lambda tasks: _async_value(_Frog()))

    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    monkeypatch.setattr(frog_scheduler, "FrogAgent", _fail_if_called)

    await frog_scheduler.send_daily_frog_brief(bot, -100123)
    assert not bot.sent
    assert not called


@pytest.mark.asyncio
async def test_same_frog_not_resent_across_days(monkeypatch):
    db = _Db([(7, "Atlas brendbook", "", "High", 1200)])
    bot = _BotClient()
    day_box = {"now": datetime(2026, 12, 12, 9, 0)}

    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    monkeypatch.setattr("src.time_utils.get_local_now", lambda: day_box["now"])
    monkeypatch.setattr(
        frog_scheduler,
        "FrogAgent",
        lambda: SimpleNamespace(identify_frog=lambda tasks: _async_value(_Frog())),
    )

    await frog_scheduler.send_daily_frog_brief(bot, -100123)
    day_box["now"] = datetime(2026, 12, 13, 9, 0)
    await frog_scheduler.send_daily_frog_brief(bot, -100123)

    assert len(bot.sent) == 1


@pytest.mark.asyncio
async def test_same_day_restart_does_not_resend_new_task(monkeypatch):
    db = _Db([(7, "Atlas brendbook", "", "High", 1200)])
    bot = _BotClient()
    now = datetime(2026, 12, 12, 9, 0)
    monkeypatch.setattr("src.time_utils.get_local_now", lambda: now)
    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    monkeypatch.setattr(
        frog_scheduler,
        "FrogAgent",
        lambda: SimpleNamespace(identify_frog=lambda tasks: _async_value(_Frog())),
    )

    await frog_scheduler.send_daily_frog_brief(bot, -100123)
    db.conn.rows = [(8, "Titan logotip", "", "High", 1500)]
    frog8 = SimpleNamespace(most_important_task_id=8, profit_estimate=1500, motivation_message="Go")
    monkeypatch.setattr(
        frog_scheduler,
        "FrogAgent",
        lambda: SimpleNamespace(identify_frog=lambda tasks: _async_value(frog8)),
    )
    await frog_scheduler.send_daily_frog_brief(bot, -100123)

    assert len(bot.sent) == 1


@pytest.mark.asyncio
async def test_new_day_with_different_frog_is_sent(monkeypatch):
    db = _Db([(7, "Atlas brendbook", "", "High", 1200)])
    bot = _BotClient()
    day_box = {"now": datetime(2026, 12, 12, 9, 0)}

    monkeypatch.setattr("src.time_utils.get_local_now", lambda: day_box["now"])
    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    monkeypatch.setattr(
        frog_scheduler,
        "FrogAgent",
        lambda: SimpleNamespace(identify_frog=lambda tasks: _async_value(_Frog())),
    )

    await frog_scheduler.send_daily_frog_brief(bot, -100123)

    day_box["now"] = datetime(2026, 12, 13, 9, 0)
    db.conn.rows = [(8, "Titan logotip", "", "High", 1500)]
    frog8 = SimpleNamespace(most_important_task_id=8, profit_estimate=1500, motivation_message="Go")
    monkeypatch.setattr(
        frog_scheduler,
        "FrogAgent",
        lambda: SimpleNamespace(identify_frog=lambda tasks: _async_value(frog8)),
    )
    await frog_scheduler.send_daily_frog_brief(bot, -100123)

    assert len(bot.sent) == 2
    assert "Titan logotip" in bot.sent[1][1]


@pytest.mark.asyncio
async def test_failed_send_allows_retry(monkeypatch):
    db = _Db([(7, "Atlas brendbook", "", "High", 1200)])

    class _FlakyBot:
        def __init__(self):
            self.calls = 0
            self.sent = []

        async def send_message(self, chat_id, text, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("Telegram timeout")
            self.sent.append((chat_id, text, kwargs))
            return SimpleNamespace(id=101)

    bot = _FlakyBot()
    monkeypatch.setattr(frog_scheduler, "get_db", lambda: db)
    monkeypatch.setattr(
        frog_scheduler,
        "FrogAgent",
        lambda: SimpleNamespace(identify_frog=lambda tasks: _async_value(_Frog())),
    )

    await frog_scheduler.send_daily_frog_brief(bot, -100123)
    assert not bot.sent

    await frog_scheduler.send_daily_frog_brief(bot, -100123)
    assert len(bot.sent) == 1


@pytest.mark.asyncio
async def test_vilgood_and_crm_tasks_skip_demo_tasks(monkeypatch):
    from src.services.core.vilgood_engine import VilgoodDispatcher
    import src.api.routes.crm_dashboard as crm_dashboard

    class _DualCursor(_Cursor):
        def __await__(self):
            async def _self():
                return self

            return _self().__await__()

    class _DualConn(_Conn):
        def execute(self, query, params=None):
            self.executed.append((query, params))
            return _DualCursor(self.rows)

    class _DualDb:
        def __init__(self, rows):
            self.conn = _DualConn(rows)

        async def get_connection(self):
            return self.conn

    demo_and_real = [
        (3, "Sotuvchilar uchun qo'llanma yozish", "", "2026-12-12", "High", 500),
        (9, "Atlas brendbook", "Real", "2026-12-13", "Medium", 800),
    ]
    dispatcher = VilgoodDispatcher(_DualDb(demo_and_real))
    next_task = await dispatcher.get_next_best_task(150074828)
    assert next_task is not None
    assert next_task["id"] == 9

    dashboard_rows = [
        (3, "Sotuvchilar uchun qo'llanma yozish", "", "Jamoa", None, "High", "Pending", 500, 1, None),
        (9, "Atlas brendbook", "Real", "Jamoa", None, "Medium", "Pending", 800, 0, None),
    ]
    monkeypatch.setattr(crm_dashboard.api_state, "db_instance", _DualDb(dashboard_rows))
    res = await crm_dashboard.crm_tasks(principal=SimpleNamespace())
    assert [t["id"] for t in res["tasks"]] == [9]
