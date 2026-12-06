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
    assert llm.parse("**Ertaga** soat 15:00 — koʻrishamiz.", "x").text == "Ertaga soat 15:00, koʻrishamiz."


def test_claude_max_is_primary_provider_by_default(monkeypatch):
    monkeypatch.delenv("MRJON_REPLY_PROVIDERS", raising=False)
    providers = llm._providers()
    assert providers[0] == "claude_max"
    assert "anthropic" in providers and "gemini" in providers
    assert "Oʻzingni faqat" not in llm.system_prompt()


@pytest.mark.asyncio
async def test_generate_uses_claude_max_first_then_falls_back(monkeypatch):
    monkeypatch.delenv("MRJON_REPLY_PROVIDERS", raising=False)
    monkeypatch.setattr(llm, "system_prompt", lambda: "sys")
    tried = []

    async def _router(provider, prompt, system):
        tried.append(provider)
        if provider == "claude_max":
            return "Salom, guruhdagi variantni koʻrdim, juma kuni gaplashamiz."
        return "boshqa"

    monkeypatch.setattr(llm, "_router", _router)
    draft = await llm.generate("ctx", "salom")
    assert draft is not None
    assert draft.provider == "claude_max"
    assert tried == ["claude_max"]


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
async def test_draft_approve_button_sends_and_clears(wired):
    wired["draft"] = llm.Draft(text="Ertaga soat 11 da gaplashamiz.", provider="claude_max")
    bot = _FakeBot()

    res = await handler.process_business_message(_message(), client=bot, mode="draft")
    draft_id = res["draft_id"]
    assert draft_id
    markup = bot.calls[0][1]["reply_markup"]["inline_keyboard"][0]
    assert markup[0]["callback_data"] == f"bizdraft:send:{draft_id}"

    # Boshqa foydalanuvchi tasdiqlay olmaydi
    denied = await handler.execute_draft_action("send", draft_id, actor_id=999, client=bot)
    assert denied["ok"] is False

    # Egasi tasdiqlaganda mijozga yuboriladi va oʻqilgan deb belgilanadi
    bot.calls.clear()
    approved = await handler.execute_draft_action("send", draft_id, actor_id=42, client=bot)
    assert approved["ok"] is True and approved["status"] == "sent"
    assert bot.calls == [
        ("sendMessage", {"business_connection_id": "conn-x", "chat_id": 77, "text": "Ertaga soat 11 da gaplashamiz."})
    ]
    assert bot.read == [("conn-x", 77, 10)]


@pytest.mark.asyncio
async def test_personal_folder_contact_is_never_auto_sent_in_live_mode(wired, monkeypatch):
    async def _personal(_cid):
        return True

    monkeypatch.setattr(handler, "_is_personal_contact", _personal)
    wired["draft"] = llm.Draft(text="Salom!", provider="claude_max")
    bot = _FakeBot()

    result = await handler.process_business_message(_message(), client=bot, mode="live")
    assert result["status"] == "draft"
    assert "shaxsiy papka" in result["reason"]
    assert all("business_connection_id" not in p for _, p in bot.calls)


@pytest.mark.asyncio
async def test_amocrm_uncached_call_recording_is_transcribed_on_demand(monkeypatch):
    from src.services.core.business_reply import calls as calls_mod

    calls_mod._TRANSCRIPT_CACHE.clear()
    fetched_urls = []

    class _FakeAnalyzer:
        max_audio_mb = 19
        db = None
        free_ai_router = None

        def __init__(self, amocrm=None, db=None):
            self.amocrm = amocrm

        def _is_excluded_phone(self, _p):
            return False

        def _looks_like_call_note(self, note):
            return note.get("note_type") in ("call_in", "call_out")

        def _find_audio_url(self, payload):
            if isinstance(payload, dict):
                return payload.get("link") or (payload.get("params") or {}).get("link")
            return None

        def _extract_call_duration_seconds(self, note):
            return int((note.get("params") or {}).get("duration") or 0)

        def _extract_call_id(self, note, lead_id, url):
            return str((note.get("params") or {}).get("uniq") or note.get("id") or url)

        def _extract_phone_from_note(self, note):
            return str((note.get("params") or {}).get("phone") or "")

        async def _fetch_audio_bytes(self, url):
            fetched_urls.append(url)
            return b"fake-mp3-bytes", "audio/mpeg"

        async def _transcribe_inline(self, audio_bytes, mime_type, caller_phone=""):
            return "[00:04] Menejer: Juma soat 15:00 da Zoom qilamiz.\n[00:09] Mijoz: Boʻldi, kelishdik."

        async def _transcribe_openai(self, *_a):
            return None

    monkeypatch.setattr("src.services.core.call_analyzer.CallAnalyzer", _FakeAnalyzer)
    crm_notes = [
        {
            "id": 501,
            "note_type": "call_out",
            "created_at": 1_733_470_000,
            "params": {
                "uniq": "call-501",
                "duration": 95,
                "phone": "+998901234567",
                "link": "https://jonbrandingagency.moizvonki.ru/records/501.mp3",
            },
        }
    ]

    rows = await calls_mod.load_call_context(
        db=None, amo=object(), phone="998901234567", lead_ids=[1001], crm_notes=crm_notes
    )
    assert len(rows) == 1
    assert "Juma soat 15:00 da Zoom qilamiz" in rows[0]
    assert fetched_urls == ["https://jonbrandingagency.moizvonki.ru/records/501.mp3"]

    # Ikkinchi chaqiruv keshdan olinadi, qayta yuklanmaydi
    rows2 = await calls_mod.load_call_context(
        db=None, amo=object(), phone="998901234567", lead_ids=[1001], crm_notes=crm_notes
    )
    assert len(rows2) == 1 and len(fetched_urls) == 1


