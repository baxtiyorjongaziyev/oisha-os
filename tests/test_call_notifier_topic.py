"""Call analysis Telegram alert routes to its own topic via message_thread_id."""
from types import SimpleNamespace

import pytest

from src.services.core.calls import call_notifier


class FakeBotRuntime:
    def __init__(self):
        self.calls = []

    async def send_message(self, *, chat_id, text, **kwargs):
        self.calls.append({"chat_id": chat_id, "text": text, **kwargs})
        return SimpleNamespace(message_id=1)


@pytest.mark.asyncio
async def test_praise_in_one_existing_report(monkeypatch):
    import src.context as ctx

    bot = FakeBotRuntime()
    monkeypatch.setattr(ctx, "app_ctx", SimpleNamespace(bot_runtime=bot))
    await call_notifier.send_call_analysis_telegram_alert(
        lead_id=1, call_id="synthetic", category="Mijoz", summary="Test",
        client_mood="Ijobiy", next_steps="-", duration_seconds=120,
        manager_name="Test", caller_phone="",
        analysis={"sifat_bahosi": 90, "rubrik_amal_qiladi": True,
                  "rubrik_baholar": {"qiymat": 91, "ehtiyojlar": 98, "etirozlar": 100}},
    )
    assert len(bot.calls) == 1
    text = bot.calls[0]["text"]
    assert "Test, barakalla!" in text and "90/100" in text
    assert "Mijozga nima kerakligini" in text and "eʼtirozlariga" not in text


@pytest.mark.parametrize("data", [
    {"sifat_bahosi": 89, "lead_bahosi": 100}, {"sifat_bahosi": 101},
    {"sifat_bahosi": None}, {"sifat_bahosi": "no score"}, {"natija": "rad_etdi"},
    {"rubrik_amal_qiladi": False}, {"client_mood": "salbiy"},
])
def test_no_undeserved_praise(data):
    analysis = {"sifat_bahosi": 98, **data}
    assert not call_notifier.seller_praise("Test", "Mijoz", "", analysis)


def test_praise_only_for_named_seller_and_eligible_call():
    praise = call_notifier.seller_praise
    data = {"overall_score": "95", "rubrik_baholar": {"qiymat": {"ball": 97}}}
    for name in ("", "105", "Menejer #123", "Nomaʼlum", "Sotuv menejeri"):
        assert not praise(name, "Mijoz", "", data)
    assert not praise("Test", "Jamoa", "", data)
    assert not praise("Test", "Mijoz", "Salbiy", data)
    assert "Test &amp; Co, ajoyib suhbat!" in praise("Test & Co", "Mijoz", "", data)
    assert "aʼlo baholandi" in praise("Test", "Mijoz", "", {"overall_score": 100})


@pytest.mark.asyncio
async def test_call_alert_uses_dedicated_topic_and_thread_id(monkeypatch):
    bot = FakeBotRuntime()
    monkeypatch.setattr(call_notifier, "app_ctx", SimpleNamespace(bot_runtime=bot), raising=False)

    import src.context as ctx
    monkeypatch.setattr(ctx, "app_ctx", SimpleNamespace(bot_runtime=bot), raising=False)

    from src.settings import settings
    monkeypatch.setattr(settings, "CALL_ANALYSIS_GROUP_ID", -1003854308552, raising=False)
    monkeypatch.setattr(settings, "CALL_ANALYSIS_TOPIC_ID", 548, raising=False)

    await call_notifier.send_call_analysis_telegram_alert(
        lead_id=123,
        call_id="c1",
        category="Boshqa",
        summary="Test xulosa",
        client_mood="Noaniq",
        next_steps="Ertaga uchrashuv",
        duration_seconds=90,
        manager_name="Aziz",
        caller_phone="+998881993333",
        analysis={},
        task_id=None,
    )

    assert len(bot.calls) == 1
    call = bot.calls[0]
    assert call["chat_id"] == -1003854308552
    assert call["message_thread_id"] == 548
    assert "reply_to_message_id" not in call
    assert "Test xulosa" in call["text"]


@pytest.mark.asyncio
async def test_call_alert_defaults_to_call_analysis_topic(monkeypatch):
    bot = FakeBotRuntime()
    import src.context as ctx
    monkeypatch.setattr(ctx, "app_ctx", SimpleNamespace(bot_runtime=bot), raising=False)

    from src.settings import settings
    monkeypatch.setattr(settings, "CALL_ANALYSIS_GROUP_ID", None, raising=False)
    monkeypatch.setattr(settings, "CALL_ANALYSIS_TOPIC_ID", None, raising=False)
    monkeypatch.setattr(settings, "AMOCRM_ALERT_FORWARD_GROUP_ID", -100999, raising=False)
    monkeypatch.setattr(settings, "AMOCRM_ALERT_FORWARD_TOPIC_ID", 443, raising=False)

    await call_notifier.send_call_analysis_telegram_alert(
        lead_id=1, call_id="c2", category="Boshqa", summary="x", client_mood="Noaniq",
        next_steps="-", duration_seconds=10, manager_name="", caller_phone="",
        analysis={}, task_id=None,
    )

    # Lid/vazifa topiclariga tushmaydi: doim qo'ng'iroq tahlili topici (548)
    assert bot.calls[0]["chat_id"] == -1003854308552
    assert bot.calls[0]["message_thread_id"] == 548
