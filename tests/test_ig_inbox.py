import asyncio

import httpx

from deploy.ig_inbox import receiver as inbox


def test_signed_queue_restart_and_duplicate(monkeypatch, tmp_path):
    monkeypatch.setattr(inbox, "DB", str(tmp_path / "queue.db"))
    inbox.init()
    raw = b'{"entry":[]}'
    inbox.enqueue(raw, "synthetic")
    inbox.init()
    inbox.enqueue(raw, "synthetic")
    replies = iter([503, 200])

    def send(request):
        assert request.content == raw
        return httpx.Response(next(replies), json={"status": "ok"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
            assert await inbox.drain(client) == 5
            assert await inbox.drain(client) == 0
            inbox.enqueue(raw, "synthetic")
            assert await inbox.drain(client) == 1

    asyncio.run(run())
    assert inbox.query("SELECT state,body,sig FROM inbox") == ("acked", None, None)


def test_uncertain_send_not_replayed(monkeypatch, tmp_path):
    monkeypatch.setattr(inbox, "DB", str(tmp_path / "queue.db"))
    inbox.init()
    inbox.enqueue(b'{"entry":[]}', "synthetic")
    inbox.query("UPDATE inbox SET state='sending'")
    inbox.init()
    assert inbox.query("SELECT state FROM inbox") == ("uncertain",)
