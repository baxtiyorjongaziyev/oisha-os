import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from src.services.core.systematizer import repetition_advisor as ra

D0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def _msg(text, day, sender=1, chat="A"):
    return {"text": text, "date": D0 + timedelta(days=day), "sender_id": sender, "chat": chat}


def test_signature_drops_numbers_links_mentions():
    a = ra.signature("Kunlik hisobot: 12 ta lid, @shahnoza https://x.uz/1 Sheetsga yozildi")
    b = ra.signature("Kunlik hisobot: 7 ta lid, @rayxona https://x.uz/2 Sheetsga yozildi")
    assert a and a == b
    assert ra.signature("ok") == ""


def test_needs_count_and_distinct_days():
    same_day = [_msg("Kunlik hisobot lid Sheetsga yozildi", 0) for _ in range(5)]
    assert ra.find_repetitions(same_day) == []
    spread = [_msg(f"Kunlik hisobot {i} lid Sheetsga yozildi", i % 3, chat=f"c{i}") for i in range(4)]
    (p,) = ra.find_repetitions(spread)
    assert p.count == 4 and p.days == 3 and len(p.chats) == 4


class FakeRouter:
    def __init__(self, text):
        self.text, self.calls = text, 0

    async def generate_text(self, prompt, **kw):
        self.calls += 1
        return SimpleNamespace(text=self.text)


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text))


class FakeClient:
    """Two dialogs: one with owner/staff/client messages, one bot dialog."""

    def __init__(self, msgs):
        self.msgs = msgs

    async def iter_dialogs(self, limit=None):
        yield SimpleNamespace(id=1, name="Mijoz A", entity=SimpleNamespace(bot=False, broadcast=False))
        yield SimpleNamespace(id=2, name="Bot", entity=SimpleNamespace(bot=True, broadcast=False))

    async def iter_messages(self, dialog, limit=None):
        for m in self.msgs:
            yield m


def _tg(text, hours_ago, out=False, sender=999):
    return SimpleNamespace(text=text, out=out, sender_id=sender,
                           date=datetime.now(timezone.utc) - timedelta(hours=hours_ago))


def test_collect_tags_team_and_client_and_skips_old():
    client = FakeClient([_tg("owner text here now", 1, out=True), _tg("staff text here now", 2, sender=7),
                         _tg("client question here", 3), _tg("too old owner text", 24 * 30, out=True)])
    got = asyncio.run(ra.collect_messages(client, staff_ids={7}, days=7))
    assert [(m["text"], m["role"]) for m in got] == [
        ("owner text here now", "team"), ("staff text here now", "team"), ("client question here", "client")]


def test_team_and_client_patterns_are_separate():
    msgs = [dict(_msg("Narxlar qancha logotip uchun", i % 3), role="client") for i in range(3)]
    msgs += [dict(_msg("Narxlar qancha logotip uchun", i % 3), role="team") for i in range(3)]
    roles = sorted(p.role for p in ra.find_repetitions(msgs))
    assert roles == ["client", "team"]


def test_client_proposal_wording_and_no_raw_quote(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "_staff_ids", lambda: set())
    msgs = [_tg(f"Logotip narxi qancha boʻladi {i}", 30 * i) for i in range(4)]
    router = FakeRouter('{"task": "Logotip narxi", "automation": "FAQ bot", "missing": [], '
                        '"weekly_minutes": 30, "worth_it": true}')
    bot = FakeBot()
    asyncio.run(ra.run_repetition_advisor(FakeClient(msgs), bot, router,
                                          ra.ProposalStore(tmp_path / "s.json"), now=datetime(2026, 12, 1, 10, 30)))
    text = bot.sent[0][1]
    assert "Mijozlar takror" in text and "boʻladi" not in text


def test_run_posts_once_and_respects_quiet_hours(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "_staff_ids", lambda: set())
    msgs = [_tg(f"Kunlik hisobot {i} lid Sheetsga yozildi", 30 * i, out=True) for i in range(4)]
    router = FakeRouter('{"task": "Hisobot", "automation": "AmoCRM -> Sheets", '
                        '"missing": ["Sheets ID"], "weekly_minutes": 60, "worth_it": true}')
    store = ra.ProposalStore(tmp_path / "s.json")
    bot = FakeBot()
    day = datetime(2026, 12, 1, 10, 30)

    assert asyncio.run(ra.run_repetition_advisor(FakeClient(msgs), bot, router, store, now=day)) == 1
    chat_id, text = bot.sent[0]
    assert chat_id == ra.DEFAULT_GROUP_ID and "Sheets ID" in text and "Takroriy ish" in text
    # Same pattern next day: not re-posted, LLM not re-asked
    assert asyncio.run(ra.run_repetition_advisor(FakeClient(msgs), bot, router, store,
                                                 now=day + timedelta(days=1))) == 0
    assert router.calls == 1
    # Quiet hours: nothing happens
    assert asyncio.run(ra.run_repetition_advisor(FakeClient(msgs), bot, router,
                                                 ra.ProposalStore(tmp_path / "t.json"),
                                                 now=datetime(2026, 12, 1, 23, 30))) == 0


