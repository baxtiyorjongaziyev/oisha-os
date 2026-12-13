# Oisha-OS — Repository Map, Environment & Infrastructure Reference

> Extracted from `CLAUDE.md` so `CLAUDE.md` stays concise (`< 200` lines) while preserving full reference details.

## Project Structure

```
src/
  main.py                   # Entry point (run target). Delegates wiring to boot.py
  boot.py                   # Service wiring, client init, background-task registration
                            #   (extracted from the former ~4000-line main.py God Object)
  settings.py               # Pydantic AppSettings (reads env / .env; SecretStr for secrets)
  config.py / context.py    # Runtime config + app_ctx singleton (shared state)
  database.py               # Turso/SQLite singleton (TursoAdapter)
  database_pool.py          # Connection pool with SmartRow adapter
  api_server.py             # FastAPI app (title "Oisha-OS Enterprise API"); mounts routers
  admin_bot.py / userbot.py # Bot entrypoints
  scheduler.py              # APScheduler wiring
  agents/                   # Domain AI agents (sales, negotiation, finance, PM, support,
                            #   researcher, copywriter, referral, upsell, deal lifecycle, …)
  controllers/              # message_controller.py, surgical_integration.py — event routing
  handlers/                 # Telegram handlers split out of the old monolith
                            #   (negotiation, kirim, payments, meeting, case_publisher, …)
  commands/                 # Slash-command modules (crm, calendar, dashboard, erp, sync, …)
  api/                      # FastAPI sub-app: routes/ (health, telegram_mcp, erp, instagram,
                            #   crm_dashboard, marketing_dashboard, chat_widget, …) + auth
  schedulers/               # Background jobs (frog_scheduler, instagram_weekly_reporter,
                            #   daily_analytics_reporter, brain_evolution, background_monitor)
  services/
    core/                   # ~115 production agents & services. Sub-packages:
      crm/                  #   AmoCRM sync, enrichment, guard, cleaner, archiver, night-shift
      finance/              #   Hisobchi engine/handlers/schema, ERP dashboard, card parser
      leads/                #   lead_scraper and lead pipelines
      telegram/             #   session_manager and Telegram helpers
      telegram_mcp/         #   MCP approval-gateway plumbing
      agent_loop.py         #   Planner → Executor → Verifier cycle
      agent_policy.py       #   Guardrails: quiet-hours, approval gates, auto_actions
      agent_verifier.py / agent_brain.py / agent_runtime.py / agent_orchestrator.py
      instagram_agent.py    #   Meta Graph DM/comment webhooks
      tool_registry.py      #   Standardised ToolResult schema
      tool_adapters.py      #   Telegram / AmoCRM / Airtable adapters
      enterprise_reporter.py, negotiation_engine.py, advisor_agent.py, audit_agent.py, …
    ai/                     # AI wrappers: conversation_engine, quality_analyzer, frog_agent
    edge/                   # edge_personalizer (Cloudflare Workers AI / GA4)
    utils/                  # free_ai_router, scouter, voice, access_manager, meta_webhook,
                            #   sms/finance helpers, scrapers
    debug/                  # One-off diagnostic scripts — NOT production, excluded from bandit
tests/                      # ~90 pytest modules (test_*.py); conftest.py; SKIP_LIVE gating
docs/                       # AGENT_ROADMAP, IDEAL_AI_AGENT, salescoach-*, integration guides
deploy/ ops/ scripts/       # systemd units, watchdog, CLI + pipeline scripts
marketing-os/               # Standalone Meta-OAuth app: FastAPI backend/ + Vite/React frontend/
apps/ packages/             # Root TypeScript monorepo (SalesCoach AI) — see below
salescoach-ai/              # Second, self-contained TypeScript monorepo (api/bot/web/worker)
```

## Environment Variables

Copy `.env.example` → `.env` (it is the authoritative, commented list). Highlights:

Required:
```
API_ID / API_HASH        Telegram app credentials
BOT_TOKEN                Telegram bot token
USERBOT_SESSION_STRING   Telethon userbot session (Hetzner-owned in prod)
GEMINI_API_KEY           Google Gemini
AMOCRM_CLIENT_ID / AMOCRM_CLIENT_SECRET / AMOCRM_SUBDOMAIN   AmoCRM OAuth
TURSO_DATABASE_URL / TURSO_AUTH_TOKEN   Turso cloud DB (production). Unset ⇒ local
                                        SQLite at data/bot.db (DATABASE_URL is not
                                        consulted for the local path)
```

