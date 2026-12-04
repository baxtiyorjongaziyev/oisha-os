"""Video-specific BRAND keyword automation. No network."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.services.core import instagram_agent as agent
from src.services.core.instagram import backfill, video_automations as va, webhook_processor as wp


@pytest.fixture
def sent(monkeypatch, tmp_path):
    monkeypatch.setenv("IG_VIDEO_AUTOMATIONS", "SJ-01=AAA,SJ-02=BBB,SJ-03=CCC,XX=DDD")
    monkeypatch.setattr(va, "_CLAIM_DIR", tmp_path / "claims")
    monkeypatch.setattr(va, "_shortcode_cache", {"m1": "https://www.instagram.com/reel/BBB/"})
    monkeypatch.setattr("src.time_utils.is_quiet_hours", lambda *a: False)
    mocks = SimpleNamespace(
        dm=MagicMock(return_value=True), ack=MagicMock(return_value=True),
        crm=MagicMock(), ai=AsyncMock(return_value="AI javobi"),
    )
    monkeypatch.setattr(agent, "send_ig_private_reply", mocks.dm)
    monkeypatch.setattr(agent, "reply_to_comment", mocks.ack)
    monkeypatch.setattr(agent, "notify_crm", mocks.crm)
    monkeypatch.setattr(agent, "generate_comment_reply", mocks.ai)
    return mocks


def _backfill_with(monkeypatch, text, code="BBB"):
    client = SimpleNamespace(
        configured=True, access_token="t", instagram_account_id="own",
        list_media=lambda **kw: {"ok": True, "data": [
            {"id": "m1", "permalink": f"https://www.instagram.com/reel/{code}/"}]},
    )
    monkeypatch.setattr(backfill, "InstagramGraphClient", lambda: client)
    monkeypatch.setattr(backfill, "_REPLY_THROTTLE_SEC", 0)
    monkeypatch.setattr(backfill, "_fetch_media_comments", lambda *a: [
        {"id": "c1", "text": text, "from": {"id": "u1", "username": "ali"}, "replies": {"data": []}}])


def _payload(text, media="m1"):
    return {"entry": [{"id": "own", "changes": [{"field": "comments", "value": {
        "id": "c1", "text": text, "from": {"id": "u1", "username": "ali"}, "media": {"id": media}}}]}]}


@pytest.mark.parametrize("video,text,action,marker", [
    ("SJ-01", "BRAND", "dm", "o'z nomingizga"),
    ("SJ-01", "Brand LUNA kiyim", "dm", "o'z nomingizga"),
    ("SJ-02", "«brand»!", "dm", "shularni yuboring"),
    ("SJ-02", "'BRAND'", "dm", "shularni yuboring"),
    ("SJ-02", "BRAND 🔥", "dm", "shularni yuboring"),
    ("SJ-02", "BRAND ATLAS qahvaxona", "dm", "«ATLAS qahvaxona»"),
    ("SJ-02", "БРЕНД АТЛАС қаҳвахона", "dm", "«АТЛАС қаҳвахона»"),
    ("SJ-02", "BRAND ATLAS", "dm", "«ATLAS»"),
    ("SJ-02", "BRAND yozing @spam_user", "dm", "shularni yuboring"),
    ("SJ-02", "BRAND ATLAS +998 90 123 45 67", "dm", "shularni yuboring"),
    ("SJ-02", "BRAND " + "a " * 40, "dm", "shularni yuboring"),
    ("SJ-03", "BRAND BONNA", "dm", "Masalan: BONNA"),
    ("SJ-03", "BRAND, BONNA, shirinliklar", "dm", "«BONNA, shirinliklar»"),
    ("SJ-03", "бренд", "dm", "Masalan: BONNA"),
    ("SJ-03", "Brend BONNA shirinliklar", "human", ""),
    ("SJ-02", "BRAND ATLAS narxi qancha", "human", ""),
    ("SJ-02", "Brend nomini qanday tanlayman?", "human", ""),
    ("SJ-02", "ATLAS, qahvaxona", "human", ""),
    ("SJ-02", "Brandingiz zoʻr", "human", ""),
    ("SJ-02", "Zoʻr", "default", ""),
    ("SJ-02", "🔥🔥", "default", ""),
    ("SJ-02", "+", "default", ""),
])
def test_plan_reply(video, text, action, marker):
    got, dm, ack = va.plan_reply(video, text)
    assert got == action
    assert marker in dm
    assert bool(ack) is (action == "dm")
    assert not {"ʻ", "ʼ"} & set(dm + ack)


@pytest.mark.asyncio
async def test_backfill_then_webhook_send_one_dm(sent, monkeypatch):
    _backfill_with(monkeypatch, "BRAND ATLAS qahvaxona")
    await backfill.backfill_unanswered_comments()
    await backfill.backfill_unanswered_comments()
    await wp.process_instagram_webhook(_payload("BRAND ATLAS qahvaxona"), AsyncMock())
    sent.dm.assert_called_once()
    sent.ack.assert_called_once()
    sent.crm.assert_called_once()
    sent.ai.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("code,acks", [("AAA", 0), ("BBB", 1)])
async def test_failed_dm_never_claims_it_was_sent(sent, monkeypatch, code, acks):
    sent.dm.return_value = False
    _backfill_with(monkeypatch, "BRAND", code)
    await backfill.backfill_unanswered_comments()
    await backfill.backfill_unanswered_comments()
    sent.dm.assert_called_once()
    assert sent.ack.call_count == acks
    if acks:
        assert "yozdim" not in sent.ack.call_args[0][1]
    assert "DM KETMADI" in sent.crm.call_args[0][0]


@pytest.mark.asyncio
async def test_failed_ack_does_not_repeat_dm(sent, monkeypatch):
    sent.ack.return_value = False
    _backfill_with(monkeypatch, "BRAND")
    await backfill.backfill_unanswered_comments()
    await backfill.backfill_unanswered_comments()
    sent.dm.assert_called_once()


@pytest.mark.asyncio
async def test_question_goes_to_team_only(sent, monkeypatch):
    _backfill_with(monkeypatch, "BRAND narxi qancha?")
    await backfill.backfill_unanswered_comments()
    sent.crm.assert_called_once()
    for mock in (sent.dm, sent.ack, sent.ai):
        mock.assert_not_called()


@pytest.mark.asyncio
async def test_dry_run_sends_and_claims_nothing(sent, monkeypatch):
    _backfill_with(monkeypatch, "BRAND")
    result = await backfill.backfill_unanswered_comments(dry_run=True)
    assert result["video_automation"] == 1
    assert not va._CLAIM_DIR.exists()
    for mock in (sent.dm, sent.ack, sent.crm):
        mock.assert_not_called()


@pytest.mark.asyncio
async def test_unwritable_claim_store_sends_nothing(sent, monkeypatch):
    monkeypatch.setattr(va, "_claim", MagicMock(side_effect=OSError("disk")))
    _backfill_with(monkeypatch, "BRAND")
    await backfill.backfill_unanswered_comments()
    sent.dm.assert_not_called()
    sent.ai.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("env,code", [("", "BBB"), ("SJ-02=BBB", "ZZZ")])
async def test_off_by_default_and_other_videos_keep_old_flow(sent, monkeypatch, env, code):
    monkeypatch.setenv("IG_VIDEO_AUTOMATIONS", env)
    _backfill_with(monkeypatch, "BRAND", code)
    await backfill.backfill_unanswered_comments()
    sent.dm.assert_not_called()
    sent.ai.assert_called_once()


@pytest.mark.asyncio
async def test_webhook_defers_to_backfill_at_night(sent, monkeypatch):
    monkeypatch.setattr("src.time_utils.is_quiet_hours", lambda *a: True)
    await wp.process_instagram_webhook(_payload("BRAND"), AsyncMock())
    sent.dm.assert_not_called()
    sent.ai.assert_not_called()
    assert not va._CLAIM_DIR.exists()


@pytest.mark.asyncio
async def test_webhook_defers_keyword_when_video_is_unknown(sent, monkeypatch):
    monkeypatch.setattr(va, "_fetch_permalink", lambda *a: "")
    assert await va.handle_webhook_comment("m9", "c1", "BRAND", "u", "ali", "t") is True
    assert await va.handle_webhook_comment("m9", "c1", "+", "u", "ali", "t") is False
    sent.dm.assert_not_called()
