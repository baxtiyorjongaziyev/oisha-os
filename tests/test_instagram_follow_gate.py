"""Obuna-darvoza: izoh -> DM -> «tayyor» -> obuna tekshiruvi -> havola -> lid."""
import asyncio

import pytest

from src.services.core import instagram_agent
from src.services.core.instagram import follow_gate, follow_gate_store as store, webhook_processor

REEL = "https://www.instagram.com/reel/DgYJeqgtWXb/"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("OISHA_IG_FLOW_DB_PATH", str(tmp_path / "flows.db"))
    sent, notes, leads = [], [], []
    follows = {"value": False}
    monkeypatch.setattr(follow_gate, "_post", lambda r, m, t, tag: sent.append((r, m)) or True)
    monkeypatch.setattr(follow_gate, "is_following", lambda u, t: follows["value"])
    monkeypatch.setattr(instagram_agent, "reply_to_comment", lambda c, t, tok: notes.append(("ack", t)) or True)
    monkeypatch.setattr(instagram_agent, "notify_crm", lambda *a: notes.append(a))

    async def fake_sync(name, phone, lead_name, details, source="", ig_user_id=""):
        leads.append({"phone": phone, "source": source, "details": details})
        return 77

    from src.services.core.instagram import lead_qualifier
    monkeypatch.setattr(lead_qualifier, "sync_lead_to_amocrm", fake_sync)
    flow = store.save_flow({"keywords": "nom, NOM tekshir", "video_code": "SJ-05",
                            "material_url": "https://jonbranding.uz/qollanma", "lead_enabled": True,
                            "lead_niches": "Kiyim, Kafe"})
    return {"sent": sent, "notes": notes, "leads": leads, "follows": follows, "flow": flow}


def run(coro):
    return asyncio.run(coro)


def comment(text="NOM", cid="c1", user="u1"):
    return follow_gate.try_comment(REEL, comment_id=cid, comment_text=text, commenter_id=user,
                                   commenter_name="ali", access_token="tok")


def test_clean_flow_validates():
    with pytest.raises(ValueError):
        store.clean_flow({"keywords": "", "material_url": "https://x"})
    with pytest.raises(ValueError):
        store.clean_flow({"keywords": "nom", "material_url": "http://x"})
    flow = store.clean_flow({"keywords": "Nom,  nom ,BRAND", "material_url": "https://x"})
    assert flow["keywords"] == ["nom", "brand"] and flow["name"] == "NOM"


def test_keyword_matching(env):
    flow = env["flow"]
    assert follow_gate.keyword_matches(flow, "Nom!")
    assert follow_gate.keyword_matches(flow, "nom Luna")
    assert not follow_gate.keyword_matches(flow, "nomer qancha")


def test_comment_sends_one_private_reply(env):
    assert run(comment()) == "sent"
    assert run(comment()) == "held"  # Meta qayta yuborsa ham ikkinchi DM yoʻq
    assert env["sent"] == [({"comment_id": "c1"}, {"text": store.DEFAULT_TEXTS["dm_text"]})]
    assert store.get_session("u1")["state"] == "await_reply"
    assert run(comment("salom", cid="c2")) is None


def test_reel_specific_flow_wins(env):
    specific = store.save_flow({"keywords": "nom", "reel_shortcode": "DgYJeqgtWXb",
                                "material_url": "https://x.uz/a"})
    assert follow_gate.match_flow(REEL, "nom")["id"] == specific["id"]
    assert follow_gate.match_flow("https://www.instagram.com/reel/Other123/", "nom")["id"] == env["flow"]["id"]


def test_not_following_then_button_then_link(env):
    run(comment())
    env["sent"].clear()
    assert run(follow_gate.handle_message("u1", "tayyor", "tok"))
    card = env["sent"][-1][1]["attachment"]["payload"]["elements"][0]
    assert card["buttons"][0]["payload"] == f"FG1:CHECK:{env['flow']['id']}"
    env["follows"]["value"] = True
    assert run(follow_gate.handle_postback("u1", card["buttons"][0]["payload"], "tok"))
    texts = [m.get("text", "") for _, m in env["sent"]]
    assert any("https://jonbranding.uz/qollanma" in t for t in texts)
    assert store.get_session("u1")["state"] == "done"
    assert not run(follow_gate.handle_message("u1", "rahmat", "tok"))  # endi oddiy AI


def test_follow_check_error_does_not_send_link(env, monkeypatch):
    run(comment())
    monkeypatch.setattr(follow_gate, "is_following", lambda u, t: None)
    run(follow_gate.handle_message("u1", "tayyor", "tok"))
    assert not any("qollanma" in str(m) for _, m in env["sent"])


def test_lead_flow_to_amocrm(env):
    env["follows"]["value"] = True
    run(comment())
    run(follow_gate.handle_message("u1", "tayyor", "tok"))
    fid = env["flow"]["id"]
    run(follow_gate.handle_postback("u1", f"FG1:LEAD:{fid}", "tok"))
    run(follow_gate.handle_message("u1", "LUNA", "tok"))
    assert env["sent"][-1][1]["quick_replies"][0]["title"] == "Kiyim"
    run(follow_gate.handle_message("u1", "Kiyim", "tok"))
    run(follow_gate.handle_message("u1", "bilmadim", "tok"))
    assert store.get_session("u1")["state"] == "lead_phone"
    run(follow_gate.handle_message("u1", "+998 90 123-45-67", "tok"))
    assert env["leads"] == [{"phone": "+998901234567", "source": "Instagram SJ-05",
                             "details": env["leads"][0]["details"]}]
    assert "Brend nomi: LUNA" in env["leads"][0]["details"] and "Soha: Kiyim" in env["leads"][0]["details"]
    assert store.get_session("u1")["state"] == "lead_done"


def test_foreign_postback_ignored(env):
    assert not run(follow_gate.handle_postback("u1", "OTHER:1", "tok"))


def test_webhook_extracts_postbacks():
    entry = {"messaging": [{"sender": {"id": "u1"}, "postback": {"title": "Obuna boʻldim", "payload": "FG1:CHECK:1"}},
                           {"sender": {"id": "u2"}, "message": {"text": "salom"}}]}
    assert webhook_processor._iter_postbacks(entry) == [("u1", "FG1:CHECK:1")]


def test_session_expires(env):
    run(comment())
    created = store.get_session("u1")["created_at"]
    assert store.get_session("u1", now=created + store.SESSION_TTL_SEC + 1) is None
