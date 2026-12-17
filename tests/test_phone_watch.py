"""Synthetic sales conversations only."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.services.core.chat_manager import phone_watch as watch

NOW = datetime(2026, 12, 20, 8, tzinfo=timezone.utc).timestamp()


def msg(text, out=False):
    return SimpleNamespace(raw_text=text, date=datetime.fromtimestamp(NOW - 1200, timezone.utc),
                           out=out, media=None, fwd_from=None, id=8)


def test_decision():
    ask = msg("Logotip qancha?")
    assert watch.decide([ask], False, NOW) == watch.ASK
    for history in ([msg("Salom")], [msg("kerak emas"), ask], [msg("OK", True), ask],
                    [msg("8600000000000000"), ask], [ask, msg("salom", True)]):
        assert not watch.decide(history, False, NOW)
    assert not watch.decide([ask], True, NOW)
    assert watch.decide([msg("90 000 00 00"), ask], False, NOW) == "+998900000000"


def test_claim(monkeypatch, tmp_path):
    monkeypatch.setenv("OISHA_CHAT_DB_PATH", str(tmp_path / "fake.db"))
    assert watch.claim(123)
    assert not watch.claim(123)


@pytest.mark.asyncio
async def test_save(monkeypatch):
    item = (123, 55053993, 345, NOW - 5000)
    monkeypatch.setattr(watch, "rows", AsyncMock(return_value=[item]))
    client = AsyncMock()
    client.get_messages.return_value = [msg("900000000")]
    crm = AsyncMock()
    empty = {"id": 345, "custom_fields_values": None}
    saved = {"id": 345, "custom_fields_values": [
        {"field_code": "PHONE", "values": [{"value": "+998900000000"}]}]}
    crm.get.side_effect = [empty, empty, saved, saved]
    await watch.process(crm, client, item, NOW)
    await watch.process(crm, client, item, NOW)
    crm.write.assert_awaited_once()
    client.send_message.assert_not_awaited()


def test_target():
    row = {"pipeline_id": 11162698, "created_at": NOW,
           "metadata": {"service": "amo.ext.32681154", "to": "123", "received_at": NOW},
           "_embedded": {"contacts": [{"id": 345}], "leads": [{"id": 789}]}}
    assert watch.target(row) == (123, 789, 345, NOW)
    assert not watch.target(dict(row, pipeline_id=1))
    assert not watch.target(dict(row, created_at=1))
    row["_embedded"]["contacts"].append({"id": 678})
    assert not watch.target(row)


@pytest.mark.asyncio
async def test_new_customer(monkeypatch, tmp_path):
    monkeypatch.setenv("OISHA_CHAT_DB_PATH", str(tmp_path / "synthetic.db"))
    item = (123, 789, 345, NOW - 5000)
    monkeypatch.setattr(watch, "rows", AsyncMock(return_value=[item]))
    client, crm = AsyncMock(), AsyncMock()
    crm.get.return_value = {"id": 345, "custom_fields_values": None}
    client.get_messages.return_value = [msg("Patentlash qancha?")]
    for _ in range(2):
        await watch.process(crm, client, item, NOW)
    client.send_message.assert_awaited_once_with(123, watch.ASK, reply_to=8)
    crm.write.assert_not_awaited()


@pytest.mark.asyncio
async def test_excluded(monkeypatch):
    monkeypatch.setattr(watch, "is_private_contact", lambda **kw: True)
    client = AsyncMock()
    await watch.process(AsyncMock(), client, (123, 789, 345, NOW), NOW)
    client.get_messages.assert_not_awaited()

