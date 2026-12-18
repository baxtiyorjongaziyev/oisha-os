import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "src"))


class DeploymentSecurityTests(unittest.TestCase):
    def test_units_bind_only_loopback(self):
        upstream = (ROOT / "deploy/systemd/telegram-mcp-upstream.service").read_text(encoding="utf-8")
        gateway = (
            ROOT / "deploy/systemd/oisha-telegram-mcp-gateway.service"
        ).read_text(encoding="utf-8")
        self.assertIn("MCP_HOST=127.0.0.1", upstream)
        self.assertIn("TELEGRAM_MCP_GATEWAY_HOST=127.0.0.1", gateway)
        self.assertIn("http://127.0.0.1:8765/mcp", gateway)
        self.assertNotIn("0.0.0.0", upstream + gateway)
        self.assertIn("NoNewPrivileges=true", upstream)
        self.assertIn("NoNewPrivileges=true", gateway)

    def test_upstream_wrapper_rejects_session_reuse(self):
        wrapper = (ROOT / "scripts/run_telegram_mcp_upstream.py").read_text(encoding="utf-8")
        self.assertIn("dedicated == production", wrapper)
        self.assertNotIn("print(dedicated", wrapper)
        self.assertNotIn("print(production", wrapper)

    def test_remote_connector_exposes_only_oauth_port(self):
        nginx = (ROOT / "deploy/nginx-telegram-mcp.conf").read_text(encoding="utf-8")
        unit = (ROOT / "deploy/systemd/oisha-telegram-remote-mcp.service").read_text(encoding="utf-8")
        self.assertIn("127.0.0.1:8798", nginx)
        self.assertNotIn("8765", nginx)
        self.assertNotIn("8766", nginx)
        self.assertIn("TELEGRAM_REMOTE_MCP_HOST=127.0.0.1", unit)
        self.assertNotIn("0.0.0.0", nginx + unit)
        self.assertIn("NoNewPrivileges=true", unit)

    def test_deploy_never_prints_the_session(self):
        workflow = (ROOT / ".github/workflows/hetzner-deploy.yml").read_text(encoding="utf-8")
        block = workflow[workflow.index("TG_KEY="):workflow.index("Telegram ulagichi oʻtkazib")]
        self.assertNotIn("echo \"$TELEGRAM_MCP_SESSION_SECRET", block)
        self.assertNotIn("cat .env", block)
        self.assertIn("m != (v.get(\"USERBOT_SESSION_STRING\")", block)


if __name__ == "__main__":
    unittest.main()
