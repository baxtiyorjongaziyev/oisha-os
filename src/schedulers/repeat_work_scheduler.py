"""Takroriy ish detektori: kuniga bir marta jamoa guruhiga avtomatlashtirish taklifi.

Manba: jamoa guruhi transkripti (``jamoa_xabarlar``) va ``tasks`` jadvali, oxirgi 7 kun.
Faqat taklif yuboriladi. Har naqsh bir marta, tun soatlarida yuborilmaydi
(qoidalar ``RepeatWorkNotifier`` ichida).

O‘chirish: ``SYSTEMATIZER_NOTIFY_ENABLED=0`` yoki ``DISABLE_UNSOLICITED_REPORTS=1``.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

_TASKS: set = set()  # GC dan himoya: ishlayotgan taskka kuchli havola

RUN_HOUR = 10  # Toshkent, 10:00 dan keyin kuniga bir marta
WINDOW_DAYS = 7


def is_enabled() -> bool:
    if (os.getenv("DISABLE_UNSOLICITED_REPORTS") or "").strip() == "1":
        return False
    return (os.getenv("SYSTEMATIZER_NOTIFY_ENABLED") or "1").strip() != "0"


def run_due(now: datetime, last_run: Optional[Any]) -> bool:
    return now.hour >= RUN_HOUR and last_run != now.date()


async def load_tasks(db: Any, since: datetime) -> List[Dict[str, Any]]:
    try:
        rows = await db.execute(
            "SELECT title, description, assigned_to, created_at FROM tasks WHERE created_at >= ?",
            [since.strftime("%Y-%m-%d %H:%M:%S")],
        )
    except Exception:
        logger.warning("[REPEAT-WORK] tasks jadvalini o‘qib bo‘lmadi.", exc_info=True)
        return []
    out = []
    for r in rows or []:
        get = r.get if hasattr(r, "get") else (lambda k, _r=r: None)
        out.append({
            "title": get("title"), "description": get("description"),
            "assigned_to": get("assigned_to"), "created_at": get("created_at"),
        })
    return out


async def run_once(bot: Any, *, now: datetime, db: Any = None, store: Any = None,
                   group_id: Optional[int] = None) -> List[str]:
    from src.services.core.jamoa_ritm.config import load_config
    from src.services.core.jamoa_ritm.store import ROLE_MEMBER, JamoaStore
    from src.services.core.systematizer.notifier import RepeatWorkNotifier

    if db is None:
        from src.database_pool import db_pool as db
    group_id = group_id or load_config().group_id
    if not group_id or bot is None:
        logger.info("[REPEAT-WORK] Jamoa guruhi yoki bot yo‘q, o‘tkazib yuborildi.")
        return []

    since = now - timedelta(days=WINDOW_DAYS)
    store = store or JamoaStore()
    messages = await store.recent_messages(int(group_id), int(since.timestamp()), limit=2000)
    messages = [m for m in messages if m.get("role") == ROLE_MEMBER]  # faqat odamlar
    tasks = await load_tasks(db, since)

    async def send(text: str) -> None:
        await bot.send_message(int(group_id), text, disable_web_page_preview=True)

    notifier = RepeatWorkNotifier(db, send, window_days=WINDOW_DAYS, now_fn=lambda: now)
    sent = await notifier.run(messages=messages, tasks=tasks)
    logger.info("[REPEAT-WORK] %d ta taklif yuborildi.", len(sent))
    return sent


async def repeat_work_loop(bot_runtime: Any, *, interval_seconds: int = 300,
                           clock: Optional[Callable[[], datetime]] = None) -> None:
    from src.time_utils import get_local_now

    clock = clock or get_local_now
    last_run = None
    await asyncio.sleep(60)
    logger.info("[REPEAT-WORK] Loop ishga tushdi.")
    while True:
        try:
            now = clock()
            if is_enabled() and run_due(now, last_run):
                await run_once(bot_runtime, now=now)
                last_run = now.date()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.error("[REPEAT-WORK] Loop xatosi.", exc_info=True)
        await asyncio.sleep(interval_seconds)


def start_repeat_work_loop(bot_runtime: Any) -> "asyncio.Task":
    """Loopni ishga tushiradi va taskka havolani saqlaydi."""
    task = asyncio.create_task(repeat_work_loop(bot_runtime), name="repeat_work_loop")
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return task
