"""Kunlik baza zaxirasi: toʻliq nusxa, qator soni, eski nusxalarni oʻchirish."""
import gzip
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts import db_backup


def make_source(path: Path, rows: int = 2500) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE leads (id INTEGER PRIMARY KEY, name TEXT, note TEXT)")
    conn.execute("CREATE TABLE kv (k TEXT PRIMARY KEY, v TEXT) WITHOUT ROWID")
    conn.execute("CREATE INDEX leads_name ON leads(name)")
    conn.executemany("INSERT INTO leads(name, note) VALUES (?, ?)",
                     [(f"Mijoz {i}", "x" * (i % 7)) for i in range(rows)])
    conn.executemany("INSERT INTO kv VALUES (?, ?)", [(f"k{i}", str(i)) for i in range(1203)])
    conn.commit()
    return conn


def restored(path: Path, tmp: Path) -> sqlite3.Connection:
    out = tmp / "restored.sqlite"
    with gzip.open(path, "rb") as fin, open(out, "wb") as fout:
        fout.write(fin.read())
    return sqlite3.connect(out)


def test_full_copy_matches_source(tmp_path):
    src = make_source(tmp_path / "src.db")
    final = db_backup.run(lambda: src, folder=tmp_path / "bak", clock=lambda: 1_765_000_000)
    assert final.name.startswith("oisha-db-") and final.suffix == ".gz"
    copy = restored(final, tmp_path)
    assert copy.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 2500
    assert copy.execute("SELECT COUNT(*) FROM kv").fetchone()[0] == 1203
    assert copy.execute("SELECT name FROM leads WHERE id = 1777").fetchone()[0] == "Mijoz 1776"
    assert copy.execute("SELECT name FROM sqlite_master WHERE name='leads_name'").fetchone()
    assert not list((tmp_path / "bak").glob(".*tmp"))


def test_keeps_only_last_copies(tmp_path, monkeypatch):
    monkeypatch.setenv("OISHA_DB_BACKUP_KEEP", "3")
    make_source(tmp_path / "src.db", rows=10).close()
    for day in range(6):
        db_backup.run(lambda: sqlite3.connect(tmp_path / "src.db"), folder=tmp_path / "bak", clock=lambda d=day: 1_765_000_000 + d * 86400)
    names = sorted(p.name for p in (tmp_path / "bak").glob("oisha-db-*.sqlite.gz"))
    assert len(names) == 3


def test_short_copy_fails_and_leaves_no_file(tmp_path, monkeypatch):
    src = make_source(tmp_path / "src.db", rows=50)
    monkeypatch.setattr(db_backup, "copy_table", lambda *a, **k: 1)
    with pytest.raises(RuntimeError):
        db_backup.run(lambda: src, folder=tmp_path / "bak", clock=lambda: 1_765_000_000)
    assert list((tmp_path / "bak").iterdir()) == []


def test_failure_sends_one_plain_message(monkeypatch):
    sent = []
    monkeypatch.setenv("BOT_TOKEN", "t")
    monkeypatch.setenv("OWNER_ID", "1")
    monkeypatch.setattr(db_backup, "run", lambda: (_ for _ in ()).throw(RuntimeError("serverda joy kam (1 GB dan kam)")))
    monkeypatch.setattr(db_backup.requests, "post", lambda url, json, timeout: sent.append(json["text"]))
    assert db_backup.main() == 1
    assert len(sent) == 1 and "zaxira nusxasi olinmadi" in sent[0] and "joy kam" in sent[0]
