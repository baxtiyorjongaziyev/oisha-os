import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "lessons", Path(__file__).resolve().parent.parent / "src" / "services" / "core" / "lessons_ledger.py"
)
lessons = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lessons)


def test_lesson_adopted_only_after_second_distinct_evidence():
    items = []
    first = lessons.add(items, "crm", "Never bulk-delete leads without approval", "PR#1")
    assert first["status"] == "proposed"
    lessons.add(items, "CRM", "never bulk-delete leads  without approval", "PR#1")
    assert items[0]["status"] == "proposed" and len(items) == 1
    lessons.add(items, "crm", "Never bulk-delete leads without approval", "CI run 42")
    assert items[0]["status"] == "adopted"
    assert "PR#1" in lessons.render(items)


def test_rejects_missing_evidence_and_secrets():
    with pytest.raises(ValueError):
        lessons.add([], "crm", "rule", " ")
    with pytest.raises(ValueError):
        lessons.add([], "ai", "use key AIzaSyA1234567890abcdefghijk", "PR#2")


def test_ledger_roundtrip(tmp_path):
    items = []
    lessons.add(items, "telegram", "Use dedicated MCP session", "PR#3")
    path = tmp_path / "l.jsonl"
    lessons.save(items, path)
    assert lessons.load(path) == items


def test_brain_adopts_lesson_only_on_new_occurrence(tmp_path):
    from src.services.core import lessons_ledger
    from src.services.core.agent_brain import OishaBrain

    brain = OishaBrain()
    brain.lessons_path = tmp_path / "lessons.jsonl"
    diag = {"affected_component": "amocrm_sync", "proposed_fix": "Retry on 429 with backoff"}
    f1 = [{"action_type": "crm_sync", "created_at": "2026-12-01T10:00"}]

    assert brain._record_lesson(f1, dict(diag))["status"] == "proposed"
    # Same failures re-read next cycle: not new evidence
    assert brain._record_lesson(f1, dict(diag))["status"] == "proposed"
    f2 = f1 + [{"action_type": "crm_sync", "created_at": "2026-12-01T16:00"}]
    res = brain._record_lesson(f2, dict(diag))
    assert res["status"] == "adopted" and res["newly_adopted"] is True
    assert brain._record_lesson(f2, dict(diag))["newly_adopted"] is False
    assert lessons_ledger.adopted_rules(brain.lessons_path) == ["Retry on 429 with backoff"]
    assert "Retry on 429" in brain._lessons_block()


def test_brain_skips_llm_failure_diagnosis(tmp_path):
    from src.services.core.agent_brain import OishaBrain

    brain = OishaBrain()
    brain.lessons_path = tmp_path / "lessons.jsonl"
    out = brain._record_lesson([{"action_type": "x", "created_at": "t"}],
                               {"diagnosis": "Gemini call failed: quota"})
    assert out is None and not brain.lessons_path.exists()


def test_record_tracks_sources_and_cross_bot_adoption(tmp_path):
    from src.services.core import lessons_ledger as ledger

    path = tmp_path / "l.jsonl"
    a = ledger.record("shared", "Logo fayllarini Drive papkaga qoy", "amina:retro-1", source="amina", path=path)
    assert a["status"] == "proposed" and not a["newly_adopted"]
    b = ledger.record("shared", "Logo fayllarini Drive papkaga qoy", "mrjon:chat-7", source="mrjon", path=path)
    assert b["status"] == "adopted" and b["newly_adopted"] and b["sources"] == ["amina", "mrjon"]


def test_prompt_block_scopes(tmp_path):
    from src.services.core import lessons_ledger as ledger

    path = tmp_path / "l.jsonl"
    for ev in ("e1", "e2"):
        ledger.record("shared", "Narxni faqat Ownerdan keyin ayt", ev, path=path)
        ledger.record("amocrm_sync", "Retry on 429 with backoff", ev, path=path)
        ledger.record("amina", "Juma retro 16:00 da", ev, path=path)
    mrjon = ledger.prompt_block("mrjon", path)
    assert "Narxni faqat" in mrjon and "Retry on 429" not in mrjon and "retro" not in mrjon
    assert "retro" in ledger.prompt_block("amina", path)
    assert ledger.prompt_block("mrjon", tmp_path / "none.jsonl") == ""


