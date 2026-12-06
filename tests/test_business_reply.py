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
    monkeypatch.setattr("src.settings.settings.OWNER_ID", 42, raising=False)
    state = {"ctx": ctx_mod.ClientContext(chat_id=77, name="Aziz", sources=["tarix", "amocrm"]), "draft": None}

    async def _gather(chat_id, **kwargs):
        return state["ctx"]

    async def _generate(block, text):
        return state["draft"]

    async def _not_pulled():
        return False

    async def _latest(chat_id, **kwargs):
        return state["latest"]

    state["latest"] = True
    monkeypatch.setattr(ctx_mod, "gather", _gather)
    monkeypatch.setattr(ctx_mod, "still_latest", _latest)
    monkeypatch.setattr(llm, "generate", _generate)
    monkeypatch.setattr(handler, "_kill_switch_pulled", _not_pulled)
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
async def test_live_mode_fallback_model_goes_to_owner(wired, monkeypatch):
    monkeypatch.setenv("MRJON_LIVE_PROVIDERS", "anthropic,gemini")
    wired["draft"] = llm.Draft(text="Бу ном — Goziyev Baxtiyorjon.", provider="groq")
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="live")

    assert result["status"] == "draft" and "groq" in result["reason"]
    assert len(bot.calls) == 1
    payload = bot.calls[0][1]
    assert payload["chat_id"] == 42 and "business_connection_id" not in payload
    assert "Бу ном — Goziyev Baxtiyorjon." in payload["text"]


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
async def test_handle_business_message_rejects_without_owner_id(monkeypatch):
    monkeypatch.setenv("MRJON_BUSINESS_MODE", "draft")
    monkeypatch.setattr("src.settings.settings.OWNER_ID", 0, raising=False)
    result = await handler.handle_business_message(_message())
    assert result == {"handled": False, "reason": "unauthorized_connection"}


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

    async def _router(provider, prompt, system, probe=False):
        return "Salom, ertaga koʻrishamiz."

    monkeypatch.setattr(llm, "_anthropic", _anthropic)
    monkeypatch.setattr(llm, "_router", _router)

    draft = await llm.generate("ctx", "salom")
    assert draft.provider == "gemini" and draft.text == "Salom, ertaga koʻrishamiz."


@pytest.mark.asyncio
async def test_generate_returns_none_when_everything_fails(monkeypatch):
    monkeypatch.setenv("MRJON_REPLY_PROVIDERS", "gemini")
    monkeypatch.setattr(llm, "system_prompt", lambda: "sys")

    async def _router(provider, prompt, system, probe=False):
        raise RuntimeError("429")

    monkeypatch.setattr(llm, "_router", _router)
    monkeypatch.setattr(llm, "RETRY_DELAY", 0)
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


@pytest.mark.asyncio
async def test_live_send_skipped_when_conversation_moved_on(wired):
    wired["draft"] = llm.Draft(text="Ha.", provider="gemini")
    wired["latest"] = False
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="live")

    assert result["reason"] == "conversation_moved_on" and bot.calls == []


@pytest.mark.asyncio
async def test_kill_switch_forces_draft(wired, monkeypatch):
    async def _pulled():
        return True

    monkeypatch.setattr(handler, "_kill_switch_pulled", _pulled)
    wired["draft"] = llm.Draft(text="Ha.", provider="gemini")
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="live")

    assert result["status"] == "draft" and bot.calls[0][1]["chat_id"] == 42


def test_owner_id_reads_bot_api_user_object(monkeypatch):
    monkeypatch.setattr("src.settings.settings.OWNER_ID", 0, raising=False)
    assert handler._owner_id({"user": {"id": 555}, "user_chat_id": 555}) == 555
    assert handler._owner_id({"user_id": 42}) == 42


@pytest.mark.asyncio
async def test_foreign_business_connection_is_rejected(wired, monkeypatch):
    from src.api.routes.state import api_state

    monkeypatch.setattr("src.settings.settings.OWNER_ID", 42, raising=False)
    monkeypatch.setitem(api_state.business_connections, "conn-x", {"user": {"id": 999}, "rights": {"can_reply": True}})
    wired["draft"] = llm.Draft(text="Ha.", provider="gemini")
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="live")

    assert result["reason"] == "unauthorized_connection" and bot.calls == []


@pytest.mark.asyncio
async def test_kill_switch_fails_closed_without_db(monkeypatch):
    monkeypatch.setattr("src.services.api_server.helpers._get_db_instance", lambda: None)
    assert await handler._kill_switch_pulled() is True


@pytest.mark.asyncio
async def test_memory_freshness_rejects_newer_client_message():
    ctx_mod._MEMORY.pop(321, None)
    ctx_mod.record_message(321, "Mijoz", "birinchi", 1.0)
    ctx_mod.record_message(321, "Mijoz", "ikkinchi", 2.0)
    assert await ctx_mod.still_latest(321, owner_id=0, message_id=1, expected_text="birinchi") is False
    assert await ctx_mod.still_latest(321, owner_id=0, message_id=2, expected_text="ikkinchi") is True


