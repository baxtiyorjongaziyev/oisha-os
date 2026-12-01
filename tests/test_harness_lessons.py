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
