import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "lessons", Path(__file__).resolve().parent.parent / "scripts" / "harness" / "lessons.py"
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
