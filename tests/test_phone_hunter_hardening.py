"""Hardening unit tests for phone_hunter alert_store, seller_notify, and reply handler."""
from __future__ import annotations

import asyncio
import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.handlers import missing_phone_reply
from src.services.core.crm.phone_hunter import alert_store, seller_notify
from src.services.core.crm.phone_hunter.amo_binder import BindResult


class _SqlitePool:
    def __init__(self, url: str = "libsql://unit-test") -> None:
        self.url = url
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row

    async def execute(self, query: str, params=None):
        cur = self.conn.execute(query, params or [])
        rows = cur.fetchall()
        return [dict(r) for r in rows] if cur.description else []

    async def commit(self) -> None:
        self.conn.commit()


@pytest.fixture
def _daytime():
    with patch("src.services.core.crm.phone_hunter.seller_notify.is_quiet_hours", return_value=False):
        yield


@pytest.mark.asyncio
async def test_direct_reply_without_prior_alert_creates_claim_and_blocks_duplicate():
    pool = _SqlitePool()
    state1, tok1 = await alert_store.claim_reply_lease(pool, 777001, now_ts=1000, stale_sec=120)
    assert state1 == "claimed" and tok1

    state2, tok2 = await alert_store.claim_reply_lease(pool, 777001, now_ts=1010, stale_sec=120)
    assert state2 == "already_claiming" and tok2 == ""

    await alert_store.release_reply_claim(pool, 777001, claim_token="stale_wrong_token", now_ts=1015)
    state3, _ = await alert_store.claim_reply_lease(pool, 777001, now_ts=1020, stale_sec=120)
    assert state3 == "already_claiming"

    await alert_store.mark_phone_resolved(pool, 777001, "+998901112233", now_ts=1025)
    state4, _ = await alert_store.claim_reply_lease(pool, 777001, now_ts=1030, stale_sec=120)
    assert state4 == "already_resolved"


@pytest.mark.asyncio
async def test_record_seller_prompt_preserves_claiming_resolved_and_prunes_history():
    pool = _SqlitePool()
    await alert_store.ensure_alert_schema(pool)
    old_ts = int(time.time()) - 35 * 86400
    await pool.execute(
        "INSERT INTO missing_phone_prompt_msgs (tg_chat_id, prompt_msg_id, lead_id, created_at) VALUES (?, ?, ?, ?)",
        [-1001, 11, 999999, old_ts],
    )
    await pool.commit()

    state, _ = await alert_store.claim_reply_lease(pool, 777002, now_ts=2000)
    assert state == "claimed"

    await alert_store.record_seller_prompt(
        pool,
        lead_id=777002,
        lead_name="Test",
        seller_key="rayxona",
        tg_chat_id=-1001,
        tg_topic_id=2,
        prompt_msg_id=501,
        now_ts=int(time.time()),
    )
    row = await alert_store.get_alert_row(pool, 777002)
    assert row is not None and row["status"] == "claiming"
    stale_rows = await pool.execute("SELECT * FROM missing_phone_prompt_msgs WHERE prompt_msg_id = 11")
    assert stale_rows == []

    await alert_store.mark_phone_resolved(pool, 777002, "+998901234567", now_ts=2050)
    await alert_store.record_seller_prompt(
        pool,
        lead_id=777002,
        lead_name="Test",
        seller_key="rayxona",
        tg_chat_id=-1001,
        tg_topic_id=2,
        prompt_msg_id=502,
        now_ts=2060,
    )
    resolved_row = await alert_store.get_alert_row(pool, 777002)
    assert resolved_row is not None and resolved_row["status"] == "resolved"
    assert await alert_store.try_claim_prompt_lease(
        pool, lead_id=777002, lead_name="Test", seller_key="mumtozmaxal", tg_chat_id=-1001, tg_topic_id=3, now_ts=3000
    ) is None


@pytest.mark.asyncio
async def test_prompt_lease_blocks_concurrent_seller_change_and_recovers_after_crash():
    pool = _SqlitePool()
    tok_a = await alert_store.try_claim_prompt_lease(
        pool, lead_id=777003, lead_name="Lead", seller_key="unassigned", tg_chat_id=-1001, tg_topic_id=None, now_ts=1000
    )
    assert tok_a is not None
    assert await alert_store.try_claim_prompt_lease(
        pool, lead_id=777003, lead_name="Lead", seller_key="mumtozmaxal", tg_chat_id=-1001, tg_topic_id=3, now_ts=1010
    ) is None

    # After 5-minute lease expires without record_seller_prompt (simulated crash), next scan recovers cleanly.
    tok_b = await alert_store.try_claim_prompt_lease(
        pool, lead_id=777003, lead_name="Lead", seller_key="mumtozmaxal", tg_chat_id=-1001, tg_topic_id=3, now_ts=1305
    )
    assert tok_b is not None and tok_b != tok_a

    # Old attempt releasing with tok_a must not wipe tok_b's lease.
    await alert_store.release_prompt_slot(pool, 777003, claim_token=tok_a, now_ts=1310)
    row = await alert_store.get_alert_row(pool, 777003)
    assert row is not None and row["prompt_claim_token"] == tok_b


