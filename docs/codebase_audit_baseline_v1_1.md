# AI Gold Trading Bot — Full Codebase Audit Report

**Date:** 2026-12-10  
**Scope:** `c:\xau-trading-platform` (`backend/`, `frontend/`, `overview-react/`, `tools/mt5_bridge/`, `tools/data_ingest/`, `research/`, root scripts, Docker/nginx/env configs)  
**Reference:** **Trading Bot — Architecture Baseline v1** and `Trading_Bot_Architecture_Baseline_v1_1.pdf` (repo root, which explicitly supersedes v1 with Decision 15 and demo-scope clarifications).

> **Critical Findings at a Glance**
> 1. **No `random` / `Math.random()` fake market feeds exist in runtime code** — live quotes, candles, and MT5 account snapshots come from real MT5 reads.
> 2. **However, critical fabricated/static data IS actively served in runtime:**
>    - `backend/app/domains/strategy/services/s3e_live_evaluator.py` (L60-L67) uses **hand-invented logistic weights** falsely documented as calibrated on 2005–2025 data, plus a cherry-picked static backtest dict (L21-L58) that hides Trial #8's actual `"verdict": "FAIL_PRIMARY"` (`results/s3/trial8_s3e_long_only_ai/summary.json`, L80-L89).
>    - `overview-react/` (`overview-react/src/data/overviewData.js`, L1-L107) is a **100% static mock React app** (40 hardcoded fake candles, fake MT5 connected status, zero API calls).
>    - `frontend/src/App.tsx`, `frontend/src/S3EStrategyPanel.tsx`, and `frontend/src/AiBotLiveStudio.tsx` contain fake sparklines, fake portfolio allocation bars (`42/18/16/14/10%`), a fake local `if/else` AI chat, a Canva/Binance login screenshot patched with a black PNG box, projected `+$5,347` backtest returns, silently hardcoded `consent_acknowledged: true`, and Emergency Stop notices claiming MT5 closure when only local `paper_trades` rows are updated.
> 3. **Architecture vs. Baseline v1/v1.1:** All **6 Section 9 conflicts remain unresolved**, **0 of the 13 new baseline tables** exist in compliant form, the pure `risk/` and `execution/` services are **100% unwired**, and `tools/mt5_bridge/` has **zero** `order_send`, `orders_get`, `history_deals_get`, `symbol_info` specs, or `margin_mode` (hedging) checks.

---

## 1. Static, Random & Fake Data Audit

### 1.1 Random / Synthetic Generator Scan
- **Runtime `backend/app/`, `frontend/src/`, `tools/mt5_bridge/`:** **ZERO** `random`, `np.random`, `faker`, `Math.random()`, or synthetic tick/price generators. API failures do **not** fall back to fake market arrays.
- **`research/` and unit tests:** Deterministic RNG seeds (`20261128`, `20261206`) and synthetic generators exist **strictly inside offline statistical validation and unit tests** (bootstrap CIs, matched random-entry null controls, driftless random-walk selftest in `research/strategy_s2/validation/synthetic_selftest.py` L35-L161, and `MockAdvisorAdapter` in `research/strategy_s2/advisor/llm_adapter.py` L131-L161). Verified: **`backend/` imports zero modules from `research/` or `tools/`.**

### 1.2 CRITICAL — Fabricated / Misleading Static Data in Active Runtime