def test_duplicate_update_is_claimed_once():
    handler._seen.clear()
    msg = _message()
    assert handler._claim(msg) is True
    assert handler._claim(msg) is False


def test_username_search_requires_exact_match():
    contact = {"name": "Aziz", "custom_fields_values": [{"values": [{"value": "https://t.me/Aziz_Brand"}]}]}
    assert ctx_mod._mentions_username(contact, "aziz_brand")
    assert not ctx_mod._mentions_username({"name": "aziz_brand", "custom_fields_values": []}, "aziz_brand")


def test_memory_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(ctx_mod, "MAX_CHATS", 3)
    ctx_mod._MEMORY.clear()
    for chat in range(5):
        ctx_mod.record_message(chat, "Mijoz", "salom", 1.0)
    assert list(ctx_mod._MEMORY) == [2, 3, 4]


@pytest.mark.asyncio
async def test_call_rows_as_dicts_are_read_by_column(monkeypatch):
    class _Cursor:
        async def fetchall(self):
            return [{"analyzed_at": "2026-12-01T10:00", "summary": "logo kelishildi", "outcome": "ok", "next_steps": "eskiz", "transcript": ""}]

    class _Conn:
        def execute(self, *a):
            return _Cursor()

    class _Db:
        def get_connection(self):
            return _Conn()

    monkeypatch.setattr("src.services.api_server.helpers._get_db_instance", lambda: _Db())
    ctx = ctx_mod.ClientContext(chat_id=1, phone="998901234567")
    await ctx_mod._load_calls(ctx, [5])
    assert "logo kelishildi" in ctx.calls[0]


def test_memory_keeps_arrival_order_within_same_second():
    ctx_mod._MEMORY.pop(654, None)
    ctx_mod.record_message(654, "Men", "javob", 10.7)
    ctx_mod.record_message(654, "Mijoz", "yangi savol", 10.0)
    assert [row[1] for row in ctx_mod._memory_rows(654)] == ["Men", "Mijoz"]


@pytest.mark.asyncio
async def test_busy_queue_still_records_message(wired, monkeypatch):
    handler._seen.clear()
    ctx_mod._MEMORY.pop(77, None)
    monkeypatch.setattr(handler, "MAX_PENDING", 0)
    result = await handler.handle_business_message(_message("bekor qiling"))
    assert result["reason"] == "busy"
    assert ctx_mod._memory_rows(77)[-1][2] == "bekor qiling"


@pytest.mark.asyncio
async def test_unknown_connection_is_fetched_then_authorized(monkeypatch):
    from src.api.routes.state import api_state

    monkeypatch.setattr("src.settings.settings.OWNER_ID", 42, raising=False)
    api_state.business_connections.pop("conn-new", None)

    class _Bot:
        async def call(self, method, payload):
            assert method == "getBusinessConnection"
            return {"id": "conn-new", "user": {"id": 42}, "is_enabled": True}

    conn = await handler._resolve_connection("conn-new", _Bot())
    assert handler._authorized(conn)
    assert handler._authorized({}) is False
    api_state.business_connections.pop("conn-new", None)


@pytest.mark.asyncio
async def test_lagging_history_is_not_fresh(monkeypatch):
    class _Msg:
        id, out, message, media, date = 5, False, "eski", None, None

    class _Client:
        async def get_messages(self, chat_id, limit):
            return [_Msg()]

    async def _client(owner_id):
        return _Client()

    monkeypatch.setattr(ctx_mod, "_owner_client", _client)
    assert await ctx_mod.still_latest(77, owner_id=42, message_id=9) is False
    assert await ctx_mod.still_latest(77, owner_id=42, message_id=5) is True


def test_username_match_rejects_url_suffix():
    contact = {"custom_fields_values": [{"values": [{"value": "https://evil.example/t.me/aziz_brand"}]}]}
    assert not ctx_mod._mentions_username(contact, "aziz_brand")


@pytest.mark.parametrize("text", ["Rahmat katta", "Хоп", "ok!", "👍", "Рахмат ака", ""])
def test_short_acks_are_skipped(text):
    from src.services.core.business_reply import filters

    assert filters.skip_reason({"from": {"id": 77}, "text": text}) == "short_ack"


def test_real_question_is_not_skipped():
    from src.services.core.business_reply import filters

    assert filters.skip_reason({"from": {"id": 77}, "text": "Logo qachon tayyor?"}) == ""


def test_bots_and_team_are_skipped():
    from src.services.core.business_reply import filters

    assert filters.skip_reason({"from": {"id": 5, "username": "AvtotestPulBot"}, "text": "Obuna boʻling"}) == "bot"
    assert filters.skip_reason({"from": {"id": 9, "username": "jonbranding_finansist"}, "text": "Kanalga qoʻshing"}) == "team_member"
    assert filters.is_staff_phone("998935658055")


