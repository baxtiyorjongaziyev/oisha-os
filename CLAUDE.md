# Oisha-OS — CLAUDE.md

## Project Overview

Oisha-OS is an autonomous internal management system ("Surgical COO") for Jon Branding
Agency. It manages AmoCRM leads, Telegram communications, finance ("Hisobchi"), Instagram/Meta
messaging, and team workflows through a fleet of AI-driven agents.

**Core persona:** Oisha — autonomous, authoritative, focused on operational precision.
Much of the codebase (comments, `AGENTS.md`, `DEV_LOG.md`, `.env.example`) is written in a
mix of **Uzbek and English** — this is expected, not noise.

> This repository is a **polyglot monorepo**. The primary system is a Python/asyncio
> Telegram + AmoCRM automation platform under `src/`. Alongside it live several
> TypeScript products (`apps/`, `packages/`, `salescoach-ai/`) and a marketing OAuth app
> (`marketing-os/`). Know which subsystem you are in before editing.

## Tech Stack (Python core)

- **Runtime:** Python 3.11 (Docker image is `python:3.11-slim-bookworm`), asyncio
- **Telegram:** Telethon (userbot) + aiogram / python-telegram-bot (admin & guest bots) + a
  Telegram-MCP approval gateway (`mcp` package)
- **AI:** Claude subscription (`claude_max` via `CLAUDE_CODE_OAUTH_TOKEN`) as owner-approved primary text LLM (`free_ai_router.py` & `business_reply/llm.py`), backed by Google Gemini (`google-genai`) for vision/audio/calls and a multi-provider free-AI router fronting Groq, Cloudflare Workers AI, Ollama, Cerebras, SambaNova, Together AI, OpenRouter, NVIDIA NIM, Mistral, HuggingFace, with OpenAI / Anthropic / DeepSeek as paid fallback (`ENABLE_PAID_AI_FALLBACK`)
- **Database:** Turso (libsql, remote) + SQLite (local fallback via `aiosqlite`)
- **CRM:** AmoCRM v4 REST API (+ Moizvonki call integration)
- **Sync / Integrations:** Airtable, Google Sheets/Drive/Calendar/Contacts, Instagram/Meta
  Graph API, DocuSign, Apollo, SMS Gateway (sms-gate.app)
- **API:** FastAPI + uvicorn (internal HTTP control plane, `src/api_server.py`)
- **Infra:** **Hetzner VPS (primary production, 2.29.198.0)**; Contabo VPS (`109.199.100.137`, sobiq prod) va Oracle Cloud VM (`163.192.10.104`) to'xtatilgan; Google Cloud Run / Cloud Build (legacy fallback)

## Commands

### Python testing / gates
```bash
# Fast gate tests (skip live API calls — this is the CI/preflight default)
SKIP_LIVE=1 python -m pytest -q

# Full run with coverage (as CI runs it)
pytest --cov=src --cov-report=xml

# Single test file
python -m pytest tests/test_api_server_security.py -v
```

### Security scan (must pass before every PR)
```bash
bandit -r src/ -ll -x src/services/debug/ --quiet
```

### Pre-flight checklist (run before every PR — see AGENTS.md)
```bash
SKIP_LIVE=1 python -m pytest -q --tb=short
bandit -r src/ -ll
```
> `AGENTS.md` Rule 4 requires the pre-flight scan without exclusions. The CI/security
> gate (above) additionally passes `-x src/services/debug/ --quiet`; keep them distinct.

### Run the Python app locally
```bash
# Requires a populated .env (copy from .env.example).
# .env.example ships ALLOW_LOCAL_RUN=0, which trips the Anti-Local Execution Lock
# in boot.py (the process exits before wiring services). To run on a dev machine:
#   1. Set ALLOW_LOCAL_RUN=1
#   2. Use a DEDICATED, non-production Telegram session (never the Hetzner-owned
#      USERBOT_SESSION_STRING) or you will invalidate prod with AuthKeyDuplicatedError.
ALLOW_LOCAL_RUN=1 python src/main.py
```