| Severity | Location | What Is Fake / Static / Misleading | Impact vs. Baseline v1 |
|---|---|---|---|
| **CRITICAL** | `backend/app/domains/strategy/services/s3e_live_evaluator.py` (L60-L67, L177-L186) | **Hand-invented "AI Meta-Labeler" weights** (`0.28, 0.22, 0.31, 0.14, 0.18, bias=-0.40`, threshold `0.402`) applied to unstandardized features, falsely labelled *"calibrated on 2005-2025"*. Cross-checking `research/strategy_s3/s3e_long_only_ai_metalabel.py` (L65-L75) and `s3d_h4_ai_metalabel.py` (L390-L413) proves those weights exist **nowhere** in `research/` or `results/` (research fits fold-specific standardized `(X - mean)/std` weights and never saves them). | Every live `ai_win_probability` is fabricated. |
| **CRITICAL** | `backend/app/domains/strategy/services/s3e_live_evaluator.py` (L21-L58) & `frontend/src/S3EStrategyPanel.tsx` (L152-L153, L203, L374-L380) | Static `S3E_RESEARCH_BENCHMARK` dict & hardcoded `"TRIAL #8 · PF 1.73"` badge **strip out** `"verdict": "FAIL_PRIMARY"`, `"G1_min_trades_300": false` (`232 < 300` trades, `43.1%` win rate vs `60–75%` gate), and `bear_market_2012_2015` (PF `0.797`) from `results/s3/trial8_s3e_long_only_ai/summary.json` (L45-L89). UI multiplies `riskUsd * 53.47` to show a green **`16Y SIM NET +$5,347`** projection. | Violates **Section 10** (release gates & honesty — never project/promise returns). |
| **CRITICAL** | `frontend/src/AiBotLiveStudio.tsx` (L197, L206, L228, L448) & `backend/app/api/routes/sessions.py` (L30) | **Silent consent bypass** (`consent_acknowledged: true` hardcoded in UI and defaulted to `True` in backend). UI says `"Start Live MT5 Session"` and `"Emergency Stop executed: kill flag set & positions closed"`, while `session_engine.py` (L287-L297) only closes local `paper_trades` rows and never touches MT5. | Violates **Sections 4, 5, 10** (explicit consent, honest status, real MT5 reconciliation). |
| **HIGH** | `overview-react/src/data/overviewData.js` (L1-L107, entire `overview-react/` folder) | **100% static placeholder app**: 40 hardcoded upward fake candles, hardcoded `'MT5 demo · connected (sample)'` green dot, `'0000.00'` prices, `'00:00 UTC'` timestamps, 4 fake signals, 4 fake strategies, dead buttons, zero API calls. | Entire prototype is static fake data. |
| **HIGH** | `backend/app/domains/strategy/services/paper_trading.py` (L125) | **Fabricated `profit_factor = 99.99`** sentinel whenever `gross_win > 0` and `gross_loss == 0`, plus local simulated P&L ignoring commission, swap, and slippage. | Violates **Decision #1 & Section 7** (MT5 broker deals are accounting truth). |
| **HIGH** | `backend/app/domains/strategy/services/s3e_live_evaluator.py` (L162-L168) | Silent fabricated indicator fallbacks when bar history is short: `h4_rsi14 or 50.0`, `d1_ema20 or d1_close`, `d1_atr14 = max(h4_atr14 * 2.5, 1.0)`. | Masks insufficient data with invented values. |
| **MEDIUM** | `frontend/src/App.tsx` (L894-L902, L938-L939, L1069-L1077, L1157-L1166) | **Decorative fake charts & metrics**: 2 hardcoded always-bullish SVG sparklines, 2 static green/amber status dots, hardcoded `"(100% Gold)"` paired with 5 invented allocation bars (`42% / 18% / 16% / 14% / 10%`). | Misleading static visuals on live dashboard. |
| **MEDIUM** | `frontend/src/App.tsx` (L749-L786, L985-L1050) | **Fake "Aurelia AI Chat & Bot Logs"**: 25-line local keyword `if/else` (`refresh`, `terminal`, `help`) writing ephemeral strings to React state — zero AI, zero backend, zero real bot logs. | Gimmick masquerading as live AI telemetry. |
| **MEDIUM** | `frontend/src/App.tsx` (L1373-L1387) & `frontend/src/style.css` (L220-L228) | Login left panel renders a 2.66 MB Canva/Binance mockup screenshot (`login-reference.png`, showing a Binance logo + fake login form) with a solid black PNG (`logo-cover.png`) pasted at `top: 0; left: 0` solely to hide the Binance logo. | Third-party mockup artifact in production login UI. |
| **MEDIUM** | `frontend/src/S3EStrategyPanel.tsx` (L73-L84, L148-L175) | Hardcoded `stopPts ?? 20` fallback, hardcoded `100` contract size, `Math.max(0.01, ...)` forcing min lot instead of refusing, and browser-only `localStorage` paper-trade logger (`"xau-s3e-paper-trades-v1"`). | Violates **Section 4** (refuse below min lot) & **Section 7** (entry costs). |
| **LOW** | `frontend/src/MarketDataTerminal.tsx` (L676-L681) | Theatrical fake `550ms` `"Analyzing..."` `setTimeout` spinner when `analyzeMarket()` is already computed synchronously in `useMemo`. | Cosmetic fake loading delay. |

