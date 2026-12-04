"""SJ-01 reeli: «BRAND» izohi -> bitta DM -> bitta ochiq javob."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.services.core import instagram_agent
from src.services.core.instagram import backfill, reel_campaigns, webhook_processor

REEL = "https://www.instagram.com/reel/DgYJeqgtWXb/"
OTHER = "https://www.instagram.com/reel/OtherReel01/"
SJ01 = reel_campaigns.REEL_CAMPAIGNS["DgYJeqgtWXb"]


class FakeDB:
    def __init__(self):
        self.state = {}
        self.log_message = AsyncMock()

    async def get_state(self, key, default=None):
        return self.state.get(key, default)

    async def set_state(self, key, value):
        self.state[key] = value


@pytest.fixture
def meta(monkeypatch):
    calls = []
    mocks = SimpleNamespace(
        calls=calls,
        dm=MagicMock(side_effect=lambda *a: calls.append("dm") or True),
        ack=MagicMock(side_effect=lambda *a: calls.append("ack") or True),
        crm=MagicMock(),
        ai=AsyncMock(return_value="AI javobi"),
    )
    monkeypatch.setattr(instagram_agent, "send_ig_private_reply", mocks.dm)
    monkeypatch.setattr(instagram_agent, "reply_to_comment", mocks.ack)
    monkeypatch.setattr(instagram_agent, "notify_crm", mocks.crm)
    monkeypatch.setattr(instagram_agent, "generate_comment_reply", mocks.ai)
    monkeypatch.setattr(backfill, "_REPLY_THROTTLE_SEC", 0)
    monkeypatch.setattr(reel_campaigns, "_claimed", set())
    return mocks


async def scan(monkeypatch, text, permalink=REEL, db=None, count=1, **kwargs):
    client = SimpleNamespace(
        configured=True, access_token="test-token", instagram_account_id="own",
        list_media=lambda **kw: {"ok": True, "data": [{"id": "m", "permalink": permalink, "caption": "Matn"}]},
    )
    comments = [
        {"id": f"c{n}", "text": text, "from": {"id": "u1", "username": "ali"}, "replies": {"data": []}}
        for n in range(1, count + 1)
    ]
    monkeypatch.setattr(backfill, "InstagramGraphClient", lambda: client)
    monkeypatch.setattr(backfill, "_fetch_media_comments", lambda *a: comments)
    return await backfill.backfill_unanswered_comments(db, **kwargs)


@pytest.mark.parametrize("text", ["BRAND", "brand!", "«Brand»", "Brand LUNA kiyim", "бранд", "Brend", "БРЕНД."])
def test_keyword_matches(text):
    assert reel_campaigns.matches_keyword(SJ01, text)


@pytest.mark.parametrize("text", ["", None, "🔥", "Brend nomini qanday tanlayman?", "branding", "zoʻr brand"])
def test_keyword_does_not_match(text):
    assert not reel_campaigns.matches_keyword(SJ01, text)


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["BRAND", "BRAND narxi qancha"])
async def test_backfill_sends_dm_then_ack_once(monkeypatch, meta, text):
    db = FakeDB()
    await scan(monkeypatch, text, db=db)
    assert meta.calls == ["dm", "ack"]
    meta.dm.assert_called_once_with("c1", SJ01.dm_text, "test-token")
    meta.ack.assert_called_once_with("c1", SJ01.public_ack, "test-token")

    reel_campaigns._claimed.clear()  # jarayon qayta ishga tushdi
    await scan(monkeypatch, text, db=db)
    assert meta.calls == ["dm", "ack"]
    meta.ai.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_dm_has_no_ack_or_retry_and_alerts_team(monkeypatch, meta):
    meta.dm.side_effect = None
    meta.dm.return_value = False
    db = FakeDB()
    await scan(monkeypatch, "BRAND", db=db)
    await scan(monkeypatch, "BRAND", db=db)
    meta.dm.assert_called_once()
    meta.ack.assert_not_called()
    meta.crm.assert_called_once()
    assert "YUBORILMADI" in meta.crm.call_args[0][4]


@pytest.mark.asyncio
async def test_other_reel_keeps_ai_reply(monkeypatch, meta):
    await scan(monkeypatch, "BRAND", permalink=OTHER, db=FakeDB())
    meta.dm.assert_not_called()
    meta.ai.assert_awaited_once_with("BRAND", "Matn", "ali")


@pytest.mark.asyncio
async def test_question_on_reel_gets_ai_reply_with_facts(monkeypatch, meta):
    await scan(monkeypatch, "Brend nomini qanday tanlayman?", db=FakeDB())
    meta.dm.assert_not_called()
    context = meta.ai.await_args[0][1]
    assert context.startswith(SJ01.facts) and context.endswith("Matn")


@pytest.mark.asyncio
async def test_state_failure_sends_nothing_and_retries_later(monkeypatch, meta):
    db = FakeDB()
    monkeypatch.setattr(db, "set_state", AsyncMock(side_effect=RuntimeError("db down")))
    await scan(monkeypatch, "BRAND", db=db)
    assert meta.calls == []
    meta.ai.assert_not_awaited()

    recovered = FakeDB()
    await scan(monkeypatch, "BRAND", db=recovered)
    assert meta.calls == ["dm", "ack"]


@pytest.mark.asyncio
async def test_campaign_respects_cap_and_throttle(monkeypatch, meta):
    sleep = AsyncMock()
    monkeypatch.setattr(backfill, "_REPLY_THROTTLE_SEC", 5)
    monkeypatch.setattr(backfill.asyncio, "sleep", sleep)
    summary = await scan(monkeypatch, "BRAND", db=FakeDB(), count=3, max_replies=2)
    assert summary["answered"] == 2
    assert meta.dm.call_count == 2
    assert sleep.await_count == 2


@pytest.mark.asyncio
async def test_dry_run_sends_nothing(monkeypatch, meta):
    db = FakeDB()
    await scan(monkeypatch, "BRAND", db=db, dry_run=True)
    assert meta.calls == [] and db.state == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("quiet,expected", [(False, ["dm", "ack"]), (True, [])])
async def test_webhook_shares_state_and_respects_quiet_hours(monkeypatch, meta, quiet, expected):
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"permalink": REEL}
    monkeypatch.setattr(reel_campaigns.requests, "get", lambda *a, **k: resp)
    monkeypatch.setattr(webhook_processor, "is_quiet_hours", lambda *_: quiet)
    monkeypatch.setattr(webhook_processor, "_get_meta_credentials", lambda: ("test-token", "own"))
    db = FakeDB()
    value = {"id": "c1", "text": "BRAND", "from": {"id": "u1", "username": "ali"}, "media": {"id": "m"}}
    payload = {"entry": [{"id": "own", "changes": [{"field": "comments", "value": value}]}]}
    await webhook_processor.process_instagram_webhook(payload, db)
    assert meta.calls == expected
    await scan(monkeypatch, "BRAND", db=db)
    assert meta.calls == ["dm", "ack"]


def test_public_ack_passes_safety_filter():
    assert webhook_processor.is_safe_public_reply(SJ01.public_ack)
    assert len(SJ01.facts) < 900
