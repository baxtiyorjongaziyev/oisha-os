"""Claude Max obunasi orqali matn generatsiyasi (rasmiy `claude -p`).

Faqat ICHKI fon ishlari uchun. Mijozga javob yozadigan oqimlar bu provayderdan
foydalanmaydi: Anthropic qoidasi obuna orqali boshqa foydalanuvchilar soʻrovini
oʻtkazishni taqiqlaydi. Shuning uchun u DEFAULT_TEXT_PROVIDERS ga kirmaydi.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

USAGE_FILE = Path("data/claude_max_usage.json")
_DEFAULT_SYSTEM = "Siz ichki tahlil yordamchisisiz. Faqat soʻralgan natijani qaytaring."
# Server xotirasi kam: butun jarayonda bir vaqtda bitta `claude` ishlaydi.
_lock = asyncio.Lock()


def _token(settings_obj: Any) -> str:
    value = getattr(settings_obj, "CLAUDE_CODE_OAUTH_TOKEN", None)
    getter = getattr(value, "get_secret_value", None)
    return str((getter() if callable(getter) else value) or "").strip()


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _used_today() -> int:
    try:
        data = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
        return int(data["count"]) if data["day"] == _today() else 0
    except FileNotFoundError:
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("[CLAUDE_MAX] usage file unreadable, counting from 0: %s", exc)
        return 0


def _record_call() -> None:
    USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    USAGE_FILE.write_text(
        json.dumps({"day": _today(), "count": _used_today() + 1}), encoding="utf-8"
    )


def _limit_reached(settings_obj: Any) -> bool:
    return _used_today() >= int(getattr(settings_obj, "CLAUDE_MAX_DAILY_LIMIT", 0) or 0)


def is_available(settings_obj: Any) -> bool:
    return bool(
        getattr(settings_obj, "CLAUDE_MAX_ENABLED", False) is True
        and _token(settings_obj)
        and shutil.which("claude")
        and not _limit_reached(settings_obj)
    )


def _child_env(token: str, home: str) -> dict[str, str]:
    """Toza muhit: botning boshqa sirlari va ANTHROPIC_API_KEY oʻtmaydi (u tokendan ustun)."""
    env = {k: os.environ[k] for k in ("PATH", "LANG", "SYSTEMROOT") if k in os.environ}
    env.update(
        HOME=home,
        CLAUDE_CODE_OAUTH_TOKEN=token,
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        DISABLE_AUTOUPDATER="1",
    )
    return env


async def _run(args: list[str], prompt: str, token: str, timeout: float) -> bytes:
    with tempfile.TemporaryDirectory(prefix="claude-max-", ignore_cleanup_errors=True) as home:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=home,
            env=_child_env(token, home),
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(prompt.encode("utf-8")), timeout)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
    return stdout


def _parse(stdout: bytes) -> dict[str, Any]:
    try:
        data = json.loads(stdout)
    except ValueError as exc:
        raise RuntimeError("claude_max: invalid CLI output") from exc
    if not isinstance(data, dict):
        raise RuntimeError("claude_max: unexpected CLI output")
    if data.get("is_error") or not str(data.get("result") or "").strip():
        detail = str(data.get("result") or data.get("subtype") or "empty")[:200]
        # "quota" soʻzi router pauzasini 15 daqiqaga uzaytiradi.
        kind = "quota" if "limit" in detail.lower() else "error"
        raise RuntimeError(f"claude_max {kind}: {data.get('api_error_status')} {detail}")
    return data


async def generate(settings_obj: Any, prompt: str, system: Optional[str]) -> dict[str, Any]:
    """Bitta matnli soʻrov. Vositalar, MCP, sozlama va sessiya yozuvi oʻchirilgan."""
    model = str(getattr(settings_obj, "CLAUDE_MAX_MODEL", "") or "sonnet")
    timeout = float(getattr(settings_obj, "CLAUDE_MAX_TIMEOUT_SECONDS", 180) or 180)
    async with _lock:
        if _limit_reached(settings_obj):
            raise RuntimeError("claude_max quota: daily limit reached")
        _record_call()
        args = [
            shutil.which("claude") or "claude", "-p",
            "--model", model,
            "--output-format", "json",
            "--tools", "",
            "--strict-mcp-config",
            "--safe-mode",
            "--no-session-persistence",
            "--system-prompt", system or _DEFAULT_SYSTEM,
        ]
        data = _parse(await _run(args, prompt, _token(settings_obj), timeout))
    usage = data.get("usage") or {}
    return {
        "text": data["result"],
        "model": model,
        "tokens_in": sum(
            int(usage.get(k) or 0)
            for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        ),
        "tokens_out": int(usage.get("output_tokens") or 0),
        "finish_reason": str(data.get("stop_reason") or ""),
    }