### 1.3 Hardcoded Financial & Operational Defaults (Should Come from MT5 / DB Config)
- **Virtual capital & risk profiles hardcoded in multiple places:** `$10,000` default budget & `$500` min (`sessions.py:L26`, `paper_trading.py:L106`, `AiBotLiveStudio.tsx:L132`, `S3EStrategyPanel.tsx:L90`) — blocks small v1 budgets like `100 EUR` cited in Baseline Section 2; unversioned `RISK_PROFILES` dicts duplicated in `backend/app/domains/strategy/services/session_engine.py` (L35-L39) and `frontend/src/AiBotLiveStudio.tsx` (L170-L179).
- **Hardcoded XAUUSD sizing/floors:** `OZ_PER_LOT = 100.0`, `risk_pts = max(..., 1.50)`, `risk_usd = max(10.0, ...)`, `lots = max(0.01, round(...))` in `backend/app/domains/strategy/services/paper_trading.py` (L21-L22, L217-L219) instead of reading `mt5.symbol_info()` and using `backend/app/domains/risk/services/position_sizer.py`.
- **Hardcoded timestamp fallback in bridge:** `tools/mt5_bridge/mt5_auto_bridge.py` (L348) falls back to `datetime.now(timezone.utc)` if `p.time` is falsy on an open position.

---

## 2. What to KEEP (Garder)

These components are well-engineered, `Decimal`-safe, real-data driven, and align with Baseline v1/v1.1:

| Layer | Files / Modules | Why Keep |
|---|---|---|
| **Backend — Auth** | `backend/app/api/routes/auth.py`, `api/dependencies.py`, `domains/authentication/*` | Clean Argon2 + JWT + token versioning + constant-time login + advisory-locked admin bootstrap. *(Extend later for multi-client vs admin roles.)* |
| **Backend — Portfolio & Ledger** | `backend/app/api/routes/accounts.py`, `domains/portfolio/*` | Explicitly kept by Baseline §8/§9; strict `Decimal`, currency invariants, immutable append-only ledger with reversals. |
| **Backend — Market Data** | `backend/app/api/routes/market_data.py`, `domains/market_data/{models,repositories,services}/*` (excl. `mt5_account_snapshot.py` & `.bak`) | Clean candle/quote validation, freshness checks, DST-aware `broker_epoch_raw` storage, strong PostgreSQL tests. |
| **Backend — Risk Policy** | `backend/app/domains/risk/services/risk_policy.py` + tests | Explicitly kept by Baseline §9; pure DB-free `Decimal` logic (feed session budget as equity basis). |
| **Backend — Strategy Registry** | `domains/strategy/models/{strategy,strategy_version}.py`, `repositories/strategy*.py`, `services/strategy_service.py` | Clean strategy + immutable version model foundation. |
| **Backend — DB Core & Docker** | `infrastructure/database/{base,session}.py`, `backend/Dockerfile`, `docker-compose.yml`, `compose.production.yml` *(minor runtime extensions later)* | Clean async SQLAlchemy setup; hardened production Docker (`read_only`, `cap_drop: ALL`, loopback ports, dedicated `migrate` service). |
| **Frontend — Core Utilities** | `frontend/src/main.tsx`, `frontend/src/marketDataAnalytics.ts` *(isolate ad-hoc `analyzeMarket` score)*, `marketDataAnalytics.test.ts`, `frontend/Dockerfile*`, `package.json`, `tsconfig.json` | Pure, tested real-candle aggregation, indicators, integrity checks, and CSV export. |
| **Bridge — Timezone & Tests** | `tools/mt5_bridge/mt5_time.py`, `test_mt5_time.py`, `test_mt5_quote_bridge.py`, `tools/mt5_bridge/requirements.txt` | Battle-tested EU/US DST broker-epoch converter and transport security test suite. |
| **Research — Reusable S2 Core** | `docs/s2/01_strategy_definition_v1.schema.json`, `research/strategy_s2/{types,schema_validator,indicators,engine,regime}.py`, `validation/{metrics,simulator,controls,costs,trials_ledger,synthetic_selftest}.py`, `advisor/{sanitizer,ledger}.py`, `tests/*` | Directly solves two Baseline Section 11 open items: **Mode 1 constrained declarative strategy definition/validator** (no arbitrary code, mandatory stop-loss) and the **unified metrics module** (expectancy, PF, drawdown, scratch trades, block bootstrap CI). |
| **Research — Data Export** | `tools/data_ingest/export_mt5_xauusd_and_audit.py`, `tools/data_ingest/requirements.lock` | SHA-256 pinned offline MT5 historical export & data-integrity auditor. |
| **Baseline Doc & Git Config** | `Trading_Bot_Architecture_Baseline_v1_1.pdf`, `.gitignore`, `.gitattributes` | Authoritative v1.1 architecture spec (replaces v1). |

