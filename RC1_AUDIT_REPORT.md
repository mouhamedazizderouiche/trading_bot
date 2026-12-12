# XAU TRADING PLATFORM — BUYER RELEASE CANDIDATE 1 (RC1) AUDIT REPORT

**Date:** 2026-12-10  
**Target:** `c:\xau-trading-platform` (Local Self-Hosted Windows + MetaTrader 5 Distribution)  
**Release-Readiness Verdict:** **`CONDITIONALLY READY FOR DEMO DISTRIBUTION`**

---

## 1. Repository Architecture

- **Backend (`backend/app/`):** FastAPI async service (`uvicorn`), PostgreSQL 16 (`SQLAlchemy` + `asyncpg`), 15 linear Alembic migrations (`daaf02960690` → head `b1c2d3e4f5a6`), Argon2id + HS256 JWT authentication (`token_version`-backed), Decimal risk sizer (`position_sizer.py`), SSE live market broadcaster (`live_stream.py`), and Mode 2 autonomous execution engine (`auto_trading_engine.py`, 5s background worker).
- **Frontend (`frontend/src/`):** React 18 + TypeScript + Vite SPA (`lightweight-charts`, authenticated `fetch` SSE stream, Mode 2 Live Studio, Market Terminal, Positions & Audit Logs, Historical Ledgers, Security panel).
- **MT5 Local Bridge (`tools/mt5_bridge/mt5_auto_bridge.py`):** Zero-config Windows bridge attaching to the user's open MetaTrader 5 terminal, auto-detecting Gold symbols (`XAUUSD*`, `GOLD*`), streaming ticks/candles/account snapshots/deals, and executing serialized `mt5.order_send` OPEN/CLOSE intents.
- **Container & Windows Launchers:** `docker-compose.yml` (loopback-bound Postgres `:5433`, Backend `:8000`, Frontend `:5173`), `compose.production.yml` (hardened non-root containers + Nginx `:8088`), `start_bot.bat`, and `stop_bot.bat`.

---

## 2. Files Inspected

- **Backend:** `backend/app/main.py`, `backend/app/api/dependencies.py`, `backend/app/api/routes/{auth,accounts,market_data,mt5_bridge,sessions,strategies}.py`, `backend/app/domains/authentication/{bootstrap_admin.py,models/admin_credential.py,schemas.py,services/security.py,services/password_policy.py}`, `backend/app/domains/execution/{models/v1_models.py,services/auto_trading_engine.py}`, `backend/migrations/{env.py,versions/b1c2d3e4f5a6_architecture_baseline_v1_1_schema.py}`, `backend/Dockerfile`, `backend/.dockerignore`, `backend/requirements.txt`.
- **MT5 Bridge:** `tools/mt5_bridge/{mt5_auto_bridge.py,mt5_time.py,mt5_quote_bridge.py,mt5_candle_bridge.py,requirements.txt,test_mt5_time.py,test_mt5_quote_bridge.py}`.
- **Frontend:** `frontend/package.json`, `frontend/index.html`, `frontend/nginx.conf`, `frontend/.dockerignore`, `frontend/src/{App.tsx,App.test.tsx,PositionsLogsPage.tsx,MarketChart.tsx,MarketDataTerminal.tsx,AiBotLiveStudio.tsx,StrategyWorkspace.tsx,marketStream.ts}`.
- **Packaging & Root:** `docker-compose.yml`, `compose.production.yml`, `.env.example`, `.env.production.example`, `.gitignore`, `start_bot.bat`, `stop_bot.bat`, `README.md`.

---

## 3. Changes Made (Incremental & Tested)

1. **K2 / K6 — Execution Safety & Recovery (`auto_trading_engine.py`, `mt5_bridge.py`, `mt5_auto_bridge.py`):**
   - Added live spread (`<= $0.60`) and daily rollover (`21:00–23:00 UTC`) guards in **both** backend (`check_market_entry_guards`) and bridge (`poll_and_execute_intents`, plus `expires_at` re-check before `mt5.order_send`).
   - Enforced strict `margin_mode == "hedging"` (stopped coercing `"unknown"` margin mode to `"hedging"` in bridge & backend) and expanded foreign Gold position detection to `XAUUSD*` and `GOLD*`.
   - Hardened `stop_mode2_session`: expires all `INTENT_RECORDED` open intents immediately, scopes snapshot lookup to the session's `(login, server)`, checks snapshot freshness (`<= 60s`) and in-flight intents, and refuses to mark `COMPLETED` if MT5 state is unverified.
   - Hardened `claim_pending_mt5_intents`: checks `kill_flags` and `session.state == "RUNNING"` before claiming any `open` intent (eliminates race condition after Emergency Stop).
   - Added stale `SENDING`/`ACCEPTED`/`UNKNOWN` intent reconciliation (`> 45s`) against live MT5 positions & broker deals, bounded close retry escalation to `CLOSE_FAILED` (max 5 attempts/ticket), and live broker-side SL verification (emergency-closes any naked position with `sl <= 0`).
   - Added 3-attempt retry with backoff on `_report_intent_result` in `mt5_auto_bridge.py`, used `live_pos.symbol` tick on closes, fixed misleading "read-only" docstring, and added URL validation for `MT5_INTENT_RESULT_BASE_URL`.
