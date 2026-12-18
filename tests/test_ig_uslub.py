import asyncio
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from src.services.core.instagram import follow_gate, uslub


def test_keyword():
    for text in ("USLUB", " uslub! ", "Услуб", "UsLuB 🔥"):
        assert follow_gate.any_keyword(text)
    for text in ("uslubim", "uslub kerak emas", "@uslub", "#uslub", "firma uslubi", ""):
        assert not uslub.matches(text)
    assert len(uslub.CHECKLIST) < 640
    assert all(f"{i}. " in uslub.CHECKLIST for i in range(1, 6))


@pytest.mark.asyncio
async def test_direct_only_once(tmp_path, monkeypatch):
    monkeypatch.setenv("OISHA_IG_FLOW_DB_PATH", str(tmp_path / "test.db"))
    post = Mock(return_value=True)
    monkeypatch.setattr(follow_gate, "_post", post)
    monkeypatch.setattr(uslub, "START", datetime(2020, 1, 1, tzinfo=timezone.utc))

    def run(cid, ts=None):
        return follow_gate.try_comment(
            "https://www.instagram.com/reel/example/", comment_id=cid, comment_text="USLUB",
            commenter_id="123", commenter_name="example", access_token="test", timestamp=ts,
        )

    assert await run("0", "2019-12-10T01:01:01+0000") == "held"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
    response = Mock(ok=True)
    response.json.return_value = {}
    monkeypatch.setattr(uslub.requests, "get", Mock(return_value=response))
    assert await run("0") == "held"
    post.assert_not_called()
    post.return_value = False
    for _ in range(3):
        assert await run("0", now) == "failed"
    assert await run("0", now) == "held"
    post.reset_mock()
    post.return_value = True
    assert uslub.store.claim_comment("uslub:v1:123", 0)
    uslub.store.finish_comment("uslub:v1:123", False)
    response.json.return_value = {"timestamp": now}
    assert await run("1") == "sent"
    assert await asyncio.gather(run("1", now), run("2", now)) == ["held", "held"]
    post.assert_called_once_with({"comment_id": "1"}, {"text": uslub.CHECKLIST}, "test", "uslub")
    assert follow_gate.store.get_session("123") is None
