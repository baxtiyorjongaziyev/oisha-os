"""
Read-only Telegram collection for the repetition advisor.

Split out of repetition_advisor.py: personal-folder exclusion and the bounded
dialog scan. Nothing here writes to Telegram.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger("src.services.core.systematizer.repetition_advisor")


async def personal_entity_ids(client: Any) -> set[int] | None:
    """IDs of users/chats/channels in personal folders (oila, shaxsiy, ...).

    Uses the same switch and keywords as the userbot's folder guard
    (src/entrypoint/filters.py). Returns None if the folders cannot be read, so
    the caller can fail closed instead of scanning private chats.
    """
    from src.entrypoint.filters import (
        _dialog_filter_title,
        _excluded_folder_keywords,
        _folder_exclusion_enabled,
    )

    if not _folder_exclusion_enabled():
        return set()
    try:
        from telethon import functions

        raw = await client(functions.messages.GetDialogFiltersRequest())
    except Exception as exc:
        logger.warning("[REPETITION] cannot read Telegram folders: %s", type(exc).__name__)
        return None
    keywords = _excluded_folder_keywords()
    ids: set[int] = set()
    for folder in getattr(raw, "filters", raw) or []:
        title = _dialog_filter_title(folder).lower()
        if not title or not any(k in title for k in keywords):
            continue
        for attr in ("include_peers", "pinned_peers"):
            for peer in getattr(folder, attr, []) or []:
                for field_name in ("user_id", "chat_id", "channel_id"):
                    value = getattr(peer, field_name, None)
                    if value:
                        ids.add(int(value))
    return ids


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, default)))
    except ValueError:
        return default


async def collect_messages(client: Any, staff_ids: set[int], days: int = 7,
                           max_dialogs: int | None = None, per_dialog: int | None = None,
                           exclude_ids: set[int] | None = None) -> list[dict]:
    """Read-only scan of all text messages, tagged team (owner/staff) or client.

    Dialogs whose entity id is in `exclude_ids` (personal folders) are skipped.
    Scan size is bounded on purpose (Telegram flood limits); tune it with
    REPETITION_MAX_DIALOGS / REPETITION_PER_DIALOG. Personal data is redacted."""
    from src.services.core.systematizer.observations import redact

    max_dialogs = max_dialogs or _env_int("REPETITION_MAX_DIALOGS", 150)
    per_dialog = per_dialog or _env_int("REPETITION_PER_DIALOG", 300)
    since = datetime.now(timezone.utc) - timedelta(days=days)
    exclude_ids = exclude_ids or set()
    out: list[dict] = []
    skipped = 0
    async for dialog in client.iter_dialogs(limit=max_dialogs):
        entity = getattr(dialog, "entity", None)
        if getattr(entity, "bot", False) or getattr(entity, "broadcast", False):
            continue
        if getattr(entity, "id", None) in exclude_ids:
            continue
        try:
            async for msg in client.iter_messages(dialog, limit=per_dialog):
                if msg.date and msg.date < since:
                    break
                if not msg.text:
                    continue
                role = "team" if (msg.out or msg.sender_id in staff_ids) else "client"
                out.append({"text": redact(msg.text), "date": msg.date, "role": role,
                            "chat": dialog.name or str(dialog.id), "sender_id": msg.sender_id})
        except Exception as exc:  # one bad dialog must not stop the scan
            skipped += 1
            logger.debug("[REPETITION] skip dialog %s: %s", getattr(dialog, "id", "?"), exc)
    if skipped:
        logger.warning("[REPETITION] %d dialog(s) could not be read; results may be incomplete", skipped)
    return out


def _local_dt(value: Any) -> datetime | None:
    """tasks.created_at is stored as naive Tashkent local time ("%Y-%m-%d %H:%M:%S")."""
    from zoneinfo import ZoneInfo

    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=ZoneInfo("Asia/Tashkent"))


async def collect_team_sources(days: int = 7, db: Any = None, store: Any = None,
                               group_id: int | None = None) -> list[dict]:
    """Team-side sources (merged from the former repeat_work detector):

    - jamoa_xabarlar: the team group transcript, members only (role "azo");
    - tasks: titles/descriptions of tasks created in the window.
    Each source is fail-soft: a missing table or config yields no rows, never an error.
    """
    from src.services.core.systematizer.observations import redact

    since = datetime.now(timezone.utc) - timedelta(days=days)
    out: list[dict] = []
    try:
        from src.services.core.jamoa_ritm.config import load_config
        from src.services.core.jamoa_ritm.store import ROLE_MEMBER, JamoaStore

        gid = group_id or load_config().group_id
        if gid:
            rows = await (store or JamoaStore()).recent_messages(int(gid), int(since.timestamp()), limit=2000)
            for r in rows:
                if r.get("role") == ROLE_MEMBER and r.get("text"):
                    out.append({"text": redact(r["text"]), "role": "team", "chat": "Jamoa guruhi",
                                "date": datetime.fromtimestamp(int(r["created_at"]), tz=timezone.utc),
                                "sender_id": None, "source": "oisha"})
    except Exception as exc:
        logger.warning("[REPETITION] team transcript unavailable: %s", type(exc).__name__)
    try:
        if db is None:
            from src.database_pool import db_pool as db
        local_since = since.astimezone(_tashkent()).strftime("%Y-%m-%d %H:%M:%S")
        rows = await db.execute("SELECT title, description, created_at FROM tasks WHERE created_at >= ?",
                                [local_since])
        for r in rows or []:
            get = r.get if hasattr(r, "get") else (lambda k, _r=r: None)
            text = " ".join(str(get(k) or "") for k in ("title", "description")).strip()
            when = _local_dt(get("created_at"))
            if text and when:
                out.append({"text": redact(text), "role": "team", "chat": "Vazifalar",
                            "date": when, "sender_id": None, "source": "oisha"})
    except Exception as exc:
        logger.warning("[REPETITION] tasks table unavailable: %s", type(exc).__name__)
    return out


def _tashkent():
    from zoneinfo import ZoneInfo

    return ZoneInfo("Asia/Tashkent")
