# Hetzner migration handoff

Updated: 2026-11-14. Source: owner instructions and Codex live checks.

- Target: `jon-ai-prod-01`, Hetzner project 16777879, server 176025899.
- IPv4: `2.29.198.0`; Helsinki CX23, Ubuntu 24.04, 2 vCPU / 4 GB / 40 GB.
- Approved cost: $8.39/month excluding VAT, including IPv4 and backups.
- Owner authorized migration of Oisha, Amina and Mrjon, SSH access recovery through Rescue, and management by other AI agents.
- Owner states Contabo was not his server and access was taken away. Do not treat it as an accessible migration source.

## Actual deployment state

### Verified update 2026-11-14

Rescue boot with `baxti-laptop-agents` public key succeeded. Created `deploy` account with public-key login and administrator sudo access (owner approved). `rtk ssh hetzner-oisha` now resolves to `deploy@2.29.198.0`; remote `id` and `sudo -n hostname` succeeded. Root still has the original mandatory first-login password change; use deploy.

Source archive of local HEAD `05ee0af2` uploaded/extracted to `/home/deploy/oisha-os`; local uncommitted changes were not included. Python venv and requirements installation completed. Installed python3-venv, build tools, git, ffmpeg, nginx, rsync. Local `.env` securely copied with mode 600; values never displayed. Presence-only check: BOT_TOKEN exists; API_ID, API_HASH, USERBOT_SESSION_STRING, TURSO_DATABASE_URL and GEMINI_API_KEY absent. No bot service started, no DNS cutover, no recovered Contabo state. Missing runtime configuration and Amina/Mrjon deployment state prevent claiming complete migration.

Earlier pending-access statements below are historical and superseded by this update.

Server purchase/creation verified. Application migration is NOT complete. SSH with the laptop key previously returned Permission denied. Remote key installation, service setup, data recovery, DNS cutover and application verification remain pending. Do not report bots live based on server creation.

## Local agent access

SSH alias `hetzner-oisha` is configured in `C:/Users/baxti/.ssh/config` using the existing laptop key. Agents on this Windows account can run `rtk ssh hetzner-oisha` after remote access is installed. The alias alone does not grant remote access. Never copy private keys into the repo or vault. Agents elsewhere need their own approved public keys.

## Next actions

1. Reconnect authenticated Hetzner browser session; last browser check was logged out, then browser debugger detached.
2. Add laptop public key to Hetzner and use Rescue to install authorized_keys on the normal disk; preserve disk data.
3. Verify SSH before claiming agent management works.
4. Recover source code and available state without exposing credentials. Inventory Amina and Mrjon runtime requirements.
5. Ensure old Telegram runtime cannot run concurrently before starting reused sessions.
6. Deploy, validate each service and perform DNS cutover only after readiness.


## Verified continuation 2026-11-14

SSH alias deploy and passwordless sudo verified again. No Oisha/Amina/Mrjon runtime services were running. Remote venv pip check passed. Presence-only runtime audit still reports BOT_TOKEN present and API_ID, API_HASH, USERBOT_SESSION_STRING, TURSO_DATABASE_URL, GEMINI_API_KEY absent. Installed /etc/systemd/system/oisha.service adapted to deploy and /home/deploy/oisha-os; systemctl read-back: loaded, inactive, disabled. No service enabled or started. Node, OpenClaw and Hermes commands not found on target. Repository contains deploy/openclaw configuration/workspace and deploy/hermes/SOUL.md; these are not proof of complete runtime recovery. Local data directory has multiple SQLite and historical VPS database candidates; none promoted to production or claimed current. Contabo not contacted. Owner authentication and three Gemini keys remain pending. Existing dirty lead-filter/test/handoff changes preserved; no code commit/push or DNS change.


## Verified deployment completion 2026-11-14 (Antigravity)

All three bots (Oisha, Mr.Jon, Amina) have been deployed, configured, and are active on Hetzner VPS (`jon-ai-prod-01`, `2.29.198.0`):

1. **System & Resources**:
   - 2GB swapfile created (`/swapfile`), RAM: 3.7GB + Swap 2GB (total virtual memory 5.7GB).
   - Node.js LTS upgraded to v24.22.3 (meets OpenClaw runtime requirement).
   - Python 3.12 virtualenvs isolated for `deploy` (Oisha) and `hermes` (Amina).
   - 104 SQLite / state database files synced from local `data/` to remote `/home/deploy/oisha-os/data/`.
   - Turso cloud DB connection verified: 79 persistent tables accessible.

2. **Bot 1: Oisha AI (`@jonairobot`, ID `8343217526`)**:
   - Service: `oisha.service` (alias `oisha-os.service`), User: `deploy`, Port: `8080`.
   - Status: `active (running)`.
   - Healthcheck `/healthz`: HTTP 200 OK (`{"status":"alive", ...}`).
   - Readycheck `/readyz`: HTTP 200 OK (`{"ready":true,"status":"degraded","checks":{"database":"ok","userbot":"authorized","amocrm":"connected","runtime":"vm_service"}}`).
   - Telethon userbot session connected without dual-instance conflicts.
   - Timers: `oisha-sales-hourly.timer` and `oisha-calls-report.timer` active and enabled.

3. **Bot 2: Mr.Jon AI (`@jon_clawbot`, ID `8465955571`)**:
   - Engine: OpenClaw `2026.11.3` on Node 24.
   - Service: `openclaw-gateway.service`, User: `deploy`, Port: loopback `127.0.0.1:18789`.
   - Status: `active (running)`.
   - Probe: `openclaw channels status --probe` -> `Telegram jonclaw: enabled, configured, running, connected, mode:polling, bot:@jon_clawbot, works`.

4. **Bot 3: Amina AI (`@amina_binti_sabot`, ID `9256147208`)**:
   - Engine: Hermes Agent (Hermes Gateway).
   - Service: `hermes-gateway.service`, User: `hermes`.
   - Status: `active (running)`.
   - Telegram connection: `Connected to Telegram (polling mode)`.

5. **Pending Owner-Side Actions**:
   - DNS cutover: Point `oisha.jonbranding.uz` -> `2.29.198.0` for inbound AmoCRM / Meta webhook delivery.
   - Distinct Gemini Keys: Replace current fallback keys with 3 dedicated Google AI Studio Gemini API keys when generated by owner.