2. **K3 — MT5 Timezone Hardening (`mt5_auto_bridge.py`, `PositionsLogsPage.tsx`):**
   - Replaced crash-prone direct `detect_live_server_offset_sec` call in `AUTO` mode with `resolve_live_tick_utc(...)` (safe weekend/stale tick fallback).
   - Recorded actual effective TZ (`effective_candle_tz` / `tz_mode`) in `broker_server_tz` instead of misleading `"AUTO"`.
   - Expanded `mt5.history_deals_get` upper window from `+4h` to `+14h`.
   - Normalized `fmtUtc()` in `PositionsLogsPage.tsx` via `new Date(iso).toISOString()` before appending `"UTC"`.
3. **K4 — Windows Launcher Hardening (`start_bot.bat`, `stop_bot.bat`, `.env.example`):**
   - Added `MT5_BRIDGE_TOKEN` to `.env.example`.
   - Upgraded `start_bot.bat`: checks Docker CLI & daemon, preserves existing `.env`, restricts first-run `.env` ACLs (`icacls`), validates required keys without printing secrets, waits for `pg_isready`, **aborts on failed `alembic upgrade head`**, runs one-time `bootstrap_admin` if no admin exists, verifies Backend `/health` and Frontend HTTP 200 before reporting success, checks MT5 process without assuming install path, and explicitly distinguishes **Started (MT5 connected)** vs **Started (MT5 disconnected)** vs **Failed to initialize**.
   - Upgraded `stop_bot.bat` to terminate only `mt5_auto_bridge.py` (never unrelated Python processes).
4. **K5 — Customer Security (`auth.py`, `App.tsx`, `.dockerignore`):**
   - Added `POST /api/v1/auth/logout` incrementing `AdminCredential.token_version` to revoke JWTs server-side on sign-out, wired into `App.tsx` `handleLogout()`.
   - Added `*.bak*`, `*.backup-*`, `backup_validation_*/` to `backend/.dockerignore` and `frontend/.dockerignore`.
5. **K7 / K8 / K9 — Tests, Documentation & Clean RC1 Archive:**
   - Added `backend/tests/test_execution_guards.py` and `tools/mt5_bridge/test_rc1_timezone_and_safety.py`.
   - Wrote full 14-section `README.md` with accurate `bootstrap_admin` onboarding and explicit trading risk disclosure.
   - Built clean 197-file `dist_rc1/xau-trading-platform-rc1.zip` and `dist_rc1/RC1_SHA256_MANIFEST.txt`.

---

## 4. Files Modified / Added

- **Modified:**
  - `backend/app/domains/execution/services/auto_trading_engine.py`
  - `backend/app/api/routes/mt5_bridge.py`
  - `backend/app/api/routes/auth.py`
  - `backend/.dockerignore`
  - `frontend/src/App.tsx`
  - `frontend/src/PositionsLogsPage.tsx`
  - `frontend/.dockerignore`
  - `tools/mt5_bridge/mt5_auto_bridge.py`
  - `.env.example`
  - `.gitignore`
  - `start_bot.bat`
  - `stop_bot.bat`
  - `README.md`
- **Added:**
  - `backend/tests/test_execution_guards.py`
  - `tools/mt5_bridge/test_rc1_timezone_and_safety.py`
  - `RC1_AUDIT_REPORT.md`
  - `dist_rc1/xau-trading-platform-rc1.zip` *(gitignored build output)*
  - `dist_rc1/RC1_SHA256_MANIFEST.txt` *(gitignored build output)*

---

## 5. Security Findings (K5)

