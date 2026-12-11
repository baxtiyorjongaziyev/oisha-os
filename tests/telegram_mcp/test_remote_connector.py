import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import pytest
from mcp import types
from starlette.testclient import TestClient

from src.services.core.amocrm_mcp.oauth import OwnerApprovedOAuth
from src.services.core.telegram_mcp.gateway import GatewayService
from src.services.core.telegram_mcp.remote import (
    CONSENT, REQUESTER, SCOPE, STATUS_TOOL, RemoteTelegram, build_app,
)
from src.services.core.telegram_mcp.store import ApprovalStore

BASE = "https://oisha.jonbranding.uz/telegram"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
H = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
READ = types.ToolAnnotations(readOnlyHint=True)
OBJ = {"type": "object", "properties": {}, "additionalProperties": True}


class FakeUpstream:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return [types.Tool(name="list_chats", inputSchema=OBJ, annotations=READ),
                types.Tool(name="send_message", inputSchema=OBJ),
                types.Tool(name="delete_messages", inputSchema=OBJ)]

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return types.CallToolResult(content=[types.TextContent(type="text", text="chats: 2")])


class FakeNotifier:
    def __init__(self):
        self.operations = []

    async def notify(self, operation):
        self.operations.append(operation)


def _rpc(i, method, params=None):
    return {"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}


@pytest.fixture
def env(tmp_path):
    sent = []
    auth = OwnerApprovedOAuth(str(tmp_path / "o.sqlite"), BASE,
                              notify=lambda text, button, url: sent.append((text, url)) or True,
                              scope=SCOPE, service="Telegram", consent=CONSENT)
    upstream, notifier = FakeUpstream(), FakeNotifier()
    store = ApprovalStore(tmp_path / "approvals.db")
    service = GatewayService(upstream, store, notifier)
    app = build_app(RemoteTelegram(service), auth)
    with TestClient(app, base_url="https://oisha.jonbranding.uz") as c:
        yield c, sent, upstream, notifier, store


def _token(c, sent):
    client_id = c.post("/register", json={
        "redirect_uris": [CALLBACK], "client_name": "Claude", "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
    }).json()["client_id"]
    verifier = "v" * 64
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    r = c.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": CALLBACK,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": "s",
        "resource": BASE + "/mcp"}, follow_redirects=False)
    assert r.status_code == 302
    text, url = sent[-1]
    assert "Telegram" in text
    key = parse_qs(urlsplit(url).query)["a"][0]
    page = c.get("/oauth/approve", params={"a": key}).text
    assert "Telegram" in page and "tasdig" in page
    c.post("/oauth/approve", data={"a": key, "decision": "allow"})
    loc = urlsplit(r.headers["location"])
    w = c.get(loc.path.replace("/telegram", "", 1) + "?" + loc.query, follow_redirects=False)
    code = parse_qs(urlsplit(w.headers["location"]).query)["code"][0]
    tok = c.post("/token", data={"grant_type": "authorization_code", "code": code,
                                 "redirect_uri": CALLBACK, "client_id": client_id,
                                 "code_verifier": verifier, "resource": BASE + "/mcp"}).json()
    assert tok["scope"] == SCOPE
    return {**H, "authorization": f"Bearer {tok['access_token']}"}


def test_closed_without_oauth(env):
    c, _, upstream, _, _ = env
    assert c.get("/healthz").status_code == 200
    r = c.post("/mcp", json=INIT, headers=H)
    assert r.status_code == 401
    assert "oauth-protected-resource/telegram/mcp" in r.headers.get("www-authenticate", "")
    # No static-secret path on this connector.
    assert c.post("/k/" + "x" * 40 + "/mcp", json=INIT, headers=H).status_code == 401
    assert upstream.calls == []


def test_build_app_refuses_without_oauth():
    with pytest.raises(RuntimeError):
        build_app(RemoteTelegram(GatewayService(FakeUpstream(), None, None)), None)


