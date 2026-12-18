"""Regression coverage for PR #1501; only synthetic events and mocked outbound calls."""
import json
from unittest.mock import AsyncMock, Mock

import aiosqlite
import pytest

from src.db.repositories.messages import MessageRepository
from src.services.core import instagram_agent
from src.services.core.instagram import astra_sales, comment_ai, comment_brain, dm_manager
from src.services.core.instagram import follow_gate, lead_qualifier, webhook_processor


@pytest.mark.asyncio
@pytest.mark.parametrize("field,ai_enabled", [("comments", False), ("mentions", True)])
@pytest.mark.parametrize("kind,sent", [
    (comment_brain.LEAD, True), (comment_brain.LEAD, False), (comment_brain.TEAM, False),
    (comment_brain.SPAM, False),
])
async def test_webhook_routes_empty_public_decisions(monkeypatch, field, ai_enabled, kind, sent):
    monkeypatch.setenv("INSTAGRAM_ASTRA_ENABLED", "1")
    monkeypatch.setattr(webhook_processor, "comment_ai_enabled", lambda: ai_enabled)
    monkeypatch.setattr(webhook_processor, "_handle_follow_gate", AsyncMock(return_value=False))
    monkeypatch.setattr(webhook_processor, "_handle_reel_campaign", AsyncMock(return_value=False))
    monkeypatch.setattr(webhook_processor, "_match_comment_keyword_automation", lambda _: None)
    monkeypatch.setattr(webhook_processor, "_post_context", AsyncMock(return_value=""))
    dm_text = "Qaysi soha?" if kind == comment_brain.LEAD else ""
    monkeypatch.setattr(comment_brain, "decide_comment", AsyncMock(
        return_value=comment_brain.Decision(kind, dm=dm_text),
    ))
    monkeypatch.setattr(comment_ai, "has_dialog", AsyncMock(return_value=False))
    opened = AsyncMock()
    monkeypatch.setattr(comment_ai, "open_dialog", opened)
    from src.services.core.instagram import webhook_events
    monkeypatch.setattr(webhook_events, "allow_dm_reply", lambda _: True)
    private, public, notify = Mock(return_value=sent), Mock(), Mock()
    monkeypatch.setattr(instagram_agent, "send_ig_private_reply", private)
    monkeypatch.setattr(instagram_agent, "reply_to_comment", public)
    monkeypatch.setattr(instagram_agent, "notify_crm", notify)
    claims = set()

    async def claim(job, key):
        if (job, key) in claims:
            return False
        claims.add((job, key))
        return True

    db = Mock(log_message=AsyncMock(), claim_job_run=AsyncMock(side_effect=claim))
    change = {"field": field, "value": {"id": "synthetic-comment", "text": "Logo kerak",
              "from": {"id": "synthetic-user"}, "media": {"id": "synthetic-media"}}}
    for _ in range(2):  # webhook redelivery must not repeat delivery or escalation
        await webhook_processor._handle_comment_event(change, "account", "account", "fake-token", db)
    public.assert_not_called()
    if kind == comment_brain.LEAD:
        private.assert_called_once_with("synthetic-comment", dm_text, "fake-token")
        assert opened.await_count == int(sent)
        notify.assert_called_once()
        assert ("yuborildi" if sent else "YUBORILMADI") in notify.call_args.args[-1]
    elif kind == comment_brain.TEAM:
        private.assert_not_called()
        opened.assert_not_awaited()
        notify.assert_called_once()
    else:
        private.assert_not_called()
        notify.assert_not_called()