Common optional groups:
```
# Free/fallback LLMs
GROQ_API_KEY, CLOUDFLARE_ACCOUNT_ID/CLOUDFLARE_AI_API_TOKEN, OLLAMA_BASE_URL,
CEREBRAS_API_KEY, SAMBANOVA_API_KEY, TOGETHERAI_API_KEY, OPENROUTER_API_KEY,
NVIDIA_NIM_API_KEY, MISTRAL_API_KEY, HUGGINGFACE_API_KEY,
OPENAI_API_KEY, ENABLE_PAID_AI_FALLBACK

# Telegram MCP gateway
TELEGRAM_MCP_ENABLED, TELEGRAM_MCP_SESSION_STRING, TELEGRAM_MCP_UPSTREAM_URL

# Meta / Instagram
META_VERIFY_TOKEN, META_PAGE_ACCESS_TOKEN, META_APP_SECRET, META_INSTAGRAM_USER_ID

# Hisobchi finance (Telegram topics + Google Sheets)
HISOBCHI_FINANCE_GROUP_ID, HISOBCHI_*_TOPIC_ID, HISOBCHI_GSHEET_ID, HISOBCHI_GSHEET_CREDS_FILE

# Integrations
AIRTABLE_API_KEY/AIRTABLE_BASE_ID, MOIZVONKI_EMAIL/PASSWORD,
SALESCOACH_*, DOCUSIGN_*, APOLLO_* (all getattr-guarded — safe when unset)

# Operation modes / guardrails
OWNER_ID, WHITELIST_IDS, ENABLE_AUTO_REPLY (default off), AUTO_REPLY_MODE,
ALLOW_LOCAL_RUN, ENABLE_CLOUD_USERBOT, SURGICAL_MODE, ENABLE_AI_NEGOTIATION
```

## TypeScript Monorepos

### Root workspace (SalesCoach AI) — `apps/` + `packages/`
- **Package manager:** pnpm 10.33.2 · **Build:** Turborepo 2.10+ · **TypeScript:** 6.x
- `pnpm-workspace.yaml` globs `apps/*` and `packages/*` with dependency `overrides`
  (`@babel/core`, `js-yaml`, `multer`, `postcss`) for security pins.

| App | Stack | Purpose |
|-----|-------|---------|
| `@salescoach/api` | NestJS | REST API backend |
| `@salescoach/web` | Next.js + React | Dashboard frontend |
| `@salescoach/worker` | BullMQ + ioredis | Async job processing |

| Package | Purpose |
|---------|---------|
| `@salescoach/shared-types` | Zod schemas, shared types |
| `@salescoach/ui` | React component library |
| `@salescoach/config` | ESLint, Prettier, TSConfig |

### Second workspace — `salescoach-ai/`
Fully self-contained monorepo with its own `pnpm-workspace.yaml`, `turbo.json`, and
`apps/` (api, bot, web, worker) + `packages/`. Includes an MCP `server.ts` and a
`call-intel/*` pipeline (Fireflies + Gong → scoring queue). **Two distinct workspaces
exist — do not mix root `apps/` with `salescoach-ai/apps/`.**

### `marketing-os/`
Standalone Meta-OAuth app (independent of the pnpm workspaces): FastAPI `backend/`
(`main.py`, `db.py`) + Vite/React `frontend/`. Handles Meta app auth callbacks.

## Docker & Infrastructure

### `docker-compose.yml` (dev stack)
- **oisha** — main Python app (850M mem limit)
- **postgres:16** — SalesCoach DB
- **redis:7** — cache + BullMQ queue
- **minio** — S3-compatible object storage

### Deployment targets
| Target | Use |
|--------|-----|
| Hetzner VPS (`2.29.198.0`, systemd) | **Primary production** (`oisha.service`, `openclaw-gateway.service`, `hermes-gateway.service`) |
| Contabo VPS (`109.199.100.137`) | Decommissioned (former prod) |
| Oracle Cloud VM (`163.192.10.104`) | Decommissioned |
| Google Cloud Run / Cloud Build (`europe-west3`) | Legacy fallback |
| Web / API (`oisha.jonbranding.uz`) | Admin UI, webhooks, & remote MCP connectors |

## AI Providers

| Provider | Use | Config |
|----------|-----|--------|
| Claude CLI (`claude_max`) | Primary text/reply LLM (owner subscription) | `CLAUDE_CODE_OAUTH_TOKEN`, `CLAUDE_MAX_ENABLED`, `CLAUDE_MAX_DAILY_LIMIT` |
| Google Gemini (`gemini-3.8-flash`; `2.5-flash` retired) | Vision, audio/calls, failover | `GEMINI_API_KEY`, `GEMINI_*_MODEL` |
| Groq / Cloudflare / Ollama / Cerebras / SambaNova / Together / OpenRouter / NVIDIA / Mistral / HuggingFace | Free-tier router failover | provider `*_API_KEY` |
| OpenAI / Anthropic / DeepSeek | Paid fallback | `*_API_KEY`, `ENABLE_PAID_AI_FALLBACK` |
| AWS Bedrock (Claude) | Fallback | AWS credentials |
