"""Read-only amoCRM access for the MCP server.

Only HTTP GET is ever issued, and only to an allowlist of API paths. Token
loading and refresh reuse the shared ``AmoCRMSync`` client (same token file,
same refresh lock), so tokens never leave the server.

amoCRM allows ~7 requests/second per account and the rest of oisha-os already
uses that budget, so this client stays well below it: a process-wide limiter
spaces requests out and a 429 puts every caller into a cooldown that honours
``Retry-After``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, Callable, Dict, Optional

import requests

logger = logging.getLogger(__name__)

# GET-only allowlist. Anything else is refused before a request is made.
_ALLOWED_PATHS = (
    re.compile(r"^/api/v4/leads$"),
    re.compile(r"^/api/v4/leads/\d+$"),
    re.compile(r"^/api/v4/leads/\d+/notes$"),
    re.compile(r"^/api/v4/leads/pipelines$"),
    re.compile(r"^/api/v4/contacts$"),
    re.compile(r"^/api/v4/contacts/\d+$"),
    re.compile(r"^/api/v4/tasks$"),
    re.compile(r"^/api/v4/users$"),
)


class AmoReadError(RuntimeError):
    """Raised when amoCRM cannot answer; message is safe to show to the client."""


def path_allowed(path: str) -> bool:
    return any(p.match(path) for p in _ALLOWED_PATHS)


class RateLimiter:
    """Spaces calls ``min_interval`` apart and supports a shared cooldown."""

    def __init__(self, min_interval: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Any] = asyncio.sleep) -> None:
        self.min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._lock = asyncio.Lock()
        self._next_at = 0.0
        self._cooldown_until = 0.0

    def cooldown(self, seconds: float) -> None:
        self._cooldown_until = max(self._cooldown_until, self._clock() + seconds)

    async def wait(self) -> None:
        async with self._lock:
            # Re-check after each sleep: a 429 seen by another caller may have
            # pushed the cooldown further while we were waiting.
            while True:
                now = self._clock()
                start = max(now, self._next_at, self._cooldown_until)
                if start <= now:
                    break
                await self._sleep(start - now)
            self._next_at = self._clock() + self.min_interval


def _retry_after(response: Any, default: float) -> float:
    raw = (getattr(response, "headers", None) or {}).get("Retry-After")
    try:
        return max(1.0, min(float(raw), 60.0))
    except (TypeError, ValueError):
        return default


class ReadOnlyAmoClient:
    def __init__(self, amo: Any = None, *, min_interval: float = 0.5,
                 max_retries: int = 3, http_get: Callable[..., Any] = requests.get,
                 limiter: Optional[RateLimiter] = None) -> None:
        if amo is None:
            from src.services.core.crm.amocrm.sync import AmoCRMSync

            amo = AmoCRMSync()
        self._amo = amo
        self._get = http_get
        self._max_retries = max_retries
        self.limiter = limiter or RateLimiter(min_interval)

    async def get(self, path: str, params: Any = None) -> Dict[str, Any]:
        if not path_allowed(path):
            raise AmoReadError("path not allowed")
        if getattr(self._amo, "is_auth_blocked", lambda: False)():
            raise AmoReadError("amoCRM auth temporarily blocked")
        url = f"{self._amo.base_url}{path}"
        refreshed = False
        attempt = 0
        while True:
            await self.limiter.wait()
            try:
                response = await self._amo._request_with_auth(
                    self._get, url, params=params, timeout=30
                )
            except requests.RequestException as exc:
                if attempt < self._max_retries:
                    self.limiter.cooldown(1.0 * (2 ** attempt))
                    attempt += 1
                    continue
                raise AmoReadError(f"amoCRM unreachable ({type(exc).__name__})") from exc
            status = response.status_code
            if status == 200:
                return response.json()
            if status == 204:
                return {}
            if status == 401 and not refreshed:
                refreshed = True
                if await asyncio.to_thread(self._amo.refresh_token):
                    continue
                raise AmoReadError("amoCRM unauthorized")
            if status == 429 and attempt < self._max_retries:
                delay = _retry_after(response, 2.0 * (2 ** attempt))
                logger.warning("[AMOCRM_MCP] 429, cooling down %.1fs", delay)
                self.limiter.cooldown(delay)
                attempt += 1
                continue
            if status >= 500 and attempt < self._max_retries:
                self.limiter.cooldown(1.0 * (2 ** attempt))
                attempt += 1
                continue
            if status == 404:
                raise AmoReadError("not found")
            raise AmoReadError(f"amoCRM HTTP {status}")
