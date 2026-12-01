"""
Daily trigger for the repetition advisor (systematizer/repetition_advisor.py).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

import src.main as m
from src.schedulers.main_loop.helpers import _is_due

logger = logging.getLogger("OishaScheduler")


async def run_repetition_job(now: datetime, task: Any) -> None:
    """Once a day at 10:30 start the scan in the background (it reads many dialogs)."""
    if not _is_due(now, 10, 30) or getattr(task, "_repetition_day", None) == now.date():
        return
    task._repetition_day = now.date()
    if not (m.client and m.bot_client):
        return
    from src.services.core.systematizer.repetition_advisor import run_repetition_advisor

    async def _run() -> None:
        try:
            await run_repetition_advisor(m.client, m.bot_client, now=now)
        except Exception as exc:
            logger.error("[SCHEDULE][REPETITION_ADVISOR] %s", exc)

    task._repetition_task = asyncio.create_task(_run(), name="repetition_advisor")
