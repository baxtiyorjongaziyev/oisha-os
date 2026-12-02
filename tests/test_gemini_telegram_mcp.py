import asyncio

from scripts.run_gemini_telegram_mcp import OAuthStore
from src.services.core.telegram_mcp.gemini_task import topic_messages


def test_task_messages_require_visible_ancestry_to_task():
    messages = [
        {"id": 555, "text": "Task root"},
        {"id": 556, "reply_to": 555, "text": "Task reply"},
        {"id": 557, "text": "Another topic"},
        {"id": 558, "reply_to": 557, "text": "Other reply"},
        {"id": 559, "reply_to": 556, "text": "Nested Task reply"},
        {"id": 561, "reply_to": 560, "text": "Unknown ancestry"},
    ]
    assert [row["message_id"] for row in topic_messages(messages)] == [559, 556, 555]


def test_approval_is_required_and_consumed_once(tmp_path):
    store = OAuthStore(tmp_path / "oauth.db", "https://oisha.jonbranding.uz")
    key = "test-request"
    store.put("pending", key, {
        "client_id": "synthetic-client",
        "redirect_uri": "https://oauth-redirect.googleusercontent.com/a/test",
        "redirect_uri_provided_explicitly": True,
        "code_challenge": "synthetic-challenge",
        "state": "synthetic-state",
    }, 60)
    assert store.approval_response(key) is None
    assert store.approve(key)
    assert not store.approve(key)
    assert store.approval_response(key).startswith(
        "https://oauth-redirect.googleusercontent.com/a/test?code="
    )
    assert store.approval_response(key) is None


def test_grant_revocation_invalidates_all_access_tokens(tmp_path):
    store = OAuthStore(tmp_path / "oauth.db", "https://oisha.jonbranding.uz")
    grant = "synthetic-grant"
    client = type("Client", (), {"client_id": "synthetic-client"})()
    with store.db() as conn:
        store.put("grant", grant, {"client_id": client.client_id}, 60, conn)
        first = store.issue_access_token(client, grant, "synthetic-refresh", conn)
        second = store.issue_access_token(client, grant, "synthetic-refresh", conn)
    access = asyncio.run(store.load_access_token(first.access_token))
    assert access is not None
    asyncio.run(store.revoke_token(access))
    assert asyncio.run(store.load_access_token(second.access_token)) is None
