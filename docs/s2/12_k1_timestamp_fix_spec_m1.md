# M1 — K1 Timestamp Fix Specification & Test Plan (SPEC ONLY)

> **STATUS: `SPEC-ONLY COMPLETE (CLOSED)`**  
> **ZERO production code changes, ZERO branch creation (`fix/mt5-utc-timestamps` not created), and ZERO DB migrations.**  
> **Applies to:** Bug `S2-BUG-TZ-001` documented in `docs/s2/11_timestamp_impact_audit_k1.md`.

---

## 1. Branch & Deployment Governance

- **Target Branch (Not Created Yet):** `fix/mt5-utc-timestamps` branched cleanly from `main`.
- **No Merge Without Approval:** PR/review requires all unit, DST, NFP-anchor, and UI session-filter checks below to pass green plus explicit user sign-off.
- **No Unapproved Production Execution Changes:** Touches ONLY market-data ingestion (`tools/mt5_bridge/`), optional raw-epoch storage metadata, and tests. Does NOT alter `backend/app/domains/execution/`, `risk/`, `portfolio/`, or `research/strategy_s2/` frozen v1.2.1 files.

---

## 2. Technical Fix Design

### 2.1 Preserve Raw Broker Epoch Alongside Derived UTC
- In every bridge payload (`tools/mt5_bridge/mt5_auto_bridge.py`, `mt5_candle_bridge.py`, `mt5_quote_bridge.py`) and market-data ingestion schema (`backend/app/domains/market_data/schemas.py`):
  - **`timestamp` (`TIMESTAMPTZ`):** Verified **true UTC** (`+00:00`), derived by subtracting the broker server's DST-aware UTC offset from MT5's pseudo-Unix epoch.
  - **`broker_epoch_raw` (`BIGINT`, nullable for non-MT5 sources):** Exact unmodified `int(row["time"])` or `int(tick.time_msc)` returned by MT5, stored alongside `broker_server_tz` (e.g., `Europe/Nicosia`) so every timestamp conversion is 100% auditable and reversible.

### 2.2 `MT5_SERVER_TZ` Configuration & DST-Aware Offset Detection
- Add optional environment variable `MT5_SERVER_TZ` (supported values: IANA tz names such as `Europe/Nicosia`, `Europe/Athens`, `Etc/UTC`, or explicit rule `EET_US_DST` for brokers following US DST on UTC+2/+3).
- **Live Tick / Streaming Path (Dynamic Client-Portable Detection):**
  - At bridge startup (and refreshed hourly), compute live broker offset: `live_offset_sec = round((tick.time - time.time()) / 1800) * 1800` (snapped to 30-minute increments; reject if `|live_offset_sec| > 14 * 3600`).
  - If `MT5_SERVER_TZ` is configured, cross-check `live_offset_sec` against `MT5_SERVER_TZ` at current UTC time; log a loud warning if they disagree by `>= 3600s`.
- **Historical Backfill Path (`copy_rates_range`):**
  - Requires a DST-aware `MT5_SERVER_TZ` rule (never apply today's winter/summer offset retroactively across past DST transitions!).
  - Convert each historical bar `srv_ep` via `server_epoch_to_utc_epoch(srv_ep, tz_rule)` handling spring-forward and fall-back transition hours deterministically.

---

## 3. Verification & Test Plan (Must All Pass Before Merge)

1. **Unit Tests — 7 Verified NFP/CPI Macro Anchor Dates (`MetaQuotes-Demo`, `Europe/Nicosia`):**
   - Assert `server_epoch_to_utc_epoch()` maps:
     - `2024-03-12 14:30` (US CPI, US=EDT, EU=winter) → **`2024-03-12T12:30:00Z`**
     - `2024-03-14 14:30` (US PPI, US=EDT, EU=winter) → **`2024-03-14T12:30:00Z`**
     - `2023-03-14 14:30` (US CPI, US=EDT, EU=winter) → **`2023-03-14T12:30:00Z`**
     - `2024-11-01 14:30` (US NFP, EU=winter, US=EDT) → **`2024-11-01T12:30:00Z`**
     - `2023-11-03 14:30` (US NFP, EU=winter, US=EDT) → **`2023-11-03T12:30:00Z`**
     - `2025-07-03 15:30` & `2025-08-01 15:30` (US NFP, both DST) → **`12:30:00Z`**
     - `2024-12-06 15:30` (US NFP, both winter) → **`13:30:00Z`**
2. **Unit Tests — US & EU DST Transition Weeks:**
   - Verify zero duplicate timestamps, zero negative time steps, and exact 1-hour offset change on the last Sunday of March (`01:00 UTC`) and last Sunday of October (`01:00 UTC`) for `Europe/Nicosia`, and on the 2nd Sunday of March (`07:00 UTC`) and 1st Sunday of November (`06:00 UTC`) for `EET_US_DST`.
3. **Bridge Integration Tests:**
   - Assert live tick freshness check (`|now_utc - tick_utc| < 60s`) passes with zero false "future timestamp" rejections.
   - Assert `broker_epoch_raw` is preserved verbatim in ingested payloads.

---

## 4. Database Backup & Reversible Re-Backfill Plan (NO DB Migration Executed Now)

1. **Pre-Remediation Backup:**
   - Take full logical dump (`pg_dump -Fc -f backups/pre_tz_fix_YYYYMMDD.dump`) of the PostgreSQL database and verify restore integrity in a scratch DB before modifying any row.
2. **Reversible Re-Backfill Procedure:**
   - Rename/snapshot existing MT5-sourced rows (e.g., export to `backups/candles_pre_tz_fix.csv` + SHA-256) rather than irreversible in-place arithmetic.
   - Re-ingest MT5 candles using the fixed bridge (`MT5_SERVER_TZ=Europe/Nicosia`) so every row has verified `timestamp` (true UTC) and `broker_epoch_raw`.
   - **Rollback:** Truncate re-backfilled MT5 rows and restore `backups/pre_tz_fix_YYYYMMDD.dump` cleanly if any discrepancy appears.

---

## 5. Frontend Session-Filter & Chart Re-Check

After reversible re-backfill on a local/staging instance:
1. Open `MarketDataTerminal` (`frontend/src/MarketDataTerminal.tsx`) and verify `fmtUtc()` displays `12:30 UTC` (summer) / `13:30 UTC` (winter) on known NFP volatility spikes.
2. Test every session filter (`Asia 00–07`, `London 07–12`, `Overlap 12–16`, `NY 16–21 UTC`) against known London/NY open volatility candles.
3. Run `npm test` (`frontend/src/App.test.tsx`, `marketDataAnalytics.test.ts`) to confirm 100% green UI tests.
