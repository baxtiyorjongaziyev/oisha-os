from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402

from src.services.core.amocrm_mcp.server import build_app  # noqa: E402


def main() -> None:
    host = os.getenv("AMOCRM_MCP_HOST", "127.0.0.1")
    port = int(os.getenv("AMOCRM_MCP_PORT", "8799"))
    if host not in {"127.0.0.1", "localhost"}:
        raise RuntimeError("amoCRM MCP must bind to loopback (nginx terminates TLS)")
    secret = os.getenv("AMOCRM_MCP_TOKEN", "").strip()
    uvicorn.run(build_app(secret), host=host, port=port, log_level="info",
                access_log=False, proxy_headers=True)


if __name__ == "__main__":
    main()