---

## 3. What to MODIFY (Modifier)

### 3.1 Backend — All 6 Frozen Section 9 Conflicts (Still Unresolved!)

1. **`backend/app/domains/execution/models/position.py` (L58-L64)** — Replace `ck_positions_stop_direction` (which forces buy SL below entry and blocks breakeven/trailing stops) with initial-stop direction + monotonic rule; add `session_id`, `mt5_position_id`, `opening_intent_id`, `close_reason`, `protection_status` (`unverified`/`confirmed`), entry/exit `cost_estimates` FKs, `actual_entry_cost`, `actual_exit_cost`.
2. **`backend/app/domains/risk/services/portfolio_risk.py` (L159-L162)** — Change `<= Decimal("0")` to `< Decimal("0")` so breakeven/profit-locked positions with zero estimated risk are accepted (never treated as "safe"); update `backend/app/domains/risk/tests/test_portfolio_risk.py` (L171-L177).
3. **`backend/app/domains/risk/services/position_sizer.py` (L93-L106)** — Switch `estimated_cost_per_lot` (currently documented as round-trip *including spread*) to `estimated_entry_cost_per_lot` (commission + slippage allowance, **excluding spread**). Keep volume flooring and min-lot refusal.
4. **`backend/app/domains/execution/services/position_calculator.py` (L94-L131)** — Demote `calculate_realized_pnl` explicitly to a sanity check (broker deals are accounting truth); keep `calculate_remaining_risk` aligned with `estimated_exit_cost_per_lot`.
5. **`backend/app/domains/strategy/models/strategy_signal.py` (L34-L38)** + `signal_evaluator.py`, `signal_service.py`, `signal_repository.py`, `schemas/strategy.py`, `configuration.py` — Replace the 4 `NOT NULL` SMA columns with `indicators` (`JSONB`), add `proposed_stop_loss` (`Numeric(20, 8)`) + `reason`, and generalize `configuration.py` beyond `moving_average_crossover` while keeping SMA as the pipeline test strategy.
6. **`backend/app/domains/execution/models/position_event.py` (L28-L32)** — Widen event types (broker SL/TP hit, reconciled, discrepancy, cost update) and add `source` (`platform`/`broker`), `deal_ticket`, and `intent_id`.

### 3.2 Backend — Session Engine, Bridge Routes, Worker & Metadata Drift
- **`backend/app/domains/strategy/models/trading_session.py`, `session_engine.py`, `backend/app/api/routes/sessions.py`** — Relocate into dedicated `domains/session/`:
  - Enforce all 9 states + **partial unique index** on `mt5_account_id` covering all 6 reserving states (currently `session_engine.py:L41` omits `HALTED` and `CLOSE_FAILED`!).
  - Use `Numeric(20, 8)` and `JSONB`; add `mt5_account_id`, `magic_number`, `risk_profile_id`, `strategy_version_id`, client consent record, dual start validation, 5m late-start `CANCELLED`, hedging-only check, foreign-position check, and separate row-locked `kill_flags` (Stop Bot vs Emergency Stop, session + platform scope).
  - Fix `consent_acknowledged` default (`False` / required), remove `DELETE /api/v1/sessions/paper-ledger` (`sessions.py:L58-L64`), and stop summing all `paper_trades` across sessions (`session_engine.py:L361-L365`).