### TypeScript monorepo (root apps/ + packages/)
```bash
pnpm run build       # turbo build all
pnpm run dev         # turbo dev --parallel
pnpm run lint        # turbo lint
pnpm run test        # turbo test
pnpm run typecheck   # turbo typecheck
pnpm run format      # prettier
```

### Docker dev stack (Makefile helpers)
```bash
make up          # docker compose up postgres + redis + minio
make python-test # python -m pytest -q
```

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
deploy/ ops/ scripts/       # systemd units, watchdog, Oracle setup, CLI + pipeline scripts
marketing-os/               # Standalone Meta-OAuth app: FastAPI backend/ + Vite/React frontend/
apps/ packages/             # Root TypeScript monorepo (SalesCoach AI) — see below
salescoach-ai/              # Second, self-contained TypeScript monorepo (api/bot/web/worker)
```

## Architecture

### Agent Loop
```
Task → Planner (Gemini/free-AI) → Executor (tool_adapters) → Verifier → audit log
```
New agents standardise on `tool_registry.ToolResult` and route LLM calls through the
free-AI router so provider outages degrade gracefully.

### Multi-agent coordination
`AGENTS.md` is a live **agent coordination protocol** — multiple AI agents (Claude, Codex,
Gemini, etc.) collaborate on this repo. Read it before large changes: it defines file
ownership (`## Roles`), a `## Locks` section (one writer per file at a time), the pre-flight
checklist, commit/branch conventions, and a "Dead Files (don't touch)" list.

### Key subsystems
| Subsystem | Location | Role |
|---|---|---|
| MessageController | `controllers/message_controller.py` | Routes Telegram events to agents |
| Agent fleet | `src/agents/` | Sales, negotiation, PM, finance, support, research agents |
| Hisobchi (Finance) | `services/core/finance/` | Telegram-topic accounting + Google Sheets backend |
| CRM engine | `services/core/crm/` | AmoCRM sync, enrichment, cleanup, guard |
| Instagram/Meta | `services/core/instagram_agent.py`, `api/routes/instagram_routes.py` | DM/comment webhooks, weekly reports |
| Telegram MCP gateway | `services/core/telegram_mcp/` | Owner-approved Telegram tool mutations |
| EnterpriseReporter | `services/core/enterprise_reporter.py` | Daily plan + audit reports |
| Free-AI router | `services/utils/free_ai_router.py` | Multi-provider LLM failover |

### Runtime (important: Hetzner VPS is primary now)
- **Hetzner VPS (`2.29.198.0`)** — **primary production**. Runs `src/main.py` under systemd
  (`oisha.service`), owns the single userbot session (alongside `openclaw-gateway.service` / Mr.Jon
  and `hermes-gateway.service` / Amina). **Never run a parallel userbot locally** — it invalidates
  the Hetzner session with `AuthKeyDuplicatedError`. Set `ALLOW_LOCAL_RUN=0` unless you know what
  you're doing.
- **Contabo VPS (`109.199.100.137`)** — decommissioned (former prod; IP no longer owned by Jon Branding).
- **Oracle Cloud VM (`163.192.10.104`)** — decommissioned (services stopped and disabled).
- **Cloud Run / Cloud Build** — legacy fallback (`cloudbuild.yaml`, `scripts/entrypoint.sh`,
  `RUNNING_IN_CLOUD=True`).
- Runtime is auto-detected via `services/core/agent_runtime.py` (`resolve_runtime_mode`).

### FastAPI control plane
`src/api_server.py` exposes `app` and mounts routers from `src/api/routes/`. Health:
`GET /healthz` (+ `/health`) and `GET /readyz`. Other routers cover dashboards, telegram-mcp,
CRM, ERP, Instagram, chat widget, sales-quality, marketing.