@pytest.mark.asyncio
async def test_consecutive_customer_messages_survive_storage_and_webhook(monkeypatch, tmp_path):
    db_path = tmp_path / "messages.sqlite"
    user_id = "ig_synthetic"
    async with aiosqlite.connect(db_path) as conn:
        repo = MessageRepository(None)
        repo.set_connection_factory(AsyncMock(return_value=conn))
        await repo.init_tables()
        await conn.execute("CREATE TABLE users (user_id, last_ai_message_at, last_client_message_at, last_seen)")
        await repo.log_messages_batch([
            (user_id, "Logo kerak", False, "2026-01-01T00:00:00"),
            (user_id, "Kafe uchun", False, "2026-01-01T00:00:00"),
            (user_id, "ERROR: synthetic", True, "2026-01-01T00:00:01"),
        ])
    # Simulate restart: new connection and repository, no in-memory history.
    async with aiosqlite.connect(db_path) as conn:
        repo = MessageRepository(None)
        repo.set_connection_factory(AsyncMock(return_value=conn))
        rows = await repo.get_recent_messages(user_id)
        assert rows == [{"role": "user", "parts": [{"text": "Logo kerak"}, {"text": "Kafe uchun"}]}]
        handle = AsyncMock(return_value=("Draft", dm_manager.DMLead(), None))
        monkeypatch.setattr(dm_manager, "handle_dm", handle)
        monkeypatch.setattr(dm_manager, "autoreply_enabled", lambda: False)
        monkeypatch.setattr(follow_gate, "handle_message", AsyncMock(return_value=False))
        monkeypatch.setattr(webhook_processor, "_get_meta_credentials", lambda: ("fake-token", "account"))
        monkeypatch.setattr(webhook_processor, "_is_ad_sender", AsyncMock(return_value=False))
        monkeypatch.setattr(webhook_processor, "_record_chat_manager", Mock())
        monkeypatch.setattr(instagram_agent, "notify_crm", Mock())
        send = Mock()
        monkeypatch.setattr(instagram_agent, "send_ig_reply", send)
        await webhook_processor._process_dm("synthetic", "Ha", "account", repo)
        history = handle.await_args.args[2]
        assert [h["content"] for h in history] == ["Logo kerak", "Kafe uchun", "Ha"]
        assert all(h["role"] == "user" for h in history)
        assert not any(p["text"] == "Draft" for r in await repo.get_recent_messages(user_id) for p in r["parts"])
        send.assert_not_called()


@pytest.mark.asyncio
async def test_latest_phone_survives_followups_and_restart(monkeypatch):
    old, corrected, newest = "+998900000001", "+998900000002", "+998900000003"
    history = [
        {"role": "user", "content": f"Ali {old}"},
        {"role": "user", "content": f"Correct number {corrected}"},
        {"role": "assistant", "content": "+998900000009"},
    ]
    data = dict(name="Ali", phone=old, activity="", need="", budget="", serious=True, service_request=True)
    model = AsyncMock(return_value="Qaysi soha? [LEAD_DATA: " + json.dumps(data) + "]")
    monkeypatch.setenv("INSTAGRAM_ASTRA_ENABLED", "1")
    monkeypatch.setattr(astra_sales, "generate_answer", model)
    for state in ("_state", "_synced", "_finalized"):
        monkeypatch.setattr(dm_manager, state, {})
    sync = AsyncMock(return_value=123)
    monkeypatch.setattr(lead_qualifier, "sync_lead_to_amocrm", sync)
    monkeypatch.setattr(dm_manager, "notify_lead", Mock())
    _, lead, _ = await dm_manager.handle_dm("synthetic", "Ha", history)
    assert lead.data["phone"] == corrected
    assert sync.await_args.kwargs["phone"] == corrected
    _, lead, _ = await dm_manager.handle_dm("synthetic", newest, history)
    assert lead.data["phone"] == newest
    assert sync.await_args.kwargs["phone"] == newest
    history.append({"role": "user", "content": newest})
    dm_manager._state.clear()
    dm_manager._synced.clear()
    _, lead, _ = await dm_manager.handle_dm("synthetic", "Ha", history)
    assert lead.data["phone"] == newest
    assert sync.await_args.kwargs["phone"] == newest
