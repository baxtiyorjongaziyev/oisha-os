"""Mr.Jon Telegram Business javoblari: qoralama/live rejim, jim turish, model zanjiri."""
import pytest

from src.services.core.business_reply import context as ctx_mod
from src.services.core.business_reply import handler, llm


class _FakeBot:
    def __init__(self):
        self.calls = []
        self.read = []

    async def call(self, method, payload):
        self.calls.append((method, payload))
        return {"message_id": 1}

    async def read_business_message(self, connection_id, chat_id, message_id):
        self.read.append((connection_id, chat_id, message_id))


def _message(text="Logotip qachon tayyor boʻladi?"):
    return {
        "business_connection_id": "conn-x",
        "message_id": 10,
        "from": {"id": 77, "first_name": "Aziz"},
        "chat": {"id": 77},
        "text": text,
    }


@pytest.fixture
def wired(monkeypatch):
    from src.api.routes.state import api_state

    monkeypatch.setitem(api_state.business_connections, "conn-x", {"user_id": 42, "rights": {"can_reply": True}})
    monkeypatch.setattr("src.time_utils.is_quiet_hours", lambda *a, **k: False)
    state = {"ctx": ctx_mod.ClientContext(chat_id=77, name="Aziz", sources=["tarix", "amocrm"]), "draft": None}

    async def _gather(chat_id, **kwargs):
        return state["ctx"]

    async def _generate(block, text):
        return state["draft"]

    monkeypatch.setattr(ctx_mod, "gather", _gather)
    monkeypatch.setattr(llm, "generate", _generate)
    return state


@pytest.mark.asyncio
async def test_draft_mode_sends_to_owner_not_client(wired):
    wired["draft"] = llm.Draft(text="Juma kuni koʻrsataman.", provider="anthropic")
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="draft")

    assert result["status"] == "draft"
    assert len(bot.calls) == 1
    method, payload = bot.calls[0]
    assert payload["chat_id"] == 42 and "business_connection_id" not in payload
    assert "Juma kuni koʻrsataman." in payload["text"]
    assert bot.read == []  # qoralama rejimida xabar oʻqilgan deb belgilanmaydi


@pytest.mark.asyncio
async def test_live_mode_replies_through_business_connection(wired):
    wired["draft"] = llm.Draft(text="Juma kuni koʻrsataman.", provider="anthropic")
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="live")

    assert result == {"status": "sent", "provider": "anthropic"}
    assert bot.calls == [("sendMessage", {"business_connection_id": "conn-x", "chat_id": 77, "text": "Juma kuni koʻrsataman."})]
    assert bot.read == [("conn-x", 77, 10)]


@pytest.mark.asyncio
async def test_live_mode_complaint_goes_to_owner(wired):
    wired["draft"] = llm.Draft(text="Uzr, hozir koʻraman.", provider="gemini")
    bot = _FakeBot()

    result = await handler.process_business_message(_message("Pulimni qaytarib bering"), client=bot, mode="live")

    assert result["status"] == "draft"
    assert all("business_connection_id" not in p for _, p in bot.calls)


@pytest.mark.asyncio
async def test_live_mode_without_reply_right_falls_back_to_draft(wired, monkeypatch):
    from src.api.routes.state import api_state

    monkeypatch.setitem(api_state.business_connections, "conn-x", {"user_id": 42, "rights": {"can_read_messages": True}})
    wired["draft"] = llm.Draft(text="Ha, ertaga.", provider="gemini")
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="live")

    assert result["status"] == "draft"
    assert bot.calls[0][1]["chat_id"] == 42


@pytest.mark.asyncio
async def test_all_models_failed_sends_nothing_to_client(wired):
    wired["draft"] = None
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="live")

    assert result == {"status": "silent", "reason": "all_models_failed"}
    assert all(p["chat_id"] == 42 for _, p in bot.calls)
    assert not any("texnik muammo" in p["text"] for _, p in bot.calls)


