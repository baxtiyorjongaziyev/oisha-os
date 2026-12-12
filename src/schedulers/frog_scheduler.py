"""Scheduler for Daily Frog briefing."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from html import escape
from pathlib import Path
from typing import Any, Dict, List

from src.database import get_db
from src.services.ai.frog_agent import FrogAgent
from src.services.core.notification_quality import is_demo_task, notification_is_publishable
from src.services.core.telegram.bot_runtime import BotRuntimePort, TelethonBotRuntime

logger = logging.getLogger(__name__)
STATE_FILE = Path("data/frog_brief_state.json")


def _as_bot_runtime(bot_client) -> BotRuntimePort | None:
    if bot_client is None:
        return None
    if hasattr(bot_client, "backend") and hasattr(bot_client, "send_message"):
        return bot_client
    return TelethonBotRuntime(bot_client)


def _frog_signature(task: Dict[str, Any], profit_estimate: int) -> str:
    title = " ".join(str(task.get("title") or "").split())
    raw = f"{task.get('id')}|{title}|{profit_estimate}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _load_state() -> Dict[str, str]:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(today_str: str, signature: str) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(
            json.dumps({"last_sent_date": today_str, "last_signature": signature}),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.warning("[FROG] Could not persist frog brief state: %s", exc)


async def _sync_composio_tasks(conn: Any) -> None:
    from src.services.core.composio_tasks import ComposioTaskService

    logger.info("[FROG] Fetching tasks from Composio...")
    composio_service = ComposioTaskService()
    fetched_tasks = await composio_service.fetch_tasks()
    if not fetched_tasks:
        logger.warning("[FROG] No tasks fetched from Composio.")
        return

    for t in fetched_tasks:
        cur = await conn.execute(
            "SELECT id FROM tasks WHERE external_task_id=?",
            (t["external_task_id"],),
        )
        row = await cur.fetchone()
        if row:
            await conn.execute(
                "UPDATE tasks SET title=?, description=?, priority=?, profit_estimate=?, status='Pending' WHERE id=?",
                (t["title"], t["description"], t["priority"], t["profit_estimate"], row[0]),
            )
        else:
            await conn.execute(
                "INSERT INTO tasks (title, description, priority, profit_estimate, external_task_id, source_manager, status) VALUES (?, ?, ?, ?, ?, ?, 'Pending')",
                (t["title"], t["description"], t["priority"], t["profit_estimate"], t["external_task_id"], t["source_manager"]),
            )
    await conn.commit()
    logger.info("[FROG] Synced %d tasks from Composio to DB.", len(fetched_tasks))


async def _load_publishable_tasks(conn: Any) -> List[Dict[str, Any]]:
    cursor = await conn.execute(
        "SELECT id, title, description, priority, profit_estimate FROM tasks WHERE status='Pending'"
    )
    rows = await cursor.fetchall()
    if not rows:
        return []
    tasks = [
        {
            "id": r[0],
            "title": r[1],
            "description": r[2],
            "priority": r[3],
            "profit_estimate": r[4] or 0,
        }
        for r in rows
    ]
    return [
        t for t in tasks
        if notification_is_publishable(t["title"])
        and not is_demo_task(t["title"], t.get("description"))
    ]


async def send_daily_frog_brief(bot_client=None, team_group_id=None, *, force: bool = False):
    """Fetches tasks, finds the frog, and sends to team group.

    The brief is delivered by the @jonairobot bot (``bot_client``), never the
    userbot — the morning motivational message must come from the bot account.
    """
    if os.environ.get("DISABLE_UNSOLICITED_REPORTS") == "1":
        return False
    from src.settings import settings
    from src.time_utils import get_local_now

    today_str = get_local_now().strftime("%Y-%m-%d")
    state = _load_state()
    if not force and state.get("last_sent_date") == today_str:
        logger.info("[FROG] Daily frog already sent on %s; skipping.", today_str)
        return False

    logger.info("[FROG] Starting daily frog identification...")
    db = get_db()
    conn = await db.get_connection()

    if getattr(settings, "FROG_SOURCE", "db") == "composio":
        await _sync_composio_tasks(conn)

    tasks = await _load_publishable_tasks(conn)
    if not tasks:
        logger.warning("[FROG] No publishable non-demo tasks found.")
        return False

    frog = await FrogAgent().identify_frog(tasks)
    if not frog:
        logger.error("[FROG] Agent failed to identify a frog.")
        return False

    selected = next(
        (t for t in tasks if t["id"] == frog.most_important_task_id), None
    )
    if selected is None:
        logger.error(
            "[FROG] LLM returned unknown task id %s — not in source tasks; aborting.",
            frog.most_important_task_id,
        )
        return False
    frog.profit_estimate = selected["profit_estimate"] or 0
    signature = _frog_signature(selected, frog.profit_estimate)
    if not force and state.get("last_signature") == signature:
        logger.info(
            "[FROG] Frog task %s unchanged since last brief; skipping duplicate send.",
            frog.most_important_task_id,
        )
        return False

    logger.info(
        "[FROG] Found frog task %s (%s). Real estimate: $%s",
        frog.most_important_task_id,
        selected["title"],
        frog.profit_estimate,
    )

    await conn.execute("UPDATE tasks SET is_frog=0")
    await conn.execute("UPDATE tasks SET is_frog=1 WHERE id=?", (frog.most_important_task_id,))
    await conn.commit()

    bot_runtime = _as_bot_runtime(bot_client)
    if bot_runtime and team_group_id:
        try:
            await bot_runtime.send_message(
                team_group_id,
                f"🐸 <b>Qurbaqani yeymiz!</b>\n\n{escape(selected['title'])}\n\n"
                f"<i>Daromad prognozi: ${frog.profit_estimate}</i>",
                parse_mode="HTML",
            )
            _save_state(today_str, signature)
            return True
        except Exception as exc:
            logger.error("[FROG] Failed to send telegram message: %s", exc)
    return False

async def daily_frog_loop(bot_client, team_group_id):
    """Async loop that runs every minute and triggers at 09:00.

    ``bot_client`` is the @jonairobot bot client — the brief is always sent
    from the bot account, not the userbot.
    """
    from src.time_utils import get_local_now
    await asyncio.sleep(10)
    logger.info("[FROG] Daily frog loop started.")
    last_run_date = None

    while True:
        try:
            now = get_local_now()
            today_str = now.strftime("%Y-%m-%d")
            if now.hour == 9 and now.minute == 0 and last_run_date != today_str:
                await send_daily_frog_brief(bot_client, team_group_id)
                last_run_date = today_str
        except Exception as e:
            logger.error(f"[FROG] Error in loop: {e}")
        await asyncio.sleep(30)