@pytest.mark.asyncio
async def test_generate_retries_once_after_failure(monkeypatch):
    monkeypatch.setenv("MRJON_REPLY_PROVIDERS", "gemini")
    monkeypatch.setattr(llm, "system_prompt", lambda: "sys")
    calls, sleeps, probes = [], [], []

    async def _sleep(delay):
        sleeps.append(delay)

    async def _router(provider, prompt, system, probe=False):
        calls.append(provider)
        probes.append(probe)
        if len(calls) == 1:
            raise RuntimeError("429")
        return "Ertaga yozaman."

    monkeypatch.setattr(llm.asyncio, "sleep", _sleep)
    monkeypatch.setattr(llm, "_router", _router)
    draft = await llm.generate("ctx", "salom")
    assert draft.text == "Ertaga yozaman." and len(calls) == 2
    assert sleeps == [llm.RETRY_DELAY] and probes == [False, True]


@pytest.mark.asyncio
async def test_ack_is_recorded_but_not_queued(wired):
    handler._seen.clear()
    ctx_mod._MEMORY.pop(77, None)
    result = await handler.handle_business_message(_message("Rahmat katta"))
    assert result["reason"] == "short_ack"
    assert ctx_mod._memory_rows(77)[-1][2] == "Rahmat katta"


def test_style_pairs_skip_acks_and_old_messages():
    from datetime import datetime, timedelta, timezone

    from src.services.core.business_reply import style_memory

    now = datetime.now(timezone.utc)

    class M:
        def __init__(self, text, out, days_ago):
            self.message, self.out, self.date = text, out, now - timedelta(days=days_ago)

    msgs = [
        M("eski savol", False, 2000), M("eski javob", True, 2000),
        M("Logo narxi qancha?", False, 3), M("Paketga qarab, ertaga taqdimot tashlayman", True, 3),
        M("Rahmat", False, 2), M("Xop", True, 2),
    ]
    pairs = style_memory.pair_messages(msgs, now - timedelta(days=365 * 3))
    assert [(c, r) for c, r, _ in pairs] == [("Logo narxi qancha?", "Paketga qarab, ertaga taqdimot tashlayman")]


def test_style_pairs_reset_after_long_gap_and_drop_acks():
    from datetime import datetime, timedelta, timezone

    from src.services.core.business_reply import style_memory

    now = datetime.now(timezone.utc)

    class M:
        def __init__(self, text, out, hours_ago):
            self.message, self.out, self.date = text, out, now - timedelta(hours=hours_ago)

    msgs = [
        M("Logo qancha turadi?", False, 100), M("Yaxshi kun koʻrishga", True, 50),
        M("Rahmat", False, 5), M("Banner kerak edi", False, 4), M("Ertaga maket tashlayman", True, 3),
    ]
    pairs = style_memory.pair_messages(msgs, now - timedelta(days=30))
    assert [(c, r) for c, r, _ in pairs] == [("Banner kerak edi", "Ertaga maket tashlayman")]


@pytest.mark.asyncio
async def test_style_examples_rank_similar_and_mask(monkeypatch):
    from collections import Counter

    from src.services.core.business_reply import style_memory

    monkeypatch.setattr(style_memory, "_index", [])
    monkeypatch.setattr(style_memory, "_df", Counter())
    style_memory._add_to_index("Logotip narxi qancha boʻladi?", "5 000 000 dan boshlanadi, @manager yozadi")
    style_memory._add_to_index("Qachon uchrashamiz?", "Ertaga soat 3 da")
    found = await style_memory.examples("logotip narxi")
    assert len(found) == 1 and "[raqam]" in found[0] and "@[username]" in found[0]
    assert "Logotip" not in found[0]  # mijozning eski matni promptga bormaydi


def test_secret_like_pairs_are_not_saved():
    from src.services.core.business_reply import style_memory

    assert style_memory._SECRET.search("parolim: qwerty")
    assert style_memory._SECRET.search("sk_live_" + "a" * 40)
    assert not style_memory._SECRET.search("Ertaga soat 3 da uchrashamiz")


def test_question_marks_are_not_acks():
    from src.services.core.business_reply import filters

    assert not filters.is_ack("???")
    assert filters.skip_reason({"from": {"id": 77}, "text": "?"}) == ""


def test_owner_reply_to_team_is_not_learned(monkeypatch):
    learned = []
    monkeypatch.setattr(handler, "_learn_from_owner", lambda chat_id, text, ts=None: learned.append(text))
    monkeypatch.setattr(handler, "_authorized", lambda conn: True)
    msg = {"business_connection_id": "c", "chat": {"id": 8611068511, "username": "jonbranding_finansist"}, "text": "Xop, qilaman"}
    handler.record_business_message(msg, owner=True)
    assert learned == []
    handler.record_business_message({**msg, "chat": {"id": 555, "username": "client1"}}, owner=True)
    assert learned == ["Xop, qilaman"]