- **Resolved in RC1:** Server-side JWT revocation on logout (`POST /api/v1/auth/logout`), `MT5_INTENT_RESULT_BASE_URL` HTTPS validation, `.env` Windows ACL restriction (`icacls`), `.dockerignore` exclusion of `.bak*` files.
- **Open / Architectural Constraints (Documented in `README.md`):**
  - **[CRITICAL for SaaS / Acceptable for Local Single-User]:** Architecture is strictly single-tenant (`admin_credentials.id = 1`, single `MT5_BRIDGE_TOKEN`). **Must NOT be deployed as a shared multi-customer hosted SaaS.**
  - **[HIGH for Remote Exposure]:** No TLS/HTTPS termination in `compose.production.yml` / `nginx.conf` (loopback-bound `127.0.0.1` only), and no in-app brute-force rate limiter on `/api/v1/auth/login` when running without Nginx.
  - **[MEDIUM]:** `frontend/nginx.conf` CSP (`style-src 'self'; font-src 'self'`) blocks Google Fonts and inline `style={{...}}` props in production Nginx mode; `sessionStorage` JWT storage (mitigated by zero `dangerouslySetInnerHTML`); legacy `/api/v1/strategies/paper/*` routes still mounted against dropped `paper_trades` table.

---

## 6. Timezone Findings (K3)

- **Canonical Convention:** All PostgreSQL timestamps (`timestamptz`), API responses, session windows, and rollover guards (`21:00–23:00 UTC`) are **UTC**.
- **Fixed in RC1:** Eliminated `AUTO`-mode bridge crash on weekend/stale ticks (`resolve_live_tick_utc`), fixed false `"AUTO"` provenance in `broker_server_tz`, expanded `history_deals_get` window to `+14h`, normalized `PositionsLogsPage.tsx` UTC rendering.
- **Remaining Known Limitations:**
  - Default `MT5_SERVER_TZ` remains `Europe/Nicosia` (EU DST) — buyers on US-DST or UTC brokers must set `MT5_SERVER_TZ` in `.env` (documented in `README.md` Section 5).
  - Autumn DST fall-back ambiguous 1-hour overlap collapses to `fold=0` (`UTC+3`) in `mt5_time.py`.
  - Legacy unused scripts (`mt5_quote_bridge.py`, `mt5_candle_bridge.py`) do not perform server-TZ conversion (not invoked by `start_bot.bat`).

---

## 7. Execution Safety Findings (K2 & K6)

- **Fixed in RC1:** Dual-layer spread (`$0.60`) + rollover (`21:00–23:00 UTC`) entry guards; `stop_mode2_session` open-intent cancellation & snapshot-freshness gate; claim-time `kill_flags` + `RUNNING` check; stale `SENDING`/`UNKNOWN` intent reconciliation (`> 45s`); bounded close retries escalating to `CLOSE_FAILED`; live broker-side SL check emergency-closing naked positions; strict `hedging`-only enforcement; `XAUUSD*`/`GOLD*` foreign-position check; 3x ack retry on bridge.
- **Remaining Known Limitations:**
  - No `REAL`-account block in `start_mode2_session` (demo-first warning is enforced via consent & documentation).
  - `mt5_auto_bridge.py` uses hardcoded `deviation=30` rather than `profile.max_slippage_points` / `entry_price_ref` drift check.
  - `ReconciliationRunRecord` / `DiscrepancyRecord` tables are not yet populated on startup; reconciliation runs inside the 5s tick loop once a fresh MT5 snapshot arrives.

---

## 8. Windows Launcher Findings (K4)

- Verified via static inspection of `start_bot.bat` and `stop_bot.bat`:
  - Docker CLI & daemon checked before proceeding.
  - Existing `.env` preserved; first-run secrets generated via .NET `RandomNumberGenerator` and ACL-restricted via `icacls`; zero secrets echoed.
  - `alembic upgrade head` failure aborts immediately (`exit /b 1`).
  - Backend `/health` and Frontend `http://127.0.0.1:5173` verified HTTP 200 before success message.
  - Three distinct outcomes reported: Started (MT5 connected), Started (MT5 disconnected), or Failed to initialize.
  - `stop_bot.bat` filters strictly by `CommandLine -like '*mt5_auto_bridge.py*'` (never kills unrelated Python processes).
- **Not Yet Executed:** Clean-machine Windows VM extraction and first-run `start_bot.bat` execution (manual test required before live distribution).

---

## 9. Test Results (K7 — Independently Executed)