- **`backend/app/main.py` (L20-L48)** — Replace the silent in-process `asyncio.create_task` loop (which swallows exceptions at `logger.debug`) with a proper single-writer-per-account serialized execution worker, priority Emergency Stop queue, and external heartbeat watchdog.
- **`backend/app/api/routes/mt5_bridge.py` (L181-L256) & `mt5_account_snapshot.py`** — Add `extra="forbid"`, `Numeric(20, 8)`, `JSONB`, `margin_mode`, account-ID redaction, and new endpoints for symbol specs, orders, positions, and deal history while keeping `require_mt5_bridge_token`.
- **`backend/app/api/routes/strategies.py` (L59-L119)** — Keep CRUD/version/signal routes; remove/quarantine `/paper/*` (especially `simulate-open` bypassing all risk/session checks) and fake `/s3e/live-evaluation`.
- **Alembic model registration** — Import all models in `domains/strategy/models/__init__.py` and `domains/market_data/models/__init__.py` so `backend/migrations/env.py` (L11-L15) stays in sync with `Base.metadata`.

### 3.3 Frontend — Align UI to Baseline v1/v1.1 & Fix Production Bugs
- **`frontend/nginx.conf` (L24) & `frontend/index.html` (L7-L16)** — **Production CSP bug:** `style-src 'self'; font-src 'self'` blocks the Google Fonts & Material Symbols links in `index.html`, causing broken icon text in production Docker. Self-host fonts/icons or replace Material Symbols with inline SVGs.
- **`frontend/src/App.tsx`** — Keep solid auth/validation/quote-polling core. Remove fake sparklines (`L894-L902`, `L1069-L1077`), fake allocation segment bar (`L1157-L1166`), hardcoded status dots (`L938-L939`), fake AI chat (`L749-L786`, `L985-L1050`), dead `activeNav === "execution"` (`L1274-L1288`), and `logo-cover.png` login hack (`L1373-L1387`). Fix mismatched nav labels (`L715-L717`) and add a persistent **Global Emergency Stop** + watchdog/discrepancy alert banner.
- **`frontend/src/AiBotLiveStudio.tsx`** — Refactor into a Baseline-compliant **Trading Sessions** view: add Mode 1/Mode 2, explicit client consent checkbox + Section 10 honesty disclosure, `"Estimated Risk"` labels everywhere, scheduled window + immutable end-of-session policy, all 9 session states (prominently flagging unresolved `HALTED`/`CLOSE_FAILED`), **explicit confirmation modal** on Emergency Stop, and API-loaded versioned `risk_profiles`.
- **`frontend/src/PositionsLogsPage.tsx`** — Keep real MT5 Positions & Audit Log viewer; remove `<PaperTradingPanel />` (`L176`) and `"Reset Paper Ledger"` (`L80-L98`, `L202-L210`); add `protection_status`, `order_intents`, `broker_deals`, and `reconciliation_runs` / `discrepancies` views.
- **`frontend/src/StrategyWorkspace.tsx`** — Generalize beyond SMA-only to display `indicators`, `proposed_stop_loss`, `reason`, and Mode 1 constrained strategy definitions.
- **`frontend/src/MarketDataTerminal.tsx` & `frontend/src/MarketChart.tsx`** — Remove theatrical 550ms `"Analyzing..."` delay (`L676-L681`), fix frozen `isWeekendClosed` `useMemo(..., [])` (`L662-L667`), clarify ad-hoc `"Aurelia Market Analysis"` vs real strategy signals, rename `"Interactive Bot Operations"` (`MarketChart.tsx:L368`) & `"Aurelia AI Insights"` (`L437`), and mute/remove default-ON oscillator SFX beeps.
- **`frontend/src/style.css`** — Remove `url("/login-reference.png")` (`L220`), `.visual-content { display: none; }` (`L226-L228`), and ~179/592 (~30%) unused CSS rules (legacy layout `L395-L1923` + dead AI cursor CSS `L4415-L4646`).
- **`frontend/vite.config.ts` (L26)** — Remove `**/backup_validation_*/**` once backup folder is deleted.