@pytest.mark.asyncio
async def test_no_reply_needed_stays_silent(wired):
    wired["draft"] = llm.Draft(text="", provider="gemini", silent=True)
    bot = _FakeBot()

    result = await handler.process_business_message(_message("rahmat"), client=bot, mode="live")

    assert result["status"] == "silent" and bot.calls == []


@pytest.mark.asyncio
async def test_owner_already_answered_is_skipped(wired):
    wired["ctx"].owner_replied_last = True
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="live")

    assert result["reason"] == "owner_already_replied" and bot.calls == []


@pytest.mark.asyncio
async def test_handle_business_message_off_mode(monkeypatch):
    monkeypatch.setenv("MRJON_BUSINESS_MODE", "off")
    result = await handler.handle_business_message(_message())
    assert result == {"handled": False, "reason": "business_mode_off"}


def test_default_mode_is_draft(monkeypatch):
    monkeypatch.delenv("MRJON_BUSINESS_MODE", raising=False)
    assert handler.business_mode() == "draft"
    monkeypatch.setenv("MRJON_BUSINESS_MODE", "nonsense")
    assert handler.business_mode() == "draft"


def test_parse_markers():
    assert llm.parse("JIM", "x").silent is True
    owner = llm.parse("EGAGA: narx kelishuvi\nBaxtiyorjon oʻzi yozadi.", "x")
    assert owner.owner_reason == "narx kelishuvi" and owner.text == "Baxtiyorjon oʻzi yozadi."
    assert llm.parse("Ha, ertaga yuboraman.", "x").text == "Ha, ertaga yuboraman."


def test_subscription_provider_is_never_used(monkeypatch):
    monkeypatch.setenv("MRJON_REPLY_PROVIDERS", "claude_max,anthropic,gemini")
    assert llm._providers() == ["anthropic", "gemini"]


@pytest.mark.asyncio
async def test_generate_falls_through_providers(monkeypatch):
    monkeypatch.setenv("MRJON_REPLY_PROVIDERS", "anthropic,gemini")
    monkeypatch.setattr(llm, "system_prompt", lambda: "sys")

    async def _anthropic(prompt, system):
        raise RuntimeError("401")

    async def _router(provider, prompt, system):
        return "Salom, ertaga koʻrishamiz."

    monkeypatch.setattr(llm, "_anthropic", _anthropic)
    monkeypatch.setattr(llm, "_router", _router)

    draft = await llm.generate("ctx", "salom")
    assert draft.provider == "gemini" and draft.text == "Salom, ertaga koʻrishamiz."


@pytest.mark.asyncio
async def test_generate_returns_none_when_everything_fails(monkeypatch):
    monkeypatch.setenv("MRJON_REPLY_PROVIDERS", "gemini")
    monkeypatch.setattr(llm, "system_prompt", lambda: "sys")

    async def _router(provider, prompt, system):
        raise RuntimeError("429")

    monkeypatch.setattr(llm, "_router", _router)
    assert await llm.generate("ctx", "salom") is None


@pytest.mark.asyncio
async def test_gather_without_sources_uses_memory(monkeypatch):
    monkeypatch.setattr("src.services.api_server.helpers._get_amocrm_instance", lambda: None)
    monkeypatch.setattr("src.services.api_server.helpers._get_db_instance", lambda: None)
    ctx_mod._MEMORY.pop(91, None)
    ctx_mod.record_message(91, "Mijoz", "Salom, logo kerak edi", 1_700_000_000)

    ctx = await ctx_mod.gather(91, owner_id=0, name="Ali")

    assert "xotira" in ctx.sources
    assert "Salom, logo kerak edi" in ctx.to_prompt()


@pytest.mark.asyncio
async def test_bridge_is_silent_on_business_channel_failure(monkeypatch):
    import src.openclaw_bridge as bridge

    async def _boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(bridge, "_get_orchestrator", _boom)
    monkeypatch.setattr("src.services.core.systematizer.observations.record_observation", lambda *a, **k: None)
    reply = await bridge.handle_openclaw_message(text="salom", channel="telegram_business", persona="mrjon")
    assert reply == ""
