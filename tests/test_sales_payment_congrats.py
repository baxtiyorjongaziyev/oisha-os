import asyncio
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src.handlers import non_crm_payment_intake, sales_payment_congrats as spc, sales_won_check

CASH_CARD = """💰 TO'LOV TASDIQLASH

📅 Sana: 07.11.2026
💵 Summa (so'm): 6.760.000
👤 Mijoz / Loyiha:Sinov loyihasi
🧾 To'lov turi: Naqd
🙋 Sotuvchi: Hasanboy
📎 Chek: Tasdiqlang @sinov_moliyachi"""


class FakeDb:
    def __init__(self):
        self.state = {}

    async def get_state(self, key):
        return self.state.get(key)

    async def set_state(self, key, value):
        self.state[key] = value


def _run(text=CASH_CARD, *, bot_sender=False, prior=None, quiet=False, repeat=False, no_db=False):
    db = FakeDb()
    key = "sales_payment_congrats:-1001234500010:77"
    if prior:
        db.state[key] = prior
    bot = SimpleNamespace(send_message=AsyncMock())
    crm = SimpleNamespace(amocrm=AsyncMock())
    ctx = SimpleNamespace(bot_client=bot, msg_controller=SimpleNamespace(db=None if no_db else db, crm=crm))
    event = SimpleNamespace(
        message=SimpleNamespace(message=text), chat_id=-1001234500010, id=77,
        get_sender=AsyncMock(return_value=SimpleNamespace(bot=bot_sender)),
    )
    # Guard against the previous intake path and both auxiliary bot routes.
    with ExitStack() as stack:
        stack.enter_context(patch.object(spc, "app_ctx", ctx))
        stack.enter_context(patch.object(spc, "is_quiet_hours", return_value=quiet))
        stack.enter_context(patch("httpx.AsyncClient", side_effect=AssertionError("unexpected network call")))
        won = stack.enter_context(patch.object(sales_won_check, "schedule_won_check"))
        intake = stack.enter_context(patch.object(non_crm_payment_intake, "handle_non_crm_client_info_reply"))
        asyncio.run(spc.sales_payment_congrats_handler(event))
        if repeat:
            asyncio.run(spc.sales_payment_congrats_handler(event))
        won.assert_not_called()
        intake.assert_not_awaited()
        assert crm.amocrm.mock_calls == []
    return bot, db.state.get(key)


def test_seller_card_is_pending_not_confirmation():
    bot, state = _run(repeat=True)
    bot.send_message.assert_awaited_once()
    text = bot.send_message.await_args.args[1]
    assert text.startswith("Tekshiruvda.")
    assert "hali tasdiqlanmagan" in text
    assert bot.send_message.await_args.kwargs["reply_to"] == 77
    assert state == "pending_verification"


def test_existing_old_state_not_replayed():
    bot, state = _run(prior="sent")
    bot.send_message.assert_not_awaited()
    assert state == "sent"


def test_non_cards_bots_quiet_hours_and_db_failure_are_silent():
    for options in (
        {"text": "Bugun 3 ta uchrashuv boʻldi"},
        {"text": "✅✅"},
        {"bot_sender": True},
        {"quiet": True},
        {"no_db": True},
    ):
        bot, state = _run(**options)
        bot.send_message.assert_not_awaited()
        assert state is None


def test_parses_real_card_variants():
    card = spc.parse_payment_card(CASH_CARD)
    assert card["amount"] == "6.760.000 soʻm"
    assert card["project"] == "Sinov loyihasi"
    assert card["seller"] == "Hasanboy"
    curly = spc.parse_payment_card("TOʻLOV TASDIQLASH\nSumma (soʻm): 880.000\nMijoz / Loyiha: USTARA")
    assert curly["amount"] == "880.000 soʻm"
    assert spc.parse_payment_card("Bugun 5 mln toʻlov keldi") is None
    assert spc.parse_payment_card("💰 TO'LOV TASDIQLASH\n💵 Summa (so'm):\n🙋 Sotuvchi:") is None


def test_oisha_reconnects_once_after_connection_error():
    bot = SimpleNamespace(
        send_message=AsyncMock(side_effect=[ConnectionError("disconnected"), None]),
        connect=AsyncMock(),
    )
    with patch.object(spc, "app_ctx", SimpleNamespace(bot_client=bot)):
        asyncio.run(spc._send_as_oisha(-100, 7, "Tekshiruvda"))
    bot.connect.assert_awaited_once()
    assert bot.send_message.await_count == 2


def test_oisha_falls_back_to_userbot_when_bot_client_fails():
    bot = SimpleNamespace(send_message=AsyncMock(side_effect=RuntimeError("bot dead")))
    user_client = SimpleNamespace(send_message=AsyncMock())
    with patch.object(spc, "app_ctx", SimpleNamespace(bot_client=bot, client=user_client)):
        asyncio.run(spc._send_as_oisha(-100, 7, "Tekshiruvda"))
    user_client.send_message.assert_awaited_once_with(-100, "Tekshiruvda", reply_to=7, link_preview=False)