### 3.4 MT5 Bridge, Research & Env Configs
- **`tools/mt5_bridge/mt5_auto_bridge.py`** — **High-priority fixes + v1 adapter upgrade:**
  1. **Security bug (`L89-L92`, `L154-L166`, `L382`):** Validate `MT5_ACCOUNT_API_URL` in `validate_configuration()` (currently never validated — allows sending `X-MT5-Bridge-Token` over remote plaintext HTTP!) and validate `parsed.port`.
  2. **Fail fast on HTTP 3xx / 401** (`L276-L280`, `L317-L321`, `L383-L384`) instead of looping with warnings; port exponential backoff + pending-tick freshness/disconnect discard from `tools/mt5_bridge/mt5_quote_bridge.py`.
  3. **Weekend/stale tick crash bug (`L258-L260`):** Use `mt5_time.resolve_live_tick_utc()` instead of raw `detect_live_server_offset_sec()`.
  4. **Add missing Baseline v1.1 MT5 calls:** `acct.margin_mode` (hedging vs netting), full `mt5.symbol_info()` specs, `positions_get()` `identifier`/`comment`/`time_update`, `orders_get()`, `history_orders_get()`, `history_deals_get()`, worker heartbeats, and serialized `order_send` gateway adapter (demo-first).
- **`tools/mt5_bridge/mt5_candle_bridge.py` (L168) & `tools/mt5_bridge/mt5_quote_bridge.py` (L142)** — Either consolidate into `mt5_auto_bridge.py` and retire, or immediately fix `mt5_candle_bridge.py:L168` (treats MT5 broker-server epoch as raw UTC, corrupting timestamps!).
- **`research/strategy_s3/s3e_long_only_ai_metalabel.py` (L24-L53)** — If continuing S3-E research, extract shared helpers into `research/strategy_s3/common.py` (decoupling from rejected `s3a`/`s3d`) and fix bidirectional `in_pos` coupling (`L53, L88-L89`).
- **`.env.example` & `.env.production.example`** — Add missing `MT5_BRIDGE_TOKEN` (backend returns HTTP 503 if unset) and add templates for `.env.production.app.example` / `.env.production.migrate.example` referenced in `compose.production.yml:L28`. *(Verify local `.env.production.app` / `.env.production.migrate` before deploying — `MT5_BRIDGE_TOKEN` is missing in `.env.production.app` and `.env.production.migrate` has a short placeholder-like `DATABASE_URL`.)*
- **`.impeccable.md` (L21)** — Update or archive (still claims execution UI is permanently disabled).

---

## 4. What to DELETE or ARCHIVE (Supprimer)

### 4.1 Safe Immediate Deletions (Dead Files, Backups, Mockups, Superseded Artifacts)

