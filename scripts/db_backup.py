"""Har kecha Oisha bazasining (Turso) alohida nusxasi serverga.

Turso bepul tarifi faqat 24 soatlik tiklash beradi va baza oʻchirilsa uni
qaytarmaydi. Bu skript bazadagi har bir jadvalni oddiy SQLite faylga
koʻchiradi, qator sonini solishtiradi, ``.sqlite.gz`` qilib siqadi va oxirgi
``OISHA_DB_BACKUP_KEEP`` (standart 14) nusxani saqlaydi.

Faqat oʻqiydi: Turso bazasiga hech narsa yozilmaydi.
Muvaffaqiyatda jim; xato boʻlsa egasiga bitta Telegram xabari.

Muhit: TURSO_DATABASE_URL, TURSO_AUTH_TOKEN, OISHA_DB_BACKUP_DIR,
BOT_TOKEN va CRM_MIRROR_REPORT_CHAT_ID yoki OWNER_ID.
"""
from __future__ import annotations

import gzip
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

import requests

BATCH = 1000
SKIP_PREFIXES = ("sqlite_", "libsql_", "_litestream")
DEFAULT_DIR = "/home/deploy/oisha-backups/db"
MIN_FREE_BYTES = 1024 ** 3


def keep_count() -> int:
    try:
        return max(3, min(int(os.environ.get("OISHA_DB_BACKUP_KEEP", "14")), 60))
    except ValueError:
        return 14


def _rows(conn, sql, params=()):
    cur = conn.execute(sql, params)
    return list(cur.fetchall())


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def schema(src) -> tuple[list[tuple[str, str]], list[str]]:
    """Jadvallar (nom, CREATE) va qolgan obyektlar (index, view, trigger)."""
    tables, others = [], []
    for kind, name, sql in _rows(src, "SELECT type, name, sql FROM sqlite_master "
                                      "WHERE sql IS NOT NULL ORDER BY type='table' DESC, name"):
        if name.startswith(SKIP_PREFIXES):
            continue
        if kind == "table":
            tables.append((name, sql))
        else:
            others.append(sql)
    return tables, others


def copy_table(src, dst, name: str, create_sql: str = "") -> int:
    """Copies one table in batches. Rowid tables page by rowid, so rows added
    while the copy runs neither shift pages nor get read twice."""
    q = _quote(name)
    cols = [row[1] for row in _rows(src, f"PRAGMA table_info({q})")]
    marks = ",".join("?" * len(cols))
    col_list = ",".join(_quote(c) for c in cols)
    insert = f"INSERT INTO {q} ({col_list}) VALUES ({marks})"
    copied = 0
    if "WITHOUT ROWID" not in create_sql.upper():
        last = None
        while True:
            if last is None:
                batch = _rows(src, f"SELECT rowid, {col_list} FROM {q} ORDER BY rowid LIMIT ?", (BATCH,))
            else:
                batch = _rows(src, f"SELECT rowid, {col_list} FROM {q} WHERE rowid > ? "
                                   "ORDER BY rowid LIMIT ?", (last, BATCH))
            if not batch:
                return copied
            dst.executemany(insert, [tuple(r)[1:] for r in batch])
            copied += len(batch)
            last = batch[-1][0]
            if len(batch) < BATCH:
                return copied
    offset = 0
    while True:
        batch = _rows(src, f"SELECT {col_list} FROM {q} LIMIT ? OFFSET ?", (BATCH, offset))
        if not batch:
            return copied
        dst.executemany(insert, [tuple(r) for r in batch])
        copied += len(batch)
        offset += len(batch)
        if len(batch) < BATCH:
            return copied


def dump(src, target: Path) -> dict[str, int]:
    """Butun bazani ``target`` SQLite faylga koʻchiradi va qator sonini tekshiradi."""
    tables, others = schema(src)
    if not tables:
        raise RuntimeError("bazada jadval topilmadi")
    counts: dict[str, int] = {}
    dst = sqlite3.connect(target)
    try:
        for name, sql in tables:
            dst.execute(sql)
            expected = _rows(src, f"SELECT COUNT(*) FROM {_quote(name)}")[0][0]
            copied = copy_table(src, dst, name, sql)
            if copied < expected:
                raise RuntimeError(f"{name}: {copied} ta koʻchdi, bazada {expected} ta")
            counts[name] = copied
        for sql in others:
            try:
                dst.execute(sql)
            except sqlite3.Error:
                pass  # index/view qayta yaratilmasa ham maʼlumot butun
        dst.commit()
        check = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise RuntimeError("nusxa fayli butun emas")
    finally:
        dst.close()
    return counts


def compress(raw: Path, final: Path) -> None:
    tmp = final.with_suffix(final.suffix + ".part")
    with open(raw, "rb") as fin, gzip.open(tmp, "wb", compresslevel=6) as fout:
        shutil.copyfileobj(fin, fout, 1024 * 1024)
    os.replace(tmp, final)


def prune(folder: Path, keep: int) -> list[Path]:
    files = sorted(folder.glob("oisha-db-*.sqlite.gz"))
    old = files[:-keep] if len(files) > keep else []
    for path in old:
        path.unlink()
    return old


def connect():
    import libsql  # type: ignore[import]

    from src.db_helpers import normalize_turso_url

    url = normalize_turso_url(os.environ["TURSO_DATABASE_URL"].strip())
    token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    return libsql.connect(url, auth_token=token) if token else libsql.connect(url)


def run(connect_fn=connect, folder: Path | None = None, clock=time.time) -> Path:
    folder = folder or Path(os.environ.get("OISHA_DB_BACKUP_DIR", DEFAULT_DIR))
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < MIN_FREE_BYTES:
        raise RuntimeError("serverda joy kam (1 GB dan kam)")
    day = time.strftime("%Y-%m-%d", time.gmtime(clock() + 5 * 3600))
    final = folder / f"oisha-db-{day}.sqlite.gz"
    raw = folder / f".oisha-db-{day}.sqlite.tmp"
    raw.unlink(missing_ok=True)
    src = connect_fn()
    try:
        dump(src, raw)
        compress(raw, final)
    finally:
        raw.unlink(missing_ok=True)
        close = getattr(src, "close", None)
        if close:
            close()
    prune(folder, keep_count())
    return final


def notify_failure(reason: str) -> None:
    token = os.environ.get("BOT_TOKEN")
    chat = os.environ.get("CRM_MIRROR_REPORT_CHAT_ID") or os.environ.get("OWNER_ID")
    if not token or not chat:
        return
    text = ("⚠️ Oisha bazasining kechagi zaxira nusxasi olinmadi\n"
            f"Sabab: {reason}\n"
            "Baza oʻzi ishlayapti, faqat bugungi nusxa yoʻq. Ertaga yana urinadi.")
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      json={"chat_id": chat, "text": text}, timeout=30)
    except requests.RequestException:
        pass


def main() -> int:
    try:
        path = run()
    except Exception as exc:  # noqa: BLE001 - one plain alert for any failure
        reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        print(f"DB backup failed: {reason}", file=sys.stderr)
        notify_failure(reason)
        return 1
    print(f"DB backup ok: {path.name} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    raise SystemExit(main())
