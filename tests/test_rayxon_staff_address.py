import asyncio
from datetime import datetime

import pytest

from src.services.core.staff_address import normalize_staff_address


@pytest.mark.parametrize("name", ["Rayxon" + "jon", "RAYHON" + "JON", "\u0420\u0430\u0439\u0445\u043e\u043d" + "\u0436\u043e\u043d"])
def test_staff_nickname_becomes_rayxon(name):
    assert normalize_staff_address(f"Salom, {name}!") == "Salom, Rayxon!"


def test_handles_and_other_names_are_unchanged():
    text = "Rayxona, Dilbarjon, @Rayxon" + "jon @RayxonJonbranding"
    assert normalize_staff_address(text) == text


def test_checkin_drops_model_generated_wrong_greeting():
    from src.services.core.checkin_composer import compose_checkin

    alias = "Rayxon" + "jon"

    async def generate(prompt, **kwargs):
        assert "Menejer: Rayxon." in prompt
        return f"{alias}, Bugun qaysi mijoz bilan gaplashdingiz?"

    assert asyncio.run(compose_checkin(alias, datetime(2026, 12, 17, 12), None,
                                      context={}, generate=generate)) == "Bugun qaysi mijoz bilan gaplashdingiz?"


def test_sales_coach_normalizes_model_and_fallback():
    from src.services.core.sales_coach_reply import coach_reply

    alias = "Rayxon" + "jon"

    async def generate(prompt, **kwargs):
        return f"{alias}, mijozga qulay vaqtni so'rab ko'ring."

    async def missing(*args, **kwargs):
        return ""

    assert asyncio.run(coach_reply(alias, "Xabar", "Salom", generate=generate)).startswith("Rayxon,")
    assert asyncio.run(coach_reply(alias, "Xabar", "Salom", generate=missing)).startswith("Rahmat, Rayxon!")


def test_wrong_name_not_hardcoded_in_message_sources():
    from pathlib import Path
    import re

    root = Path(__file__).resolve().parents[1]
    wrong = re.compile(r"(?<![\w@/])ray[xh]on" + r"jon(?![\w@/])", re.I)
    hits = [
        str(path.relative_to(root))
        for base in ("src", "deploy")
        for path in (root / base).rglob("*")
        if path.suffix in {".py", ".md", ".txt", ".json", ".js", ".html"} and path.is_file()
        and wrong.search(path.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert hits == []