def test_not_worth_it_or_bad_json_is_not_posted(tmp_path, monkeypatch):
    monkeypatch.setattr(ra, "_staff_ids", lambda: set())
    msgs = [_tg(f"Salom qalaysiz yaxshimisiz bugun {i}", 30 * i, out=True) for i in range(4)]
    day = datetime(2026, 12, 1, 10, 30)
    for reply in ('{"task": "x", "worth_it": false}', "not json"):
        bot = FakeBot()
        n = asyncio.run(ra.run_repetition_advisor(FakeClient(msgs), bot, FakeRouter(reply),
                                                  ra.ProposalStore(tmp_path / f"{len(reply)}.json"), now=day))
        assert n == 0 and bot.sent == []


def test_disabled_flag(monkeypatch, tmp_path):
    monkeypatch.setenv("REPETITION_ADVISOR_ENABLED", "0")
    bot = FakeBot()
    assert asyncio.run(ra.run_repetition_advisor(FakeClient([]), bot, FakeRouter("{}"),
                                                 ra.ProposalStore(tmp_path / "s.json"),
                                                 now=datetime(2026, 12, 1, 10, 30))) == 0


@pytest.fixture(autouse=True)
def _isolated_observations(tmp_path, monkeypatch):
    from src.services.core.systematizer import observations

    monkeypatch.setattr(observations.ObservationStore.__init__, "__defaults__", (tmp_path / "obs.jsonl",))


def test_observation_store_roundtrip_and_validation(tmp_path):
    from src.services.core.systematizer.observations import ObservationStore

    store = ObservationStore(tmp_path / "o.jsonl")
    store.add("amina", "SOP qayerda", "Jamoa", role="team")
    store.add("mrjon", "Narx qancha", "telegram:42")
    with pytest.raises(ValueError):
        store.add("hacker", "x", "y")
    with pytest.raises(ValueError):
        store.add("amina", "x", "y", role="boss")
    rows = store.recent()
    assert [(r["source"], r["role"]) for r in rows] == [("amina", "team"), ("mrjon", "client")]


def test_observation_store_prunes_old_rows(tmp_path):
    from src.services.core.systematizer.observations import ObservationStore

    store = ObservationStore(tmp_path / "o.jsonl")
    store.add("amina", "eski savol bor edi", "J", date=datetime.now(timezone.utc) - timedelta(days=20))
    store.add("amina", "yangi savol bor", "J")
    assert len(store.recent()) == 1
    assert len((tmp_path / "o.jsonl").read_text().splitlines()) == 1


def test_advisor_merges_amina_and_mrjon_observations(tmp_path, monkeypatch):
    from src.services.core.systematizer.observations import ObservationStore

    monkeypatch.setattr(ra, "_staff_ids", lambda: set())
    obs = ObservationStore(tmp_path / "o.jsonl")
    now = datetime.now(timezone.utc)
    obs.add("amina", "Logotip fayllari qayerda saqlanadi", "Jamoa", "team", date=now - timedelta(days=2))
    obs.add("mrjon", "Logotip fayllari qayerda saqlanadi", "tg:1", "team", date=now - timedelta(days=1))
    oisha_msgs = [_tg("Logotip fayllari qayerda saqlanadi", 1, out=True)]
    router = FakeRouter('{"task": "Fayl joyi", "automation": "Drive havola bot", "missing": [], '
                        '"weekly_minutes": 20, "worth_it": true}')
    bot = FakeBot()
    n = asyncio.run(ra.run_repetition_advisor(FakeClient(oisha_msgs), bot, router,
                                              ra.ProposalStore(tmp_path / "s.json"), obs_store=obs,
                                              now=datetime(2026, 12, 1, 10, 30)))
    assert n == 1 and "Amina, Mr.Jon, Oisha" in bot.sent[0][1]


def test_observation_api_uses_token_identity(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.api.routes.observation_routes import router
    from src.services.core.systematizer.observations import ObservationStore

    monkeypatch.setenv("TASK_REGISTRY_TOKENS", "amina:tok-a,mrjon:tok-m")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    body = {"items": [{"text": "SOP qayerda", "chat": "Jamoa", "role": "team"}]}
    assert c.post("/api/observations", json=body).status_code == 401
    r = c.post("/api/observations", json=body, headers={"Authorization": "Bearer tok-a"})
    assert r.status_code == 200 and r.json()["bot"] == "amina"
    assert ObservationStore().recent()[0]["source"] == "amina"
    monkeypatch.delenv("TASK_REGISTRY_TOKENS")
    assert c.post("/api/observations", json=body, headers={"Authorization": "Bearer tok-a"}).status_code == 503
