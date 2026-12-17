"""Synthetic recipients only."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scripts.jb_sms import block, database, dispatch, prepare

CSV = """telefon,ism,guruh,rozilik
000000001,A,X,ha
+998000000001,A,Y,ha
000000002,B,X,ha
000000002,B,Y,yoq
000000003,C,Y,ha
"""


def test_preview():
    db = database(":memory:")
    jobs, skipped = prepare(db, CSV, "Hi {ism}", "X")
    assert skipped == 4 and jobs[0][2] == "Hi A"
    block(db, "000000001")
    assert not prepare(db, CSV, "Hi", "X")[0]
    with pytest.raises(ValueError):
        prepare(db, CSV, "{bad}", "")


@pytest.mark.parametrize("timeout", [True, False])
def test_claim_once(timeout):
    db = database(":memory:")
    jobs, _ = prepare(db, CSV, "Hi", "X")
    send = AsyncMock(
        return_value=SimpleNamespace(ok=True, status_code=202, message_id="test")
    )
    if timeout:
        send.side_effect = TimeoutError()
    client = SimpleNamespace(
        config=SimpleNamespace(is_ready=True, base_url="https://test.invalid"),
        send_sms=send,
    )
    for _ in range(2):
        asyncio.run(dispatch(db, client, jobs, lambda: False, lambda: None))
    assert send.await_count == 1
    assert db.execute("SELECT status FROM attempts").fetchone()[0] == (
        "unknown" if timeout else "accepted"
    )
    assert not prepare(db, CSV, "Hi", "X")[0]
