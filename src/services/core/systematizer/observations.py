"""
Shared observation inbox for the repetition advisor.

Amina (Hermes) and Mr.Jon (OpenClaw) see chats Oisha's userbot does not.
They push the messages they see here (POST /api/observations, or Mr.Jon
directly via openclaw_bridge), and the daily repetition advisor reads them
together with its own scan, so one detector covers all three assistants.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

OBS_PATH = Path(__file__).resolve().parents[4] / "data" / "observations.jsonl"
KEEP_DAYS = 8
MAX_TEXT = 1000
BOTS = frozenset({"oisha", "amina", "mrjon"})
ROLES = frozenset({"team", "client"})
_lock = threading.Lock()


class ObservationStore:
    def __init__(self, path: Path | None = None):
        self.path = path or OBS_PATH

    def add(self, bot: str, text: str, chat: str, role: str = "client",
            date: datetime | None = None) -> None:
        if bot not in BOTS:
            raise ValueError("unknown_bot")
        if role not in ROLES:
            raise ValueError("invalid_role")
        text = (text or "").strip()[:MAX_TEXT]
        if not text:
            return
        row = {"bot": bot, "text": text, "chat": str(chat)[:200], "role": role,
               "date": (date or datetime.now(timezone.utc)).isoformat()}
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def recent(self, days: int = 7) -> list[dict]:
        """Rows from the last `days`, as advisor messages. Prunes rows older than KEEP_DAYS."""
        now = datetime.now(timezone.utc)
        keep_after, read_after = now - timedelta(days=KEEP_DAYS), now - timedelta(days=days)
        kept, out = [], []
        with _lock:
            try:
                lines = self.path.read_text(encoding="utf-8").splitlines()
            except FileNotFoundError:
                return []
            for line in lines:
                try:
                    row = json.loads(line)
                    date = datetime.fromisoformat(row["date"])
                except (ValueError, KeyError, TypeError):
                    continue
                if date.tzinfo is None:
                    date = date.replace(tzinfo=timezone.utc)
                if date < keep_after:
                    continue
                kept.append(line)
                if date >= read_after:
                    out.append({"text": row["text"], "date": date, "chat": row.get("chat", "?"),
                                "role": row.get("role", "client"), "sender_id": None,
                                "source": row.get("bot", "?")})
            if len(kept) != len(lines):
                self.path.write_text("".join(f"{x}\n" for x in kept), encoding="utf-8")
        return out


def record_observation(bot: str, text: str, chat: str, role: str = "client") -> None:
    """Fire-and-forget helper: never raises into the caller's message path."""
    try:
        ObservationStore().add(bot, text, chat, role)
    except Exception as exc:  # observation must never break a reply
        logger.debug("[OBSERVATION] skipped: %s", exc)
