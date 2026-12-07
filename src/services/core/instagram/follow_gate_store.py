"""Obuna-darvoza oqimlari (izoh -> DM -> obuna -> havola) va mijoz holati — lokal SQLite.

Sozlamalar admin sahifasidan (`/api/chat/instagram-oqimlar`) kodsiz oʻzgaradi.
`chat_manager.store` kabi alohida fayl: Turso uzilsa ham ishlaydi. Funksiyalar
sinxron; async koddan `asyncio.to_thread` orqali chaqiriladi. Yoʻl
`OISHA_IG_FLOW_DB_PATH` bilan almashtiriladi (testlar uchun).
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sqlite3
import time
from typing import Any, Dict, List, Optional

SESSION_TTL_SEC = 7 * 86400  # Private Reply 7 kun ichida yuboriladi
_SHORTCODE = re.compile(r"^[\w-]{5,40}$")
_LIMITS = {"name": 80, "video_code": 40, "reel_shortcode": 40, "material_url": 500,
           "material_title": 120, "lead_niches": 400}
_TEXT_LIMIT = 640  # Instagram matnli xabar chegarasi 1000; zaxira bilan
_CARD_TITLES = {"not_following_text", "lead_offer_text"}  # tugmali kartochka sarlavhasi
_CARD_TITLE_LIMIT = 80

DEFAULT_TEXTS: Dict[str, str] = {
    "dm_text": "Assalomu alaykum! Materialni olish uchun sahifamizga obuna boʻling, keyin shu yerga «tayyor» deb yozing.",
    "public_ack": "Rahmat! Directʼga yozdim.",
    "not_following_text": "Hali obuna boʻlmagansiz. Obuna boʻlib, tugmani qayta bosing.",
    "material_text": "Rahmat! Mana material:",
    "lead_offer_text": "Brend nomingizni tekshiraylikmi?",
    "lead_name_ask": "Brend nomi qanday yoziladi?",
    "lead_niche_ask": "Qaysi sohada ishlaysiz?",
    "lead_phone_ask": "Telefon raqamingizni yozing, mutaxassis bogʻlanadi.",
    "lead_thanks": "Rahmat, raqamingizni oldim. Jamoamiz siz bilan bogʻlanadi.",
}
FIELDS = ("name", "keywords", "video_code", "reel_shortcode", "material_url", "material_title",
          "lead_enabled", "lead_niches", "active", *DEFAULT_TEXTS)


def _db_path() -> pathlib.Path:
    return pathlib.Path(os.getenv("OISHA_IG_FLOW_DB_PATH", "data/ig_follow_gate.db"))


def _conn() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS ig_flows (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data TEXT NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ig_flow_comments (
            comment_id TEXT PRIMARY KEY,
            flow_id INTEGER NOT NULL,
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ig_flow_sessions (
            user_id TEXT PRIMARY KEY,
            flow_id INTEGER NOT NULL,
            state TEXT NOT NULL,
            data TEXT NOT NULL DEFAULT '{}',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        """
    )
    return conn


def _keywords(value: Any) -> List[str]:
    items = value if isinstance(value, list) else re.split(r"[,\n]", str(value or ""))
    out: List[str] = []
    for item in items:
        word = " ".join(str(item).lower().split())[:40]
        if word and word not in out:
            out.append(word)
    return out[:20]


