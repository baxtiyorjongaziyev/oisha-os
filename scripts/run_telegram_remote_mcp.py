"""claude.ai Telegram connector (OAuth, owner-approved writes). See
``src/services/core/telegram_mcp/remote.py`` and ``docs/claude-telegram-mcp.md``.

``--revoke-all`` cancels every access claude.ai was given.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402


def _oauth():
    from src.services.core.amocrm_mcp.oauth import OwnerApprovedOAuth
    from src.services.core.telegram_mcp.remote import CONSENT, SCOPE

    os.umask(0o077)
    return OwnerApprovedOAuth(
        os.getenv("TELEGRAM_REMOTE_MCP_OAUTH_DB", "data/telegram_mcp_oauth.sqlite"),
        os.getenv("TELEGRAM_REMOTE_MCP_PUBLIC_URL", "https://oisha.jonbranding.uz/telegram"),
        scope=SCOPE, service="Telegram", consent=CONSENT,
    )


def _secret(value: object) -> str:
    getter = getattr(value, "get_secret_value", None)
    return str(getter() if callable(getter) else value or "").strip()


def main() -> None:
    if "--revoke-all" in sys.argv:
        print(f"revoked {_oauth().revoke_all()} entries")
        return
    from src.services.core.telegram_mcp.approval_ui import TelegramApprovalNotifier
    from src.services.core.telegram_mcp.gateway import GatewayService
    from src.services.core.telegram_mcp.remote import RemoteTelegram, build_app
    from src.services.core.telegram_mcp.store import ApprovalStore
    from src.services.core.telegram_mcp.upstream import UpstreamClient
    from src.settings import settings

    host = os.getenv("TELEGRAM_REMOTE_MCP_HOST", "127.0.0.1")
    port = int(os.getenv("TELEGRAM_REMOTE_MCP_PORT", "8798"))
    if host not in {"127.0.0.1", "localhost"}:
        raise RuntimeError("Telegram remote MCP must bind to loopback (nginx terminates TLS)")
    service = GatewayService(
        UpstreamClient(settings.TELEGRAM_MCP_UPSTREAM_URL),
        ApprovalStore("data/telegram_mcp_approvals.db"),
        TelegramApprovalNotifier(_secret(settings.BOT_TOKEN), settings.OWNER_ID),
        approval_ttl_seconds=settings.TELEGRAM_MCP_APPROVAL_TTL_SECONDS,
    )
    uvicorn.run(build_app(RemoteTelegram(service), _oauth()), host=host, port=port,
                log_level="info", access_log=False, proxy_headers=True)


if __name__ == "__main__":
    main()
