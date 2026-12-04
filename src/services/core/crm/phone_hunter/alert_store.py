"""Persistent state store for seller missing-phone prompts and resolutions."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

logger = logging.getLogger("OishaPhoneAlertStore")

DEFAULT_REMIND_COOLDOWN_SEC = 24 * 3600

_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS missing_phone_alerts (
        lead_id INTEGER PRIMARY KEY,
        lead_name TEXT NOT NULL,
        seller_key TEXT NOT NULL,
        tg_chat_id INTEGER,
        tg_topic_id INTEGER,
        prompt_msg_id INTEGER,
        tg_username TEXT,
        task_created INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'pending',
        reminded_at INTEGER NOT NULL DEFAULT 0,
        resolved_phone TEXT,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_missing_phone_prompt ON missing_phone_alerts(tg_chat_id, prompt_msg_id)",
]

_READY_POOLS: set[int] = set()


async def ensure_alert_schema(db_pool: Any) -> None:
    if db_pool is None or id(db_pool) in _READY_POOLS:
        return
    for ddl in _SCHEMA:
        await db_pool.execute(ddl, [])
    await db_pool.commit()
    _READY_POOLS.add(id(db_pool))


async def get_alert_row(db_pool: Any, lead_id: int) -> Optional[Dict[str, Any]]:
    if db_pool is None:
        return None
    await ensure_alert_schema(db_pool)
    rows = await db_pool.execute(
        "SELECT * FROM missing_phone_alerts WHERE lead_id = ?",
        [int(lead_id)],
    )
    return dict(rows[0]) if rows else None


async def pending_alert_lead_ids(db_pool: Any) -> set[int]:
    if db_pool is None:
        return set()
    await ensure_alert_schema(db_pool)
    rows = await db_pool.execute("SELECT lead_id FROM missing_phone_alerts WHERE status = 'pending'", [])
    return {int(r["lead_id"]) for r in rows}


async def should_remind_seller(
    db_pool: Any,
    lead_id: int,
    *,
    seller_key: str,
    now_ts: Optional[int] = None,
    cooldown_sec: int = DEFAULT_REMIND_COOLDOWN_SEC,
) -> bool:
    row = await get_alert_row(db_pool, lead_id)
    if row is None:
        return True
    if row.get("status") == "resolved":
        return False
    now = int(now_ts if now_ts is not None else time.time())
    if row.get("seller_key") != seller_key:
        return True
    return (now - int(row.get("reminded_at") or 0)) >= cooldown_sec


async def record_seller_prompt(
    db_pool: Any,
    *,
    lead_id: int,
    lead_name: str,
    seller_key: str,
    tg_chat_id: int,
    tg_topic_id: Optional[int],
    prompt_msg_id: Optional[int],
    tg_username: str = "",
    task_created: bool = False,
    now_ts: Optional[int] = None,
) -> None:
    if db_pool is None:
        return
    await ensure_alert_schema(db_pool)
    now = int(now_ts if now_ts is not None else time.time())
    await db_pool.execute(
        """INSERT INTO missing_phone_alerts
        (lead_id, lead_name, seller_key, tg_chat_id, tg_topic_id, prompt_msg_id,
         tg_username, task_created, status, reminded_at, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
        ON CONFLICT(lead_id) DO UPDATE SET
            lead_name = excluded.lead_name,
            seller_key = excluded.seller_key,
            tg_chat_id = excluded.tg_chat_id,
            tg_topic_id = excluded.tg_topic_id,
            prompt_msg_id = COALESCE(excluded.prompt_msg_id, missing_phone_alerts.prompt_msg_id),
            tg_username = COALESCE(NULLIF(excluded.tg_username, ''), missing_phone_alerts.tg_username),
            task_created = CASE WHEN excluded.task_created = 1 THEN 1 ELSE missing_phone_alerts.task_created END,
            status = 'pending',
            reminded_at = excluded.reminded_at,
            updated_at = excluded.updated_at""",
        [
            int(lead_id),
            str(lead_name or ""),
            seller_key,
            int(tg_chat_id),
            int(tg_topic_id) if tg_topic_id is not None else None,
            int(prompt_msg_id) if prompt_msg_id is not None else None,
            str(tg_username or ""),
            1 if task_created else 0,
            now,
            now,
            now,
        ],
    )
    await db_pool.commit()


async def mark_task_created(db_pool: Any, lead_id: int) -> None:
    if db_pool is None:
        return
    await db_pool.execute("UPDATE missing_phone_alerts SET task_created = 1 WHERE lead_id = ?", [int(lead_id)])
    await db_pool.commit()


async def find_lead_by_prompt_msg(
    db_pool: Any, tg_chat_id: int, prompt_msg_id: int
) -> Optional[Dict[str, Any]]:
    if db_pool is None or not prompt_msg_id:
        return None
    await ensure_alert_schema(db_pool)
    rows = await db_pool.execute(
        "SELECT * FROM missing_phone_alerts WHERE tg_chat_id = ? AND prompt_msg_id = ?",
        [int(tg_chat_id), int(prompt_msg_id)],
    )
    return dict(rows[0]) if rows else None


async def mark_phone_resolved(
    db_pool: Any, lead_id: int, phone: str, *, now_ts: Optional[int] = None
) -> None:
    if db_pool is None:
        return
    await ensure_alert_schema(db_pool)
    now = int(now_ts if now_ts is not None else time.time())
    await db_pool.execute(
        """UPDATE missing_phone_alerts
        SET status = 'resolved', resolved_phone = ?, updated_at = ?
        WHERE lead_id = ?""",
        [str(phone or ""), now, int(lead_id)],
    )
    await db_pool.commit()