### Telegram MCP approval gateway
Two local ports: upstream `127.0.0.1:8765/mcp`, owner-approval gateway `127.0.0.1:8766/mcp`.
`TELEGRAM_MCP_SESSION_STRING` must be a **dedicated** session, never equal to
`USERBOT_SESSION_STRING`. Read tools are automatic; every mutation is owner-approved via
Telegram. Neither port may be exposed publicly (Nginx).

### Database
- Primary: Turso — the connection layer reads `TURSO_DATABASE_URL` + `TURSO_AUTH_TOKEN`
- Local fallback: SQLite at `data/bot.db` (the default `Database()` path when Turso is
  unset). Note: `settings.DATABASE_URL` exists but is **not** used to pick the local file —
  the local DB is always `data/bot.db`.
- All writes go through `database_pool.py` — never open raw connections
- Schema: leads, daily_plans, job_traces, agent_state, tasks (incl. Frog fields), finance tables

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

## CI/CD

- **`test.yml`** — CI on `main`/PRs (path-filtered to `src/`, `tests/`, `requirements*`).
  Runs on the **self-hosted runner** (runner label `"oracle"` tarixiy; Hetzner'ga
  runner ko'chirilishi tekshirilmagan): bandit → `pytest --cov` → Codecov.
- **`oracle-deploy.yml`** — **primary production deploy workflow** (runner label
  `"oracle"` tarixiy; health-verified via `/readyz`, skips `chore(auto):` commits).
  Hetzner (`2.29.198.0`) da runner va Nginx/TLS to'liq moslanishi alohida tekshiriladi.
- Other workflows: `codeql.yml`, `gitleaks.yml`, `oisha-web.yml`, `userbot-vps.yml`,
  `generate-session.yml`/`verify-session.yml`, `mcp-diagnose.yml`, plus scheduled AmoCRM
  audits (`amocrm-*.yml`) and greetings (`juma-greeting.yml`, `qurbon-greeting.yml`).
- **Skip CI:** commit message containing `[skip ci]` or starting with `chore(auto):`.

## Guardrails

- `services/core/agent_policy.py` — blocks actions during quiet-hours
  (23:00–07:00 Tashkent), requires approval for destructive CRM actions
- `services/core/auto_reply_gate.py` — gates autonomous Telegram replies via
  `AUTO_REPLY_MODE` (off / shadow / vip_only / live / auto) plus a DB kill-switch.
  Default when unset is **shadow** (fail-safe: draft for Owner approval, never
  auto-send); shadow never auto-sends even on @mention. Private DMs are hard-blocked
  from auto-reply in the handler regardless of mode. (Note: `ENABLE_AUTO_REPLY` exists
  in settings but is not wired into this reply path.)
- `WHITELIST_IDS` / `OWNER_ID` — only whitelisted Telegram IDs get full agent capabilities
- Telegram MCP mutations are owner-approved; MCP ports stay private
- `src/services/debug/` — excluded from bandit, must NEVER be imported in production
- **O'zbekcha matn:** faqat ikki tirnoq ichida yoziladi; ASCII `'` so'z ichida taqiqlanadi (`'qo'ng'iroq'` SyntaxError beradi). `oʻ`/`gʻ` → `ö`/`ğ` yoki `ʻ` (U+02BB), tutuq → `ʼ` (U+02BC). Identifikator, email, teg, username — ASCII. Tekshiruv: `python scripts/check_uzbek_text.py --staged`. Batafsil: `.agents/skills/uzbek-text/SKILL.md`.
- **Code Mode:** Koʻp qadamli API/MCP operatsiyalarida yoki katta maʼlumotlar tahlilida ketma-ket tool chaqirib kontekst oynasini toʻldirmang; uning oʻrniga ixcham skript yozib (`execute`), lokal filtrlab faqat yakuniy natijani oling. Batafsil: `.claude/skills/code-mode/SKILL.md`.
- **Graphify (token tejash):** arxitektura, modul bogʻliqligi yoki chaqiruv zanjirini qidirishda `graphify-out/graph.json` mavjud boʻlsa, oʻnlab faylni oʻqishdan oldin `graphify query "<savol>" --budget 1500` yoki `graphify path "<A>" "<B>"` dan foydalaning; kod oʻzgarganda `graphify update .` (`0` LLM token) bilan yangilang.
- **Handoff (SHART VA MAJBURIY):** har bir AI agent (Claude, Codex, Gemini, Antigravity) oʻzi bajargan har qanday ishni foydalanuvchi eslatishini kutmasdan yakunda `docs/agents/handoff-log.md` oxiriga yozishi shart (sana/agent, bajarilgan ish, oʻzgargan fayllar, tekshiruv dalili, qolgan ish/bloker). Handoff yozilmagan ish tugallanmagan hisoblanadi.
- **Harness loop (majburiy):** har bir kod ishi Sync → Reja → Branch (`origin/main` dan) → Gate → PR → CI/Review loop → Merge → Post-merge → Handoff siklidan oʻtadi. Har push dan oldin `gh pr view --json state` — `MERGED` boʻlsa push qilinmaydi, yangi branch ochiladi. Merge dan keyin qolgan commitlar uchun `followup-pr.yml` avtomatik PR ochadi. Batafsil: `.agents/skills/harness-loop/SKILL.md`.
- Do not run a local userbot while Hetzner prod (`2.29.198.0`) owns the session (see Runtime)

## TypeScript Monorepos

### Root workspace (SalesCoach AI) — `apps/` + `packages/`
- **Package manager:** pnpm 10.33.2 · **Build:** Turborepo 2.10+ · **TypeScript:** 6.x
- `pnpm-workspace.yaml` globs `apps/*` and `packages/*` with dependency `overrides`
  (`@babel/core`, `js-yaml`, `multer`, `postcss`) for security pins.

| App | Stack | Purpose |
|-----|-------|---------|
| @salescoach/api | NestJS | REST API backend |
| @salescoach/web | Next.js + React | Dashboard frontend |
| @salescoach/worker | BullMQ + ioredis | Async job processing |

| Package | Purpose |
|---------|---------|
| @salescoach/shared-types | Zod schemas, shared types |
| @salescoach/ui | React component library |
| @salescoach/config | ESLint, Prettier, TSConfig |

### Second workspace — `salescoach-ai/`
Fully self-contained monorepo with its own `pnpm-workspace.yaml`, `turbo.json`, and
`apps/` (api, bot, web, worker) + `packages/`. Includes an MCP `server.ts` and a
`call-intel/*` pipeline (Fireflies + Gong → scoring queue). **Two distinct workspaces
exist — do not mix root `apps/` with `salescoach-ai/apps/`.**

### marketing-os/
Standalone Meta-OAuth app (independent of the pnpm workspaces): FastAPI `backend/`
(`main.py`, `db.py`) + Vite/React `frontend/`. Handles Meta app auth callbacks.

## Docker & Infrastructure

### docker-compose.yml (dev stack)
- **oisha** — main Python app (850M mem limit)
- **postgres:16** — SalesCoach DB
- **redis:7** — cache + BullMQ queue
- **minio** — S3-compatible object storage

### Deployment targets
| Target | Use |
|--------|-----|
| Hetzner VPS (`2.29.198.0`, systemd) | **Primary production** (`oisha.service`, `openclaw-gateway.service`, `hermes-gateway.service`) |
| Contabo VPS (`109.199.100.137`) | Decommissioned (former prod; DNS migration pending as of 2026-11-15) |
| Oracle Cloud VM (`163.192.10.104`) | Decommissioned |
| Google Cloud Run / Cloud Build (europe-west3) | Legacy fallback |
| Web / API (`oisha.jonbranding.uz`) | Admin UI & webhooks (Nginx/TLS Hetzner setup pending DNS switch) |

## AI Providers

| Provider | Use | Config |
|----------|-----|--------|
| Claude CLI (`claude_max`) | Primary text/reply LLM (owner subscription) | `CLAUDE_CODE_OAUTH_TOKEN`, `CLAUDE_MAX_ENABLED`, `CLAUDE_MAX_DAILY_LIMIT` |
| Google Gemini (`gemini-3.8-flash`; 2.5-flash yopilgan) | Vision, audio/calls, failover | `GEMINI_API_KEY`, `GEMINI_*_MODEL` |
| Groq / Cloudflare / Ollama / Cerebras / SambaNova / Together / OpenRouter / NVIDIA / Mistral / HuggingFace | Free-tier router failover | provider `*_API_KEY` |
| OpenAI / Anthropic / DeepSeek | Paid fallback | `*_API_KEY`, `ENABLE_PAID_AI_FALLBACK` |
| AWS Bedrock (Claude) | Fallback | AWS credentials |

## Development Notes

- New agents should return `tool_registry.ToolResult` for standardised output.
- Route LLM calls through `free_ai_router` and specify Gemini models explicitly
  (`gemini-3.8-flash`; `gemini-2.5-flash` is retired and returns 404).
- Database writes must go through `database_pool.py` — never open raw connections.
- Quiet-hours and approval gates must not be bypassed for CRM or Telegram actions.
- `src/services/debug/`, `src/agents/` internals, and any `src/legacy/` are treated as
  out-of-scope for refactors (see `AGENTS.md` → Dead Files).
- Shared files (`settings.py`, `context.py`, `boot.py`) are coordinator-owned — coordinate
  via `AGENTS.md` before editing.
- Use `pnpm`, never `npm`, in the TypeScript workspaces; keep the two workspaces separate.
- Branch naming: `feat/<desc>` or `fix/<desc>`. Commit style: `feat(scope): message`,
  `fix(scope): …`, `refactor(scope): …`.
- `DEV_LOG.md` and `AGENTS.md` track running history/coordination — skim them for context
  on recent work before starting.
- **Skills:** Telegram community/networking lidlarini CRM va Obsidianga sinxronlashda `.agents/skills/community-lead-sync/SKILL.md` hamda O'zbekiston soliq hisobotlari (JShDS 11101_20, Aylanma 10104_36, solishtirma va qaytarish) bo'yicha `.agents/skills/soliq-ops/SKILL.md` dan foydalaning.

- **Kod grafi (graphify):** "buni nima chaqiradi", "oʻzgartirsam nima buziladi" savollarida avval graf,
  aniq matn yoki fayl qidirishda `grep`. Graf faqat asosiy checkoutda turadi, worktree dan ham shu yoʻl ishlaydi:
  `G="$(git rev-parse --path-format=absolute --git-common-dir)/../graphify-out/graph.json"`, keyin
  `graphify affected "fayl.py" --graph "$G"` yoki `graphify explain "funksiya" --graph "$G"`.
  `graphify query` va `GRAPH_REPORT.md` koʻp token oladi, faqat keng arxitektura savolida ishlating.
  `$G` fayli yoki `graphify` boʻlmasa (yangi clone, bulut), graf qurmang, `grep` bilan davom eting.
  Graf eskirishi mumkin: natijani kodda tasdiqlang. Yangilash (LLM tokensiz, ~4 daqiqa): `main` dagi toza
  checkoutda `graphify update . --force`, soʻng `graph.json` ni asosiy checkoutga nusxalang.

## VS Code: uch agent

Ish boshida `AGENTS.md`, `.agents/LESSONS.md` (tasdiqlangan saboqlar), `docs/oisha-prd.md` va `docs/agents/three-agent-workflow.md` ni o'qing. Bir checkoutda bitta implementer yozadi; reviewer va analyst shu fayllarga yozmaydi.
