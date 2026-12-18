"""Synthetic CRM fixtures only."""

import time
from unittest.mock import AsyncMock, Mock

import pytest

from src.services.core.marketing import tez_meta as m
from src.services.core.marketing import tez_sync as s


def deal():
    return {
        "id": 1,
        "price": 100,
        "closed_at": int(time.time()),
        "status_id": 142,
        "_embedded": {
            "tags": [{"name": "Tez Natija"}],
            "contacts": [{"id": 7, "is_main": True}],
        },
    }


def customer():
    return {
        "id": 7,
        "custom_fields_values": [
            {"field_code": "EMAIL", "values": [{"value": "test@example.invalid"}]},
            {"field_id": 1562973, "field_type": "checkbox", "values": [{"value": True}]},
        ],
    }


def test_purchase():
    data = {"consent": True, "currency": "UZS", "attributed": False}
    event = m.purchase(deal(), customer(), **data)
    assert event["event_id"] == "amo-won-1"
    assert "lead_id" not in event["user_data"] and "@" not in str(event)
    for change in [
        {"price": 0},
        {"status_id": 143},
        {"closed_at": 1},
        {"_embedded": {}},
    ]:
        assert not m.purchase(deal() | change, customer(), **data)
    for change in [{"consent": False}, {"currency": None}, {"attributed": True}]:
        assert not m.purchase(deal(), customer(), **(data | change))


@pytest.mark.asyncio
async def test_all_sources(monkeypatch):
    person = customer()
    monkeypatch.setattr(s, "fetch", AsyncMock(return_value=person))
    lead = deal() | {"status_id": 143, "loss_reason_id": 24466626}
    lead["_embedded"]["tags"] = []
    rows = set()
    await s.process(None, lead, "41", rows, "UZS")
    await s.process(None, lead | {"loss_reason_id": 24466614}, "1562973", rows, "UZS")
    assert not rows
    await s.process(None, lead, "1562973", rows, "UZS")
    assert len(rows) == 1 and "@" not in str(rows)


@pytest.mark.asyncio
async def test_sync(monkeypatch):
    monkeypatch.setenv("META_CRM_OUTCOMES_FROM", "1")
    monkeypatch.setattr(
        s,
        "fetch",
        AsyncMock(
            side_effect=[
                {"id": 32681154, "currency": "UZS"},
                {"_embedded": {"leads": [deal()]}},
                customer(),
            ]
        ),
    )
    monkeypatch.setattr(s, "attributed", Mock(return_value=False))
    monkeypatch.setattr(m.meta_capi, "is_enabled", lambda: True)
    monkeypatch.setattr(
        m.meta_capi, "_config", lambda: {"test_code": "test", "dataset_id": "fixture"}
    )
    save = AsyncMock(return_value=True)
    monkeypatch.setattr(m.capi_platform_store, "enqueue", save)
    await s.sync(None)
    save.assert_awaited_once()
    assert save.await_args.args[0]["event_name"] == "Purchase"


def test_audience_requires_confirmed_acceptance(monkeypatch):
    client = Mock(access_token="fixture", api_version="vNN")
    monkeypatch.setattr(s, "MetaAdsClient", lambda: client)
    post = Mock()
    monkeypatch.setattr(s.requests, "post", post)
    rows = {("", m.identifiers(customer())["em"][0])}
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"num_received": 1, "num_invalid_entries": 0}
    s.add_exclusions("123", rows)
    assert "@" not in post.call_args.kwargs["data"]["payload"]
    post.return_value.json.return_value = {"num_received": 0, "num_invalid_entries": 1}
    with pytest.raises(RuntimeError):
        s.add_exclusions("123", rows)


@pytest.mark.asyncio
async def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("META_CRM_OUTCOMES_FROM", raising=False)
    read = AsyncMock()
    monkeypatch.setattr(s, "fetch", read)
    await s.sync(None)
    read.assert_not_awaited()
