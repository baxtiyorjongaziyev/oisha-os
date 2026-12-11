from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402

from src.services.core.amocrm_mcp.server import build_app  # noqa: E402


def _oauth(secret: str):
    if os.getenv("AMOCRM_MCP_OAUTH", "1") == "0":
        return None
    from src.services.core.amocrm_mcp.oauth import OwnerApprovedOAuth

    os.umask(0o077)
    return OwnerApprovedOAuth(
        os.getenv("AMOCRM_MCP_OAUTH_DB", "data/amocrm_mcp_oauth.sqlite"),
        os.getenv("AMOCRM_MCP_PUBLIC_URL", "https://oisha.jonbranding.uz/amocrm"),
        static_secret=secret,
    )


def main() -> None:
    if "--revoke-all" in sys.argv:
        auth = _oauth("")
        print(f"revoked {auth.revoke_all() if auth else 0} entries")
        return
    host = os.getenv("AMOCRM_MCP_HOST", "127.0.0.1")
    port = int(os.getenv("AMOCRM_MCP_PORT", "8799"))
    if host not in {"127.0.0.1", "localhost"}:
        raise RuntimeError("amoCRM MCP must bind to loopback (nginx terminates TLS)")
    secret = os.getenv("AMOCRM_MCP_TOKEN", "").strip()
    uvicorn.run(build_app(secret, oauth=_oauth(secret)), host=host, port=port, log_level="info",
                access_log=False, proxy_headers=True)


if __name__ == "__main__":
    main()