| Category | Scope | Command / Method | Result |
|---|---|---|---|
| **Unit Tests (Backend)** | Risk sizer, portfolio risk, execution guards (`backend/tests`, `backend/app/domains/risk/tests`) | `.venv\Scripts\python.exe -m pytest ...` | **76 passed** (verified) |
| **Unit Tests (MT5 Bridge)** | `test_mt5_time.py`, `test_mt5_quote_bridge.py`, `test_rc1_timezone_and_safety.py` | `.venv\Scripts\python.exe -m pytest ...` | **43 passed, 20 subtests passed** (`119` total with backend) |
| **Unit Tests (Frontend)** | `App.test.tsx`, `marketDataAnalytics.test.ts` | `docker compose exec -T frontend npm test` | **17 / 17 passed** |
| **Frontend Production Build** | TypeScript + Vite bundle | `docker compose exec -T frontend npm run build` | **PASS** (`1.96s`) |
| **Database Migrations** | Alembic current vs head | `docker compose exec -T backend alembic current` / `heads` | **PASS** (`b1c2d3e4f5a6 (head)`) |
| **API Health Check** | Live container `/health` | `Invoke-RestMethod http://127.0.0.1:8000/health` | **PASS** (`{"status":"ok"}`) |
| **Package Integrity** | RC1 zip exclusion & SHA-256 verification | Python zipfile audit + SHA-256 manifest | **PASS** (`197` files, `0` forbidden files) |
| **Manual Windows Clean-Install Test** | Fresh Windows PC/VPS extraction + `start_bot.bat` + `bootstrap_admin` | Not executed in this session | **PENDING MANUAL TEST** |
| **Broker Demo E2E Recovery Test** | Live MT5 demo disconnect/restart/SL-strip simulation | Not executed in this session | **PENDING MANUAL DEMO TEST** |

---

## 10. Outstanding Risks

1. **Strategy Profitability:** The built-in M5/M15 intraday rule is **not proven profitable** (`PF < 1.0` historically), and H4 S3-E failed pre-registered confirmation (`DSR = 0.886 < 0.95`). Customers must treat this as a **demo evaluation / execution platform**, not a proven profit generator.
2. **Clean-Machine Windows Install Unverified Live:** `start_bot.bat` / `stop_bot.bat` were statically verified but have not been run from scratch on a clean Windows machine.
3. **Single-Tenant Local Only:** Must never be exposed publicly or shared across multiple customers.
4. **Legacy Dead Code Present:** Unused `paper_trades` routes (`strategies.py:67-118`) and legacy `mt5_quote_bridge.py` / `mt5_candle_bridge.py` remain in the repo (documented in K1; preserved to avoid unintended churn).

---

## 11. Distribution Contents (K9)

- **Archive:** `dist_rc1/xau-trading-platform-rc1.zip` (`2,997,696` bytes, `197` files)
- **Included:** `backend/`, `frontend/`, `tools/mt5_bridge/`, `docker-compose.yml`, `compose.production.yml`, `.env.example`, `.env.production.example`, `.gitignore`, `.gitattributes`, `start_bot.bat`, `stop_bot.bat`, `README.md`.
- **Excluded (Verified 0 Matches):** `.env`, `.env.production*`, `.venv*`, `__pycache__`, `*.pyc`, `node_modules/`, `dist/`, `.vite/`, `*.bak*`, `*.backup-*`, `backup_validation_*/`, `backups/`, `qa-screenshots/`, `overview-react/`, `research/`, `results/`, `docs/`, root research scripts, and PDFs.

---

## 12. SHA256 Manifest Location

- **Manifest:** `dist_rc1/RC1_SHA256_MANIFEST.txt` (`198` entries: archive hash + all `197` packaged files)
- **RC1 Archive SHA-256:** `f726a7c9af5b6ef523b2a66ab1823b3393710d691de203fe723e447c47363e60`

---

## 13. Exact Instructions for a Clean Windows Installation

1. Extract `xau-trading-platform-rc1.zip` to `C:\xau-trading-platform\`.
2. Verify archive hash against `dist_rc1/RC1_SHA256_MANIFEST.txt`.
3. Install **Docker Desktop** (start and wait for *Engine running*), **Python 3.11+** (*Add to PATH*), and **MetaTrader 5**.
4. Open MetaTrader 5, log into a **Hedging Demo** account, add `XAUUSD` (or broker Gold symbol) to Market Watch, and enable **Algo Trading** (green toolbar icon).
5. Double-click **`start_bot.bat`** — complete the one-time interactive `bootstrap_admin` prompt when shown.
6. Sign in at **`http://localhost:5173`**, verify **`XAUUSD LIVE`** and **`MT5 feed live`**, and test on Demo only.
7. Stop safely via **Stop Bot (Close All)** in the UI, then double-click **`stop_bot.bat`**.

---

## 14. Explicit Release-Readiness Verdict

### **`CONDITIONALLY READY FOR DEMO DISTRIBUTION`**

The platform is structurally sound for **local, single-customer Windows Demo distribution** once a manual clean-machine Windows install test and live MT5 demo reconnect/close verification are completed. It is **NOT** ready for live real-money trading validation because the built-in strategy has no validated positive edge and clean-VM/live-demo recovery tests remain pending.
