"""Synthetic CRM and Telegram fixtures only."""
import asyncio
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.services.core.leads import owner_claim as o


class Pool:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row

    async def execute(self, query, params=None):
        return [dict(r) for r in self.conn.execute(query, params or []).fetchall()]

    async def commit(self):
        self.conn.commit()


def sample():
    from src.services.call_analytics.sales_control import PIPELINE_ID
    return {"id": 42, "pipeline_id": PIPELINE_ID, "status_id": o.ST_NEW, "name": "Example",
                "_embedded": {"tags": [{"name": "Incoming"}]}}


def test_filters(monkeypatch):
    lead = sample()
    assert o.eligible(lead)
    assert not o.eligible(dict(lead, status_id=143))
    assert not o.eligible(dict(lead, custom_fields_values=[
        {"field_id": o.SELLER_FIELD_ID, "values": [{"value": "Rayxon"}]}]))
    lead["_embedded"]["tags"].append({"name": "Shahnoza"})
    assert not o.eligible(lead)
    monkeypatch.setattr(o, "is_private_contact", lambda **kw: True)
    assert not o.eligible(sample())


def test_owner_only(monkeypatch):
    owner = SimpleNamespace(phone="111111111", moizvonki_emails=["example"])
    monkeypatch.setattr(o.team_roster, "find_staff", lambda _: owner)
    call = {"user_account": "example", "client_number": "222222222", "src_number": owner.phone,
                "answered": 1, "start_time": 100, "duration": 15}
    assert list(o.owner_calls([call, dict(call, answered=0), dict(call, src_number="333333333")])) == [
        ("222222222", 100, 15)]


@pytest.mark.asyncio
@pytest.mark.parametrize("facebook", [False, True])
async def test_race(monkeypatch, facebook):
    pool = Pool()
    await o._sql(pool, o.SCHEMA)
    api = MagicMock(return_value={"message_id": 7})
    monkeypatch.setattr(o, "_bot_api", api)
    staff = {1: "shahnoza", 2: "rayxona"}
    monkeypatch.setattr(o.team_roster, "find_staff", lambda uid:
                        SimpleNamespace(role="seller", slug=staff[uid]) if uid in staff else None)
    lead = sample()
    original = [[{"text": "Creative", "url": "https://example.org"}],
                [{"text": "Quality", "callback_data": "quality:123"}]]
    keyboard = None
    if facebook:
        keyboard = {"inline_keyboard": original + [[o.facebook_button(42)]]}
        await o.take(pool, AsyncMock(), 43, 1, o.SALES_GROUP_ID, 7, facebook=keyboard)
        assert not await o._sql(pool, "SELECT * FROM owner_offers")
    else:
        for _ in range(2):
            await o.publish(pool, lead, "Example")
        assert api.call_count == 1
        assert api.call_args.args[1]["message_thread_id"] == 1020
    crm = AsyncMock()
    crm.get.return_value = lead

    async def write(method, path, body):
        assert method == "PATCH" and path.endswith("/42")
        assert body["_embedded"]["tags"][0]["name"] == "Incoming"
        value = body["custom_fields_values"][0]["values"][0]
        value["value"] = next(k for k, v in o.SELLER_ENUMS.items() if value["enum_id"] == v)
        lead.update(body)

    crm.write.side_effect = write
    for uid, chat, mid in [(3, o.SALES_GROUP_ID, 7), (1, 1, 7), (1, o.SALES_GROUP_ID, 9)]:
        await o.take(pool, crm, 42, uid, chat, mid)
    crm.write.assert_not_awaited()
    await asyncio.gather(*(o.take(pool, crm, 42, uid, o.SALES_GROUP_ID, 7, facebook=keyboard) for uid in staff))
    crm.write.assert_awaited_once()
    if facebook:
        assert api.call_args.args[0] == "editMessageReplyMarkup"
        assert api.call_args.args[1]["reply_markup"]["inline_keyboard"][:-1] == original
    else:
        assert api.call_args.args[1]["reply_markup"] == o.link(42)
    assert (await o._sql(pool, "SELECT done FROM owner_offers"))[0]["done"] == 1


@pytest.mark.asyncio
async def test_reassigned_before_click(monkeypatch):
    pool = Pool()
    await o._sql(pool, o.SCHEMA)
    api = MagicMock(return_value={'message_id': 7})
    monkeypatch.setattr(o, '_bot_api', api)
    lead = sample()
    await o.publish(pool, lead, 'Example')
    lead['_embedded']['tags'].append({'name': 'Rayxona'})
    crm = AsyncMock()
    crm.get.return_value = lead
    await o.finish(pool, crm, {'lid': 42, 'mid': 7, 'seller': 'shahnoza', 'card': 'Example'})
    crm.write.assert_not_awaited()
    assert api.call_args.args[0] == 'editMessageText'