def test_reads_run_and_writes_wait_for_owner(env):
    c, sent, upstream, notifier, _ = env
    bearer = _token(c, sent)
    assert c.post("/mcp", json=INIT, headers=bearer).status_code == 200
    tools = c.post("/mcp", json=_rpc(2, "tools/list"), headers=bearer).json()["result"]["tools"]
    assert {t["name"] for t in tools} == {"list_chats", "send_message", "delete_messages", STATUS_TOOL}

    read = c.post("/mcp", json=_rpc(3, "tools/call", {"name": "list_chats", "arguments": {}}),
                  headers=bearer).json()["result"]
    assert read["content"][0]["text"] == "chats: 2"
    assert upstream.calls == [("list_chats", {})]

    send = c.post("/mcp", json=_rpc(4, "tools/call", {
        "name": "send_message", "arguments": {"chat_id": 1, "message": "salom"}}),
        headers=bearer).json()["result"]
    pending = send["structuredContent"]
    assert pending["status"] == "pending_approval"
    assert upstream.calls == [("list_chats", {})]          # not sent
    assert len(notifier.operations) == 1
    op = notifier.operations[0]
    assert op.requester == REQUESTER and op.tool_name == "send_message"

    status = c.post("/mcp", json=_rpc(5, "tools/call", {
        "name": STATUS_TOOL, "arguments": {"operation_id": pending["operation_id"]}}),
        headers=bearer).json()["result"]["structuredContent"]
    assert status["status"] == "pending" and status["tool"] == "send_message"
    assert "salom" not in str(status)


async def test_status_hides_other_requesters(tmp_path):
    store = ApprovalStore(tmp_path / "a.db")
    remote = RemoteTelegram(GatewayService(FakeUpstream(), store, FakeNotifier()))
    await store.initialize()
    other = await store.create("send_message", {"chat_id": 1}, "codex", 900, risk="mutation")
    assert (await remote.status(other.id))["status"] == "not_found"
    assert (await remote.status("missing-id"))["status"] == "not_found"


@pytest.mark.parametrize("platform,redirect,origin", [
    ("ChatGPT", "https://chatgpt.com/connector_platform_oauth_redirect", "https://chatgpt.com"),
    ("Gemini", "https://oauth-redirect.googleusercontent.com/r/tg_full", "https://gemini.google.com"),
])
def test_telegram_remote_allows_chatgpt_and_gemini_full_oauth(tmp_path, platform, redirect, origin):
    sent = []
    auth = OwnerApprovedOAuth(
        str(tmp_path / "tg.sqlite"), BASE,
        notify=lambda text, button, url: sent.append((text, url)) or True,
        scope=SCOPE, service="Telegram", consent=CONSENT,
    )
    upstream, notifier = FakeUpstream(), FakeNotifier()
    store = ApprovalStore(tmp_path / "approvals.db")
    app = build_app(RemoteTelegram(GatewayService(upstream, store, notifier)), auth)
    with TestClient(app, base_url="https://oisha.jonbranding.uz") as c:
        reg = c.post("/register", json={
            "redirect_uris": [redirect],
            "client_name": platform,
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        })
        assert reg.status_code == 201
        client_id = reg.json()["client_id"]
        verifier = "v" * 64
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        ).decode().rstrip("=")
        r = c.get("/authorize", params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "s",
            "resource": BASE + "/mcp",
        }, follow_redirects=False)
        assert r.status_code == 302
        msg_text, approve_url = sent[-1]
        assert platform in msg_text
        key = parse_qs(urlsplit(approve_url).query)["a"][0]
        c.post("/oauth/approve", data={"a": key, "decision": "allow"})
        loc = urlsplit(r.headers["location"])
        w = c.get(loc.path.replace("/telegram", "", 1) + "?" + loc.query, follow_redirects=False)
        code = parse_qs(urlsplit(w.headers["location"]).query)["code"][0]
        tok = c.post("/token", data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect,
            "client_id": client_id,
            "code_verifier": verifier,
            "resource": BASE + "/mcp",
        }).json()
        bearer = {**H, "authorization": f"Bearer {tok['access_token']}", "origin": origin}
        assert c.post("/mcp", json=INIT, headers=bearer).status_code == 200
        tools = c.post("/mcp", json=_rpc(2, "tools/list"), headers=bearer).json()["result"]["tools"]
        assert {t["name"] for t in tools} == {"list_chats", "send_message", "delete_messages", STATUS_TOOL}
        evil = {**bearer, "origin": "https://evil.example"}
        assert c.post("/mcp", json=INIT, headers=evil).status_code in (403, 421)