@pytest.mark.asyncio
async def test_gather_resolves_phone_from_chat_and_loads_groups_and_contact_calls(monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from src.services.core.business_reply import calls as calls_mod

    class _FakeTelethon:
        async def get_me(self):
            return SimpleNamespace(id=42)

        async def get_entity(self, _cid):
            return SimpleNamespace(phone=None, username="aziz_agro", first_name="Aziz", last_name="Karimov")

        async def get_messages(self, target, limit=40, from_user=None):
            if target == 77:
                # Eski javobimiz (kechagi) yangi xabarni skip qildirib yubormasligi kerak
                return [
                    SimpleNamespace(
                        id=100,
                        out=True,
                        message="Ertaga yozaman",
                        media=None,
                        reply_to=None,
                        date=datetime.fromtimestamp(1_733_300_000, timezone.utc),
                    ),
                    SimpleNamespace(
                        id=99,
                        out=False,
                        message="Mening raqamim +998 90 555 44 33",
                        media=None,
                        reply_to=None,
                        date=datetime.fromtimestamp(1_733_299_000, timezone.utc),
                    ),
                ]
            if from_user:
                return []
            return [
                SimpleNamespace(
                    id=55,
                    out=False,
                    sender_id=500,
                    sender=SimpleNamespace(first_name="Hasanboy", last_name=""),
                    message="Logotip 2-variantni tashladim",
                    media=SimpleNamespace(),
                    file=SimpleNamespace(name="agro_logo_v2.pdf"),
                    date=datetime.fromtimestamp(1_733_460_000, timezone.utc),
                )
            ]

        async def __call__(self, _req):
            return SimpleNamespace(
                chats=[
                    SimpleNamespace(
                        id=9001, title="Aziz Agro x Jon Branding", participants_count=5, megagroup=False, broadcast=False
                    )
                ]
            )

    class _FakeAmo:
        async def find_contacts_by_phone_async(self, phone):
            assert phone == "998905554433"
            return [{"id": 301, "name": "Aziz Karimov", "_embedded": {"leads": [{"id": 701}]}}]

        async def get_lead(self, lead_id):
            return {"id": lead_id, "name": "Agro Brending", "price": 15000000, "status_id": 111}

        async def get_lead_open_tasks(self, _lead_id):
            return [{"text": "Shartnoma loyihasini yuborish"}]

        async def get_lead_notes(self, _lead_id):
            return []

        async def get_notes(self, entity_type, *, entity_id=None, limit=25):
            assert entity_type == "contacts" and entity_id == 301
            return [{"id": 88, "note_type": "call_in", "created_at": 1_733_465_000, "params": {"duration": 60, "link": "https://rec/88.mp3"}}]

    async def _fake_load_calls(**kwargs):
        assert kwargs["phone"] == "998905554433"
        assert len(kwargs["crm_notes"]) == 1
        return ["[06.12 11:00] amoCRM zapis transkript: Mijoz agro_logo_v2 boʻyicha fikr bildirdi."]

    from src.context import app_ctx

    monkeypatch.setattr(app_ctx, "client", _FakeTelethon())
    monkeypatch.setattr("src.services.api_server.helpers._get_amocrm_instance", lambda: _FakeAmo())
    monkeypatch.setattr("src.services.api_server.helpers._get_db_instance", lambda: None)
    monkeypatch.setattr(calls_mod, "load_call_context", _fake_load_calls)

    ctx = await ctx_mod.gather(
        77, owner_id=42, name="Aziz", message_id=10, message_date=1_733_470_000, client_text="Salom, nima boʻldi?"
    )

    assert ctx.owner_replied_last is False
    assert ctx.phone == "998905554433"
    prompt = ctx.to_prompt()
    assert "+998905554433" in prompt
    assert "Aziz Agro x Jon Branding" in prompt
    assert "Hasanboy: [fayl: agro_logo_v2.pdf] Logotip 2-variantni tashladim" in prompt
    assert "Shartnoma loyihasini yuborish" in prompt
    assert "Mijoz agro_logo_v2 boʻyicha fikr bildirdi" in prompt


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