@pytest.mark.asyncio
async def test_telegram_requires_two_way_owner_chat():
    pool = Pool()
    await o._sql(pool, 'CREATE TABLE tg_amo_messages(tg_user_id, account_key, direction, created_at)')
    await o._sql(pool, 'CREATE TABLE tg_amo_chat_links(tg_user_id, linked_lead_id, username)')
    await o._sql(pool, 'INSERT INTO tg_amo_chat_links VALUES(1,42,NULL)')
    for direction in ['tg_in', 'amo_out', 'tg_out', 'tg_out']:
        await o._sql(pool, 'INSERT INTO tg_amo_messages VALUES(1,?,?,CURRENT_TIMESTAMP)', ['owner', direction])
        assert len(await o._sql(pool, o.TG)) == int(direction == 'tg_out')


def test_private_country_code(monkeypatch):
    monkeypatch.setattr(o, "is_private_contact", lambda phone: phone == "998111111111")
    assert o.excluded("111111111")


@pytest.mark.asyncio
async def test_rejected_can_retry_but_unknown_cannot_duplicate(monkeypatch):
    pool = Pool()
    await o._sql(pool, o.SCHEMA)
    api = MagicMock(side_effect=[{"rejected": True}, None])
    monkeypatch.setattr(o, "_bot_api", api)
    for _ in range(3):
        await o.publish(pool, sample(), "Example")
    assert api.call_count == 2


def test_conversations_only_known_answered_single_seller():
    from src.services.call_analytics.answered_claim import conversations

    roster = {"mumtozmaxal@example.com": "Mumtozmaxal", "rayxona@example.com": "Rayxon"}
    call = {"client_number": "222222222", "answered": 1, "start_time": 100,
            "user_account": "mumtozmaxal@example.com"}
    assert list(conversations([call], roster, 101)) == [("222222222", "mumtozmaxal", 100)]
    assert not list(conversations([dict(call, answered=0)], roster, 101))
    assert not list(conversations([call, dict(call, user_account="rayxona@example.com")], roster, 101))
    assert not list(conversations([call], {}, 101))


@pytest.mark.asyncio
async def test_answer_without_button_repairs_tag_and_closes_card(monkeypatch):
    from src.services.call_analytics import answered_claim as ac

    pool = Pool()
    await o._sql(pool, o.SCHEMA)
    await o._sql(pool, ac.SCHEMA)
    api = MagicMock(return_value={"message_id": 7})
    monkeypatch.setattr(o, "_bot_api", api)
    lead = sample()
    await o.publish(pool, lead, "Example")
    crm = AsyncMock()
    crm.get.return_value = lead

    async def write(method, path, body):
        assert method == "PATCH" and path == "/api/v4/leads/42"
        assert body["_embedded"]["tags"] == [{"name": "Incoming"}, {"name": "Mumtozmaxal"}]
        field = body["custom_fields_values"][0]
        assert field["field_id"] == o.SELLER_FIELD_ID
        assert field["values"][0]["enum_id"] == o.SELLER_ENUMS["mumtozmaxal"]
        field["values"][0]["value"] = "Mumtozmaxal"
        lead.update(body)

    crm.write.side_effect = write
    for _ in range(2):
        await ac.assign(pool, crm, 42, "mumtozmaxal", 100)
    crm.write.assert_awaited_once()
    row = (await o._sql(pool, "SELECT * FROM owner_offers"))[0]
    assert row["done"] and row["seller"] == "mumtozmaxal"
    assert not ac.can_assign(lead, "rayxona")
    assert api.call_args.args[0] == "editMessageText"


@pytest.mark.asyncio
async def test_multiple_open_leads_are_not_assigned():
    from src.services.call_analytics.answered_claim import unique_lead

    crm = AsyncMock()
    contact = {"id": 12, "custom_fields_values": [{"field_code": "PHONE", "values": [{"value": "222222222"}]}],
               "_embedded": {"leads": [{"id": 42}, {"id": 43}]}}
    crm.get.side_effect = [{"_embedded": {"contacts": [contact]}},
                           {"_embedded": {"leads": [sample(), dict(sample(), id=43)]}}]
    assert await unique_lead(crm, "222222222", 100) is None


def test_matching_alias_and_private_contact():
    from src.services.call_analytics.answered_claim import can_assign
    from src.services.call_analytics.seller_ownership import contact_blocked

    lead = sample()
    lead["_embedded"]["tags"] = [{"name": "Rayxon"}, {"name": "sotuvchi:Rayxona"}]
    assert can_assign(lead, "rayxona")
    assert not can_assign(lead, "mumtozmaxal")
    assert contact_blocked({"name": "Mijoz emas", "id": 1, "_embedded": {}})
