# Oisha MCP for approved clients other than Claude

The two opt-in services use standard MCP Streamable HTTP with OAuth authorization
code and S256 PKCE. Existing Claude, bot and internal endpoints are unchanged by
default. This does not add MCP capability to an AI product that does not accept a
remote server or its OAuth flow.

## Stage separate instances

Use the current Oisha service user, working directory, secret injection and
private upstream. Run separate canary processes. The checked-in nginx snippets are
optional, not automatically included. Keep query strings and authentication
traffic out of logs. Do not set a legacy static access key on either instance.

| Service | Entry point | Optional endpoint | Configuration |
|---|---|---|---|
| amoCRM | `scripts/run_amocrm_mcp.py` | `https://oisha.jonbranding.uz/amocrm-ai/mcp` | `AMOCRM_MCP_PORTABLE_APPROVALS=1`, `AMOCRM_MCP_PORT=8809`, `AMOCRM_MCP_PUBLIC_URL=https://oisha.jonbranding.uz/amocrm-ai`, separate `AMOCRM_MCP_OAUTH_DB` |
| Telegram | `scripts/run_telegram_remote_mcp.py` | `https://oisha.jonbranding.uz/telegram-ai/mcp` | `TELEGRAM_MCP_PORTABLE_WORK_GROUPS=1`, `TELEGRAM_REMOTE_MCP_PORT=8808`, `TELEGRAM_REMOTE_MCP_PUBLIC_URL=https://oisha.jonbranding.uz/telegram-ai`, separate `TELEGRAM_REMOTE_MCP_OAUTH_DB`, `TELEGRAM_MCP_WORK_GROUP_IDS` |

- Set `AMOCRM_MCP_CALLBACKS` and `TELEGRAM_MCP_CALLBACKS` to comma-separated **exact**,
  owner-authorized callback URLs shown by each actual client. Do not allow a whole
  domain, wildcard, guessed callback path, or common shared API token. ChatGPT’s
  plugin editor provides its actual callback; it can differ by app. Desktop tools
  like Codex can opt in per service with `AMOCRM_MCP_CODEX_LOOPBACK_PORTS`
  and/or `TELEGRAM_MCP_CODEX_LOOPBACK_PORTS` as comma-separated fixed ports.
  Match Codex's `mcp_oauth_callback_port` to an approved port. Only literal
  `127.0.0.1`, the fixed port and one Codex nonce segment under
  `/oauth/callback/` are accepted. The full URL from registration must
  still match exactly at authorization. Other redirects remain exact.
- Set `TELEGRAM_MCP_WORK_GROUP_IDS` to the verified numeric negative IDs of the
  selected work groups. Empty, positive, alias and contact IDs are rejected. Do
  not reuse the mixed staff/private-chat roster as this allowlist.
- Start with `AMOCRM_MCP_PORTABLE_READ_ONLY=1` in staging if you only want a read
  smoke test. This flag takes precedence and registers no CRM write tools.
- The Telegram worker must share the live Telegram approvals store with AdminBot
  and use the same private upstream. These are the existing work-directory
  resources, not an invitation to duplicate credentials or read other chats.

## Behavior

- CRM reads run directly. Supported CRM writes return an operation ID instead of
  writing. The owner sees the exact arguments on a separate approval page.
  Then the **same connected client** calls `apply_approved_crm_change` with that
  ID once. The ID is consumed before calling amoCRM; never retry automatically if
  the final effect is uncertain.
- Each exposed Telegram write uses the existing AdminBot approval flow even for
  team groups that previously allowed automatic sends. Telegram history/search
  is scoped to the exact requested work group. No global search, personal chats,
  contact lists, forwarding, file sends, or chat management. Only the explicit
  supported tools and arguments shared with the upstream are exposed.
- Register and approve each client separately; OAuth discovery returning 200
  is not proof of client access. Roll back by removing only the two optional
  routes/services and revoking those instances' separate OAuth grants.

## Before production

1. Run the targeted OAuth and Telegram tests; validate nginx config in staging.
2. On each authorized MCP client, prove unauthorized calls fail (401),
   run owner approval and verify callback, then perform one harmless read.
3. Verify that unknown group IDs and unregistered callbacks are rejected.
4. Verify that CRM/Telegram writes remain pending before owner approval, using
   test data only. Verify expiry, denial, replay and different-client attempts.
5. Obtain separate production rollout approval. Do not claim an AI works until
   its own authenticated read succeeds.
