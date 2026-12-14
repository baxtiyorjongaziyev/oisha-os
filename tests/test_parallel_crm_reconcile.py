"""Farq hisoboti: faqat sintetik maʼlumot, jonli amoCRM chaqiruvi yoʻq."""
import asyncio
import sqlite3

import pytest

from src.services.core.crm.parallel import reconcile
from src.services.core.crm.parallel.store import Store


class SQLitePool:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row

    async def execute(self, query, params=None):
        result = self.conn.execute(query, params or [])
        return [dict(row) for row in result.fetchall()] if result.description else []

    async def commit(self):
        self.conn.commit()


class FakeRemote:
    def __init__(self, pages, fail=None, account_id=42):
        self.pages, self.fail, self.calls = pages, fail, []
        self.account_id = account_id

    async def account(self):
        return {"id": self.account_id}

    async def page(self, kind, page, start, end):
        self.calls.append((kind, page, start))
        if kind == self.fail:
            raise RuntimeError("synthetic network failure")
        return self.pages.get((kind, page), ([], False))


@pytest.fixture
def store():
    pool = SQLitePool()
    result = Store(pool)
    asyncio.run(result.init())
    yield result
    pool.conn.close()


def item(entity_id, updated=100):
    return {"id": entity_id, "name": "SYNTHETIC", "updated_at": updated}


@pytest.mark.asyncio
async def test_no_gap_when_mirror_matches(store):
    for i in (1, 2, 3):
        await store.upsert("leads", item(i), 1)
    remote = FakeRemote({("leads", 1): ([item(1), item(2)], True),
                         ("leads", 2): ([item(3)], False)})
    report = await reconcile.reconcile(store, remote, kinds=["leads"])
    row = report["kinds"]["leads"]
    assert (row["source"], row["mirror"], row["missing"], row["stale"], row["extra"]) == (3, 3, 0, 0, 0)
    assert row["complete"] and report["ok"]
    assert all(call[2] == 0 for call in remote.calls)  # always a full scan


@pytest.mark.asyncio
async def test_detects_missing_stale_and_extra(store):
    await store.upsert("leads", item(1, 100), 1)
    await store.upsert("leads", item(2, 50), 1)
    await store.upsert("leads", item(9), 1)
    remote = FakeRemote({("leads", 1): ([item(1), item(2, 60), item(3)], False)})
    row = (await reconcile.reconcile(store, remote, kinds=["leads"]))["kinds"]["leads"]
    assert row["missing_ids"] == [3]
    assert row["stale_ids"] == [2]
    assert row["extra_ids"] == [9]


@pytest.mark.asyncio
async def test_incomplete_scan_is_never_ok(store):
    remote = FakeRemote({("leads", 1): ([item(1)], True)})
    report = await reconcile.reconcile(store, remote, kinds=["leads"], max_pages=1)
    assert report["kinds"]["leads"]["complete"] is False
    assert report["ok"] is False
    empty_next = FakeRemote({("leads", 1): ([], True)})
    report = await reconcile.reconcile(store, empty_next, kinds=["leads"])
    assert report["ok"] is False


@pytest.mark.asyncio
async def test_remote_error_reported_not_raised(store):
    report = await reconcile.reconcile(store, FakeRemote({}, fail="users"), kinds=["users"])
    assert report["kinds"]["users"]["error"] == "RuntimeError"
    assert report["ok"] is False
    assert "oʻqib boʻlmadi" in reconcile.format_uz(report)


@pytest.mark.asyncio
async def test_reconcile_does_not_write(store):
    await store.upsert("leads", item(1), 1)
    await store.set_meta("account", {"id": 42})
    conn = store.pool.conn
    before = list(conn.iterdump())
    changes = conn.total_changes
    await reconcile.reconcile(store, FakeRemote({("leads", 1): ([item(1, 200), item(2)], False)}),
                              kinds=["leads"])
    assert conn.total_changes == changes
    assert list(conn.iterdump()) == before


@pytest.mark.asyncio
async def test_malformed_rows_are_not_silently_skipped(store):
    for bad in ("x", {"name": "no id"}, {"id": True}):
        remote = FakeRemote({("leads", 1): ([item(1), bad], False)})
        report = await reconcile.reconcile(store, remote, kinds=["leads"])
        assert report["kinds"]["leads"]["error"] == "IncompleteScan"
        assert report["ok"] is False


@pytest.mark.asyncio
async def test_untimestamped_kinds_compare_content(store):
    await store.upsert("users", {"id": 5, "name": "SYNTHETIC old"}, 1)
    remote = FakeRemote({("users", 1): ([{"id": 5, "name": "SYNTHETIC new"}], False)})
    row = (await reconcile.reconcile(store, remote, kinds=["users"]))["kinds"]["users"]
    assert row["stale_ids"] == [5]
    same = FakeRemote({("users", 1): ([{"id": 5, "name": "SYNTHETIC old"}], False)})
    assert (await reconcile.reconcile(store, same, kinds=["users"]))["ok"] is True


@pytest.mark.asyncio
async def test_other_account_is_not_compared(store):
    await store.set_meta("account", {"id": 42})
    remote = FakeRemote({("leads", 1): ([], False)}, account_id=99)
    report = await reconcile.reconcile(store, remote, kinds=["leads"])
    assert report["ok"] is False and report["error"] == "account_mismatch"
    assert remote.calls == []
    assert "boshqa amoCRM hisobidan" in reconcile.format_uz(report)


@pytest.mark.asyncio
async def test_empty_or_unknown_kinds_rejected(store):
    for kinds in ([], ["leads", "companies"], [" leads"]):
        with pytest.raises(ValueError):
            await reconcile.reconcile(store, FakeRemote({}), kinds=kinds)


def test_format_uz_summary():
    report = {"ok": True, "last_sync": None, "kinds": {"leads": {
        "source": 2, "mirror": 2, "missing": 0, "stale": 0, "extra": 0, "complete": True}}}
    text = reconcile.format_uz(report)
    assert "Bitimlar: amoCRM 2, Oisha 2" in text
    assert text.splitlines()[-1] == "Natija: farq yoʻq ✅"
    assert "hali bir marta ham" in text


@pytest.mark.asyncio
async def test_api_lifespan_starts_and_stops_parallel_worker(monkeypatch):
    """Nusxa ishchisi API bilan birga ishga tushadi va toʻxtaydi."""
    from src.services.core.crm.parallel import runtime

    started, stopped = asyncio.Event(), asyncio.Event()

    async def fake_worker():
        started.set()
        try:
            await asyncio.sleep(3600)
        finally:
            stopped.set()

    monkeypatch.setattr(runtime, "worker", fake_worker)
    async with runtime.lifespan(None):
        await asyncio.wait_for(started.wait(), 1)
    assert stopped.is_set()


def test_api_lifespan_wires_parallel_worker():
    from pathlib import Path

    source = Path("src/services/api_server/core.py").read_text(encoding="utf-8")
    body = source.split("async def lifespan(app: FastAPI):", 1)[1]
    assert "async with parallel_crm.lifespan(app):" in body
