# Oisha API RBAC matrix

Oisha authenticates every private API request at the existing
`ApiAccessMiddleware` perimeter, then authorizes it through explicit FastAPI
permission dependencies. Browser identities are `owner`, `admin`, `seller`,
and `viewer`; machine identities use `service` with exact permission scopes.

| Capability | owner | admin | seller | viewer | service |
|---|---|---|---|---|---|
| Dashboard | all | all | allowed | privacy-reduced | `dashboard:read` |
| Leads | all | all | assigned only | denied | exact lead scope |
| Calls | all | all | own only | redacted summary | exact call scope |
| Finance | read/write | read/write | denied | denied | exact finance scope |
| Telegram | read/send | read/send | denied | denied | exact Telegram scope |
| MCP | read/write | read/write | denied | denied | exact MCP scope |
| System | all | read only | denied | denied | exact system scope |
| Secrets/deploy | all | denied | denied | denied | denied |

Seller ownership is enforced at query/filter time using the authenticated
principal subject. Missing ownership data fails closed. Viewer call responses
omit client identity and internal summaries.

## Legacy routes

`tests/test_protected_route_permissions.py` fails when a protected route has no
permission dependency. Service tokens calling these routes need:

| Route | Scope |
|---|---|
| `POST /api/telegram/extension/send` | `telegram:send` |
| `/api/crm/native/*` read | `lead:read:all` |
| `/api/crm/native/*` write | `lead:read:all` and `lead:write` |
| `POST /api/crm/native/intake` | `lead:write` |
| `/mcp/query`, `/mcp/tool/*` | `finance:read` |
| `/api/ai/analyze-conversation`, `/metasell-dashboard`, `/coach/*` | `transcript:read:all` |
| `/api/ai/conversion/trend` | `finance:read` |
| `/api/ai/conversion/volume` | `call:read:all` |
| `/api/ai/deal-hygiene*`, `/lead-classifier/tag` | `lead:read:all` and `lead:write` |
| `/api/ai/process-call`, `/api/amocrm-call-analysis/run` | `call:write` |
| `/api/amocrm-call-analysis/status` | `call:read:all` |
| `/api/amocrm-refresh` | `system:deploy` |
| `/api/chat/lookup/*`, `/api/chat/history/*` | `lead:read:all` (plus the widget key) |
| `/v1/models`, `/v1/chat/completions` | `mcp:read`, `mcp:write` |

Telegram login issues a session only to the owner, users with an assigned
browser role, `WHITELIST_IDS`, and active `employees`. Others receive 403.

## Configuration

`OISHA_SERVICE_TOKENS_JSON` maps a token to a stable subject and exact scopes:

```json
{"token-from-secret-store":{"subject":"finance-sync","scopes":["finance:read"]}}
```

`OISHA_PROXY_ROLE_MAP_JSON` maps only known loopback proxy users to browser
roles:

```json
{"nginx-user":"admin"}
```

Malformed JSON, unknown roles, empty subjects, unmapped proxy users, weak JWT
keys, expired sessions, and unknown credentials fail closed. Never commit real
tokens to either file or environment example.