def clean_flow(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Admin kiritgan maʼlumotni tekshiradi. Xato boʻlsa ValueError."""
    flow: Dict[str, Any] = {}
    for key, limit in _LIMITS.items():
        flow[key] = " ".join(str(raw.get(key) or "").split())[:limit]
    for key, default in DEFAULT_TEXTS.items():
        text = str(raw.get(key) if raw.get(key) is not None else default).strip()
        flow[key] = text[:_CARD_TITLE_LIMIT if key in _CARD_TITLES else _TEXT_LIMIT]
    flow["keywords"] = _keywords(raw.get("keywords"))
    flow["lead_enabled"] = bool(raw.get("lead_enabled"))
    flow["active"] = bool(raw.get("active", True))
    if not flow["keywords"]:
        raise ValueError("Kamida bitta kalit soʻz kerak")
    if not flow["material_url"].startswith("https://"):
        raise ValueError("Material havolasi https:// bilan boshlansin")
    if flow["reel_shortcode"] and not _SHORTCODE.match(flow["reel_shortcode"]):
        raise ValueError("Reel kodi notoʻgʻri (masalan: DgYJeqgtWXb)")
    if not flow["dm_text"]:
        raise ValueError("Birinchi DM matni boʻsh boʻlmasin")
    flow["name"] = flow["name"] or flow["keywords"][0].upper()
    return flow


def _flow_row(row: sqlite3.Row) -> Dict[str, Any]:
    return {"id": row["id"], **json.loads(row["data"]), "updated_at": row["updated_at"]}


def list_flows(active_only: bool = False) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute("SELECT * FROM ig_flows ORDER BY id").fetchall()
    flows = [_flow_row(r) for r in rows]
    return [f for f in flows if f.get("active")] if active_only else flows


def get_flow(flow_id: int) -> Optional[Dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM ig_flows WHERE id=?", (flow_id,)).fetchone()
    return _flow_row(row) if row else None


def save_flow(raw: Dict[str, Any], flow_id: Optional[int] = None) -> Dict[str, Any]:
    flow = clean_flow(raw)
    data = json.dumps(flow, ensure_ascii=False)
    with _conn() as conn:
        if flow_id is None:
            flow_id = conn.execute(
                "INSERT INTO ig_flows (data, updated_at) VALUES (?, ?)", (data, time.time())
            ).lastrowid
        elif not conn.execute(
            "UPDATE ig_flows SET data=?, updated_at=? WHERE id=?", (data, time.time(), flow_id)
        ).rowcount:
            raise LookupError("Oqim topilmadi")
    return get_flow(int(flow_id)) or {}


def delete_flow(flow_id: int) -> bool:
    with _conn() as conn:
        return bool(conn.execute("DELETE FROM ig_flows WHERE id=?", (flow_id,)).rowcount)


def claim_comment(comment_id: str, flow_id: int) -> bool:
    """Har izohga DM koʻpi bilan bir marta: holat yuborishdan OLDIN yoziladi."""
    with _conn() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO ig_flow_comments (comment_id, flow_id, created_at) VALUES (?, ?, ?)",
            (comment_id, flow_id, time.time()),
        )
        return cur.rowcount == 1


def get_session(user_id: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    now = time.time() if now is None else now
    with _conn() as conn:
        row = conn.execute("SELECT * FROM ig_flow_sessions WHERE user_id=?", (user_id,)).fetchone()
    if not row or now - row["created_at"] > SESSION_TTL_SEC:
        return None
    return {"user_id": user_id, "flow_id": row["flow_id"], "state": row["state"],
            "data": json.loads(row["data"] or "{}"), "created_at": row["created_at"]}


def set_session(user_id: str, flow_id: int, state: str, data: Optional[Dict[str, Any]] = None,
                *, restart: bool = False) -> None:
    """restart=True: yangi izoh, 7 kunlik muddat qaytadan boshlanadi."""
    now, payload = time.time(), json.dumps(data or {}, ensure_ascii=False)
    with _conn() as conn:
        conn.execute(
            """INSERT INTO ig_flow_sessions (user_id, flow_id, state, data, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET flow_id=excluded.flow_id, state=excluded.state,
               data=excluded.data, updated_at=excluded.updated_at,
               created_at=CASE WHEN ? THEN excluded.created_at ELSE created_at END""",
            (user_id, flow_id, state, payload, now, now, 1 if restart else 0),
        )


def clear_session(user_id: str) -> None:
    with _conn() as conn:
        conn.execute("DELETE FROM ig_flow_sessions WHERE user_id=?", (user_id,))


def flow_stats() -> Dict[int, Dict[str, int]]:
    """Admin uchun: har oqimga nechta izoh va qaysi bosqichda nechta mijoz."""
    stats: Dict[int, Dict[str, int]] = {}
    with _conn() as conn:
        for row in conn.execute("SELECT flow_id, COUNT(*) n FROM ig_flow_comments GROUP BY flow_id"):
            stats.setdefault(row["flow_id"], {})["comments"] = row["n"]
        for row in conn.execute("SELECT flow_id, state, COUNT(*) n FROM ig_flow_sessions GROUP BY flow_id, state"):
            stats.setdefault(row["flow_id"], {})[row["state"]] = row["n"]
    return stats