def test_lessons_api_scope_and_identity(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.api.routes.lessons_routes import router
    from src.services.core import lessons_ledger as ledger

    monkeypatch.setattr(ledger, "RUNTIME_LEDGER", tmp_path / "l.jsonl")
    monkeypatch.setenv("TASK_REGISTRY_TOKENS", "amina:ta,mrjon:tm")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    A, M = {"Authorization": "Bearer ta"}, {"Authorization": "Bearer tm"}
    body = {"rule": "Brief formani har doim yubor", "evidence": "chat 1"}
    assert c.post("/api/lessons", json=body).status_code == 401
    assert c.post("/api/lessons", json=body, headers=A).json()["status"] == "proposed"
    r = c.post("/api/lessons", json={**body, "evidence": "chat 2"}, headers=M).json()
    assert r["status"] == "adopted" and r["sources"] == ["amina", "mrjon"]
    c.post("/api/lessons", json={"rule": "Faqat Amina uchun qoida", "evidence": "retro-1", "scope": "self"}, headers=A)
    c.post("/api/lessons", json={"rule": "Faqat Amina uchun qoida", "evidence": "retro-2", "scope": "self"}, headers=A)
    assert c.get("/api/lessons", headers=M).json()["rules"] == ["Brief formani har doim yubor"]
    assert "Faqat Amina uchun qoida" in c.get("/api/lessons", headers=A).json()["rules"]


def test_mrjon_prompt_includes_shared_lessons(tmp_path, monkeypatch):
    from src import openclaw_bridge
    from src.services.core import lessons_ledger as ledger

    path = tmp_path / "l.jsonl"
    for ev in ("e1", "e2"):
        ledger.record("shared", "Narxni faqat Ownerdan keyin ayt", ev, path=path)
    monkeypatch.setattr(ledger, "RUNTIME_LEDGER", path)
    assert "Narxni faqat" in ledger.prompt_block("mrjon")
    soul = tmp_path / "SOUL.md"
    soul.write_text("Sen Mr.Jonsan.", encoding="utf-8")
    monkeypatch.setattr(openclaw_bridge, "_MRJON_SOUL_PATH", soul)
    assert openclaw_bridge.load_mrjon_system_instruction() == "Sen Mr.Jonsan."


def test_keyed_rule_change_resets_confirmation(tmp_path):
    from src.services.core import lessons_ledger as ledger

    path = tmp_path / "l.jsonl"
    ledger.record("crm", "Retry on 429", "f@1", key="k1", path=path)
    assert ledger.record("crm", "Retry on 429", "f@2", key="k1", path=path)["status"] == "adopted"
    changed = ledger.record("crm", "Switch to batch API", "f@2", key="k1", path=path)
    assert changed["status"] == "proposed" and changed["evidence"] == ["f@2"]
    assert ledger.adopted_rules(path) == []


def test_same_evidence_from_two_bots_counts_once(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.api.routes.lessons_routes import router
    from src.services.core import lessons_ledger as ledger

    monkeypatch.setattr(ledger, "RUNTIME_LEDGER", tmp_path / "l.jsonl")
    monkeypatch.setenv("TASK_REGISTRY_TOKENS", "amina:ta,mrjon:tm")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    body = {"rule": "Brief formani har doim yubor", "evidence": "PR#123"}
    c.post("/api/lessons", json=body, headers={"Authorization": "Bearer ta"})
    r = c.post("/api/lessons", json=body, headers={"Authorization": "Bearer tm"}).json()
    assert r["status"] == "proposed" and r["sources"] == ["amina", "mrjon"]


@pytest.mark.parametrize("secret", [
    "sk-proj-" + "a" * 48, "sk-ant-api03-" + "b" * 48, "gsk_" + "c" * 40, "xoxb-1234567890-abcdef",
])
def test_rejects_hyphenated_provider_keys(secret):
    with pytest.raises(ValueError):
        lessons.add([], "ai", f"use {secret}", "PR#9")


def test_mrjon_lessons_swap_in_place_keeps_agent_state(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from src import openclaw_bridge
    from src.services.core import lessons_ledger as ledger

    monkeypatch.setattr(ledger, "RUNTIME_LEDGER", tmp_path / "l.jsonl")
    monkeypatch.setattr(openclaw_bridge, "_mrjon_lessons_block", "")
    agent = SimpleNamespace(system_prompt="SOUL\\n\\nSuffix", memories={42: ["suhbat"]})
    mgr = SimpleNamespace(agents={"sales": agent})
    openclaw_bridge._sync_mrjon_lessons(mgr)
    assert agent.system_prompt == "SOUL\\n\\nSuffix"
    for ev in ("e1", "e2"):
        ledger.record("shared", "Narxni faqat Ownerdan keyin ayt", ev)
    openclaw_bridge._sync_mrjon_lessons(mgr)
    assert agent.system_prompt.startswith("SOUL\\n\\nSuffix") and "Narxni faqat" in agent.system_prompt
    ledger.record("amocrm_sync", "Retry on 429 with backoff", "e1")  # not visible to Mr.Jon
    before = agent.system_prompt
    openclaw_bridge._sync_mrjon_lessons(mgr)
    assert agent.system_prompt == before and agent.memories == {42: ["suhbat"]}
    for ev in ("e1", "e2"):
        ledger.record("shared", "Brief formani yubor", ev)
    openclaw_bridge._sync_mrjon_lessons(mgr)
    assert agent.system_prompt.count("Tasdiqlangan saboqlar") == 1 and "Brief formani" in agent.system_prompt