@pytest.mark.asyncio
async def test_ensure_alert_schema_migrates_legacy_table_and_handles_reconfigure():
    pool = _SqlitePool("libsql://db1")
    await pool.execute(
        """CREATE TABLE missing_phone_alerts (
            lead_id INTEGER PRIMARY KEY, lead_name TEXT NOT NULL, seller_key TEXT NOT NULL,
            tg_chat_id INTEGER, tg_topic_id INTEGER, prompt_msg_id INTEGER, tg_username TEXT,
            task_created INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'pending',
            reminded_at INTEGER NOT NULL DEFAULT 0, resolved_phone TEXT,
            created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
        )""",
        [],
    )
    await alert_store.ensure_alert_schema(pool)
    cols = {r["name"] for r in await pool.execute("PRAGMA table_info(missing_phone_alerts)")}
    assert {"prompt_claim_token", "prompt_claim_until", "reply_claim_token"} <= cols

    # Reconfigure to a fresh database instance must trigger DDL again.
    pool.url = "libsql://db2"
    pool.conn = sqlite3.connect(":memory:")
    pool.conn.row_factory = sqlite3.Row
    await alert_store.ensure_alert_schema(pool)
    tables = {r["name"] for r in await pool.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"missing_phone_alerts", "missing_phone_prompt_msgs"} <= tables


@pytest.mark.asyncio
async def test_ambiguous_send_timeout_keeps_backoff_and_persist_fail_skips_crm_task(_daytime):
    pool = _SqlitePool()
    crm = SimpleNamespace(subdomain="jonbranding", create_task=AsyncMock(return_value=True))
    bot = SimpleNamespace(send_message=AsyncMock(side_effect=TimeoutError("tg timeout")))

    with pytest.raises(TimeoutError):
        await seller_notify.notify_unassigned_missing_phone(
            bot_runtime=bot, crm=crm, db_pool=pool, lead={"id": 777004, "name": "Timeout Lead"}
        )
    row = await alert_store.get_alert_row(pool, 777004)
    assert row is not None and int(row["prompt_claim_until"]) > int(time.time()) + 1800
    assert crm.create_task.await_count == 0

    # If record_seller_prompt fails, CRM task must not be created.
    crm2 = SimpleNamespace(subdomain="jonbranding", create_task=AsyncMock(return_value=True))
    with patch.object(seller_notify, "record_seller_prompt", side_effect=RuntimeError("db write fail")):
        await seller_notify._persist_prompt_and_task(
            crm=crm2, db_pool=pool, lead={"id": 777005, "name": "DB Fail"},
            alert_key="rayxona", group_id=-1001, topic_id=2, msg_id=90,
            tg_username="", seller_name="Rayxona", task_created=False, create_crm_task=True,
        )
    assert crm2.create_task.await_count == 0

    # Existing open phone-hunter CRM task reconciles without calling create_task.
    crm3 = SimpleNamespace(
        subdomain="jonbranding",
        get_lead_open_tasks=AsyncMock(return_value=[{"id": 1, "text": "📞 Mijozning telefon raqamini aniqlashtirib kiriting"}]),
        create_task=AsyncMock(return_value=True),
    )
    await seller_notify._persist_prompt_and_task(
        crm=crm3, db_pool=pool, lead={"id": 777006, "name": "Existing Task"},
        alert_key="rayxona", group_id=-1001, topic_id=2, msg_id=91,
        tg_username="", seller_name="Rayxona", task_created=False, create_crm_task=True,
    )
    assert crm3.create_task.await_count == 0
    row3 = await alert_store.get_alert_row(pool, 777006)
    assert row3 is not None and row3["task_created"] == 1


@pytest.mark.asyncio
async def test_reply_handler_preserves_claiming_when_mark_resolved_fails():
    pool = _SqlitePool()
    await alert_store.ensure_alert_schema(pool)
    replies = []

    class _Msg:
        chat = SimpleNamespace(id=-1003854308552, type="supergroup")
        from_user = SimpleNamespace(id=1, first_name="Mumtoz", username="mumtoz", is_bot=False)
        text = "#777007 +998901234567"
        caption = None
        reply_to_message = None

        async def reply(self, text, **_kwargs):
            replies.append(text)

    crm = SimpleNamespace(subdomain="jonbranding", get_lead=AsyncMock(return_value={"name": "Lead"}))

    async def _slow_bind(*_args, **_kwargs):
        await asyncio.sleep(0.05)
        return BindResult(True, "added_to_contact", lead_id=777007, contact_id=55, phone="+998901234567")

    with (
        patch("src.database_pool.db_pool", pool),
        patch.object(missing_phone_reply, "bind_phone_to_lead", side_effect=_slow_bind),
        patch.object(missing_phone_reply, "mark_phone_resolved", side_effect=RuntimeError("turso fail")),
    ):
        await missing_phone_reply._process_seller_phone_submission(_Msg(), get_amocrm_client=lambda: crm, db=None)

    row = await alert_store.get_alert_row(pool, 777007)
    assert row is not None and row["status"] == "claiming"
    assert replies and "amoCRM bitimi" in replies[0]

    # Active lease renewal bumps updated_at while binding holds claim token.
    state, tok = await alert_store.claim_reply_lease(pool, 777008, now_ts=1000, stale_sec=120)
    assert state == "claimed"
    assert await alert_store.renew_reply_lease(pool, 777008, claim_token=tok, now_ts=1100) is True
    assert (await alert_store.claim_reply_lease(pool, 777008, now_ts=1150, stale_sec=120))[0] == "already_claiming"
    assert await alert_store.renew_reply_lease(pool, 777008, claim_token="wrong", now_ts=1160) is False