| Category | Exact Paths | Reason |
|---|---|---|
| **Static Mock App** | `overview-react/` (entire directory, incl. `qa/` & `qa-screenshots/`) | 100% static mock data, zero API wiring, unused by Docker/CI. |
| **11 `.bak` Files** | `backend/app/domains/execution/models/position.py.bak-20261111-183054`<br>`backend/app/domains/execution/models/position_event.py.bak-20261111-183054`<br>`backend/app/domains/execution/models/position_event.py.bak-20261111-185518`<br>`backend/app/domains/market_data/services/candle_ingestion.py.before_isolation_fix.bak`<br>`backend/migrations/env.py.bak-20261111-183418`<br>`backend/migrations/versions/e7f2c9a41d60_create_execution_position_tables.py.bak-20261111-184719`<br>`backend/migrations/versions/e7f2c9a41d60_create_execution_position_tables.py.bak-20261111-185518`<br>`tools/mt5_bridge/mt5_quote_bridge.py.pre-422-diagnostic.bak`<br>`tools/mt5_bridge/mt5_quote_bridge.py.pre-timezone.bak`<br>`tools/mt5_bridge/mt5_quote_bridge.py.pre-url-security.bak`<br>`tools/mt5_bridge/test_mt5_quote_bridge.py.pre-url-security.bak` | Stale pre-fix backups (some missing security checks). |
| **Frontend Backups & Build Cache** | `frontend/backup_validation_20261113/`<br>`frontend/nginx.conf.backup-20261111-050214`<br>`frontend/tsconfig.tsbuildinfo` | Obsolete snapshots & committed TS build cache (add `*.tsbuildinfo` to `.gitignore`). |
| **Binance Mockup Assets** | `frontend/public/login-reference.png` (2.66 MB)<br>`frontend/public/logo-cover.png` | Canva/Binance screenshot with fake login form + black box hiding Binance logo. |
| **Dead Root Scripts / Dumps / Old PDF** | `apply_research_evaluation_patch.py`<br>`backend-baseline-results.txt` (2.27 MB)<br>`Trading Bot — Architecture Baseline v1.pdf` | Already-applied one-off patcher; stale Nov 28 pytest dump; PDF explicitly replaced by `Trading_Bot_Architecture_Baseline_v1_1.pdf`. |
| **Gimmick Utility** | `frontend/src/soundEffects.ts` *(optional: delete or default OFF)* | Oscillator audio beeps firing every 3s on price ticks by default. |

### 4.2 Remove / Replace Conflicting Runtime Paper-Trading & Fake-AI Subsystem
*(Coordinate with frontend refactor + an approved forward Alembic migration — do not delete already-applied Alembic revision files!)*
- `backend/app/domains/strategy/models/paper_trade.py` & `backend/app/domains/strategy/services/paper_trading.py` — Parallel float-based simulator bypassing risk/execution engines and violating broker-deal accounting truth.
- `backend/app/domains/strategy/services/s3e_live_evaluator.py` & `backend/tests/test_s3e_live_evaluator.py` — Fabricated logistic weights & misleading benchmark hiding `FAIL_PRIMARY`.
- `BotExecutionTraceRecord` (`bot_execution_traces` in `backend/app/domains/strategy/models/trading_session.py`, L38-L51) — Replace with structured append-only `session_transitions`, `intent_transitions`, `position_events`, `reconciliation_runs`, `discrepancies`.
- `frontend/src/PaperTradingPanel.tsx` & `frontend/src/S3EStrategyPanel.tsx` — Replace with real MT5 demo positions/deals and honest gate-status backtest reporting (zero projected dollar returns, zero `localStorage` fake trades).

### 4.3 Archive Out of Active Paths (Keep Read-Only Only If Preserving Research Provenance)
- Root S1-A audit scripts -> move to `research/archive/s1a/`: `build_s1a_annex_corrected.py`, `test_build_s1a_annex.py`, `build_s1a_sensitivity.py`, `test_build_s1a_sensitivity.py`.
- Completed one-off tools -> move to `tools/ops/` or `research/archive/`: `tools/mt5_bridge/rebackfill_mt5_timestamps.py`, `tools/data_ingest/fetch_dukascopy_xauusd_h1.py` *(note: currently clobbers `docs/s2/DATA_MANIFEST.sha256`)*.
- Rejected S3 trials: `s3d_v2_base_rate_metalabel.py` and `s3f_h4_pullback_reversion_ai.py` can be archived directly; `s3a_asian_breakout.py` and `s3d_h4_ai_metalabel.py` **only after** extracting shared helpers used by `s3e_long_only_ai_metalabel.py`.
- Rejected S2 library JSONs (`s2_{a,b,c,d}_*.json`) & one-off S2 calibration runners — keep archived read-only if preserving `MANIFEST_v1.*.sha256` verification.

---

## 5. What Is Still MISSING from Baseline v1 / v1.1

**0 of the 13 new database tables** exist in baseline-compliant form, and both `backend/app/infrastructure/broker/` and `backend/app/infrastructure/monitoring/` are empty directories today.

1. **Database Schema (13 new tables + 3 modified tables):** `mt5_accounts`, `risk_profiles` (versioned), compliant `trading_sessions` (with partial unique index on 6 reserving states), `session_transitions`, `kill_flags`, `order_intents`, `intent_transitions`, `cost_estimates`, `position_cost_allocations`, `broker_deals`, `reconciliation_runs`, `discrepancies`, `worker_heartbeats` — plus DB-level append-only permissions/triggers.
2. **Session Manager (`domains/session/`):** 9-state FSM, atomic account reservation/release, dual validation, 5m late-start cancellation, hedging-only check, foreign-position guard, Mode 1 grace period, weekend market-close exit.
3. **Execution Gateway & MT5 Adapter (`domains/execution/` + `infrastructure/broker/`):** Single serialized writer per MT5 account (Emergency Stop prioritized), row-locked kill-flag + intent creation, 10s expiry/timeout, strict `UNKNOWN` resolution across orders/positions/deals (60s -> `HALTED`, zero blind retries), broker-side SL re-read confirmation, circuit breakers, and simulated MT5 adapter for testing.
4. **Position Exit & Cost Accounting Services:** +1R 50% partial close, breakeven-plus-costs (+20% buffer) SL move after partial close confirmation, closed-candle monotonic trailing respecting MT5 stop/tick/freeze levels, cost-estimate hierarchy + FX conversion staleness guard + drift alerts, and `broker_deals` -> `ledger_entries` mirroring.
5. **Reconciliation & Watchdog (`infrastructure/monitoring/`):** Hybrid reconnect (`RUNNING -> HALTED -> RECONCILING`), 2m auto-resume conditions, outage signal discard, independent heartbeat watchdog, and live drift auto-pause.
6. **Approved v1 Strategy & Mode 1 Rule Engine:** No strategy has passed Section 10 release gates yet (S2-A..D and S3-A/D/E/F all failed or are inconclusive; S3-E has `N=232 < 300`, `43.1%` WR, zero demo forward test). Promote `research/strategy_s2/`'s `schema_validator` + `metrics` as the foundation for Mode 1 and unified evaluation.

---

## 6. Recommended Next Steps (Order of Execution)

1. **Phase 0 — Immediate Hygiene & Honesty Cleanup (Low Risk):** Delete `overview-react/`, all 11 `.bak` files, `frontend/backup_validation_20261113/`, Binance login PNGs, `apply_research_evaluation_patch.py`, `backend-baseline-results.txt`, and superseded v1 PDF; fix the `mt5_auto_bridge.py` security/AUTO-TZ bugs, `mt5_candle_bridge.py` UTC bug, and `nginx.conf` CSP bug; remove fake UI widgets/sparklines/chat and fake S3-E weights & projected dollar returns.
2. **Phase 1 — Baseline Section 11 Specs & Schema Approval:** Write the exact column/constraint schema spec for the 13 new + 3 modified tables, fix the 6 Section 9 conflicts (`position.py`, `position_event.py`, `portfolio_risk.py`, `position_sizer.py`, `position_calculator.py`, `strategy_signal.py`), and retire `paper_trades` / `bot_execution_traces` via an approved migration.
3. **Phase 2 — Core Engine on Simulated MT5 Adapter:** Implement `domains/session/`, `domains/execution/` gateway + order intents, row-locked kill flags, stop/cost managers, and full state-machine tests against a simulated MT5 adapter.
4. **Phase 3 — Real MT5 Demo Gateway, Reconciliation & Failure Drills:** Extend `tools/mt5_bridge/` with `order_send`, `orders_get`, `positions_get`, `history_deals_get`, `symbol_info`, `margin_mode`, and watchdog heartbeats; run disconnect, `UNKNOWN`, and gap-through-stop drills on an MT5 demo account.
5. **Phase 4 — Validated Strategy & 4–8 Week Demo Forward Test:** Develop and validate a strategy that passes every Section 10 release gate before any real client onboarding.
