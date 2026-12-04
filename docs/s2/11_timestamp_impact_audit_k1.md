# K1 — Timestamp Impact Audit, Bug Report & Proposed Migration Plan

**Status:** `READ-ONLY AUDIT — ZERO PRODUCTION CODE CHANGES APPLIED`  
**Date (UTC):** 2026-12-04  
**Root Cause (Proven in J2):** The MT5 Python API (`copy_rates_range`, `copy_rates_from_pos`, `symbol_info_tick`) returns `time` and `time_msc` as **pseudo-Unix epochs in broker server time**, NOT UTC. On `MetaQuotes-Demo`, server time is **`EET/EEST` (`Europe/Nicosia`, EU DST: `UTC+2` winter / `UTC+3` summer)**, proven by 7/7 independent US macro release anchors (`CPI/PPI/NFP`) and `3,030 / 3,030` exact OHLC overlap match with S1 `XAUUSD_M5_raw.csv`. Every component that called `datetime.fromtimestamp(mt5_epoch, tz=timezone.utc)` stamped broker server time with `+00:00` UTC — creating a systematic **`-3h` (EU summer) / `-2h` (EU winter)** clock shift in real UTC.

---

## 1. Complete Inventory of Affected Components (S1, S2 & Platform)

### 1.1 Platform Ingestion, DB, API & UI
| Layer | File & Line(s) | Current Behavior | Real UTC Shift | Impact |
| :--- | :--- | :--- | :--- | :--- |
| **MT5 Auto Bridge (candles)** | `tools/mt5_bridge/mt5_auto_bridge.py:278` | `datetime.fromtimestamp(int(row["time"]), tz=timezone.utc)` | `+2h` winter / `+3h` summer stamped as UTC | Live/backfilled MT5 candles stored 2–3h in the future in PostgreSQL `TIMESTAMPTZ` |
| **MT5 Auto Bridge (ticks)** | `tools/mt5_bridge/mt5_auto_bridge.py:242–251` | Converts `tick.time_msc` directly as UTC epoch ms | `+2h` winter / `+3h` summer stamped as UTC | Live tick timestamps shifted 2–3h vs real UTC (can also trigger freshness/future-timestamp validation errors) |
| **MT5 Candle Bridge** | `tools/mt5_bridge/mt5_candle_bridge.py:168` | `datetime.fromtimestamp(int(row["time"]), tz=timezone.utc)` | `+2h` winter / `+3h` summer stamped as UTC | Same 2–3h shift on bridged candles |
| **MT5 Quote Bridge** | `tools/mt5_bridge/mt5_quote_bridge.py:142, 259` | `mt5_epoch_ms_to_utc(int(tick.time_msc))` | `+2h` winter / `+3h` summer stamped as UTC | Same 2–3h shift on bridged quotes |
| **Backend Schemas & DB** | `backend/app/domains/market_data/schemas.py:73, 118` | Validates `tzinfo is not None` and normalizes to UTC trusting incoming `+00:00` | Propagates bridge offset verbatim | PostgreSQL `candles.timestamp` and `quotes.timestamp` store mis-labeled server time for MT5-ingested rows |
| **Frontend Market Terminal** | `frontend/src/MarketDataTerminal.tsx:337, 811, 1239` | `filterBySession(agg, sessionFilter)` & `fmtUtc(c.timestamp)` | Session filters (`Asia/London/NY/Overlap`) & UTC table labels shifted by `+2h/+3h` | Users filtering "London" or "NY" on MT5 candles actually view shifted real-UTC hours |
| **Frontend Chart** | `frontend/src/MarketChart.tsx:222, 557–560` | Displays `candle.timestamp` from API | Displays shifted `+2h/+3h` labels | Chart x-axis labels show broker server clock labeled as UTC |

### 1.2 S1 Dataset & S2 Research Engine (All UTC-Clock-Dependent Rules)
| Component / Rule | File & Line(s) | Configured Clock Rule | Actual Real-UTC Execution Under S1 CSV | Real UTC Shift |
| :--- | :--- | :--- | :--- | :--- |
| **S1 Raw CSV Loader** | `research/strategy_s2/data_loader.py:163, 174, 217, 228` | Reads `XAUUSD_M5_raw.csv` `time_epoch` verbatim as UTC | Raw `Europe/Nicosia` server time labeled `+00:00` | `-3h` summer / `-2h` winter |
| **Partition Boundaries** | `research/strategy_s2/data_loader.py:18–31` | `2025-06-20`, `2026-04-01`, `2026-08-01`, `2026-11-28` `00:00 UTC` | Cut at `21:00 UTC` (summer) / `22:00 UTC` (winter) of the preceding day | `-3h` (`36` M5 bars) / `-2h` (`24` M5 bars) |
| **`s2_a_trend_pullback` session** | `research/strategy_s2/library/s2_a_trend_pullback.json` | `07:00–17:00 UTC` | **`04:00–14:00 UTC` (summer) / `05:00–15:00 UTC` (winter)** — missed NY afternoon (`14:00–17:00 UTC`) and entered during late Asia | `-3h` summer / `-2h` winter |
| **`s2_b_pullback_window` session** | `research/strategy_s2/library/s2_b_pullback_window.json` | `07:00–17:00 UTC` | **`04:00–14:00 UTC` (summer) / `05:00–15:00 UTC` (winter)** | `-3h` summer / `-2h` winter |
| **`s2_c_session_breakout` windows** | `research/strategy_s2/library/s2_c_session_breakout.json` | Pre-session `01:00–07:00 UTC`; breakout `07:00–12:00 UTC` | Pre-session **`22:00–04:00 UTC`** (summer) / **`23:00–05:00 UTC`** (winter); breakout **`04:00–09:00 UTC`** (summer) / **`05:00–10:00 UTC`** (winter) | `-3h` summer / `-2h` winter |
| **`s2_d_range_reversion` windows** | `research/strategy_s2/library/s2_d_range_reversion.json` | `00:00–06:00` & `17:00–21:00 UTC` | **`21:00–03:00` & `14:00–18:00 UTC`** (summer); **`22:00–04:00` & `15:00–19:00 UTC`** (winter) | `-3h` summer / `-2h` winter |
| **Rollover Spread Tier (`2x`)** | `research/strategy_s2/validation/costs.py:34` | `hour >= 22 or hour < 1` | Applied to **`19:00–22:00 UTC`** (summer) / **`20:00–23:00 UTC`** (winter) instead of actual `21:00/22:00–01:00 UTC` rollover | `-3h` summer / `-2h` winter |
| **Calendar Close & Rollover Gap Rule** | `research/strategy_s2/data_loader.py:42–81` | Rollover `21:00–01:59`, close `21:55` | Evaluated on server-clock hours (`00:00–01:00` server rollover happened to fall inside `21:00–01:59` so B2 gap detection still matched, but `21:55` close fired at `18:55/19:55 UTC`) | `-3h` summer / `-2h` winter |
| **Regime Session Feature** | `research/strategy_s2/regime.py:27–40` | `ROLLOVER (22–01)`, `ASIA (01–07)`, `LONDON (07–12)`, `OVERLAP (12–17)`, `NY_LATE (17–22)` | Every regime session label shifted by `-3h` (summer) / `-2h` (winter) in real UTC | `-3h` summer / `-2h` winter |

---

## 2. Bug Report Summary

- **Bug ID:** `S2-BUG-TZ-001`
- **Severity:** **High** (affects all session-filtered strategies, rollover cost tiering, regime session classification, and MT5 bridge live/historical timestamps).
- **Root Cause:** MT5 Python API returns broker server epochs (`Europe/Nicosia` EET/EEST on `MetaQuotes-Demo`), which were converted via `fromtimestamp(..., tz=timezone.utc)` without subtracting the broker's DST-aware UTC offset.
- **Note on Multi-Client Portability:** Different MT5 brokers use different server timezones (most commonly `EET/EEST` with US DST or EU DST, or `UTC+0`). Hardcoding one broker's offset in the bridge would break other clients' brokers.

---

## 3. Proposed Migration Plan (NOT APPLIED — Awaiting Approval)

1. **MT5 Bridge Dynamic Offset Resolution (Client-Portable):**
   - In `tools/mt5_bridge/` (`mt5_auto_bridge.py`, `mt5_candle_bridge.py`, `mt5_quote_bridge.py`), detect the connected broker's live server-to-UTC offset dynamically at startup (`round((tick.time - time.time()) / 1800) * 1800` for live ticks, plus a configurable `MT5_SERVER_TZ` env var e.g. `Europe/Nicosia` or `EET_US_DST` for historical backfill `copy_rates_range`).
   - Add a unit test verifying round-trip conversion across both US and EU DST transition weekends.
2. **Database Backfill / Remediation (Separate Approved Migration):**
   - Tag existing MT5-bridged rows in PostgreSQL `candles` / `quotes` (or truncate & re-backfill from MT5 with the fixed bridge, since demo market-data tables are re-ingestible) so `TIMESTAMPTZ` contains verified true UTC.
   - No schema change required (`TIMESTAMPTZ` is already timezone-aware); frontend `MarketDataTerminal` and `MarketChart` will automatically display accurate UTC and session filters once DB rows are true UTC.
3. **S1 / S2 Research Data Handling:**
   - Keep `C:\xau-trading-data\XAUUSD_M5_raw.csv` immutable (preserving `MANIFEST_v1.2.1.sha256` reproducibility).
   - For Protocol v1.3, use the newly exported true-UTC H1/H4 files (`C:\xau-trading-data\mt5_xauusd\`) converted via verified `Europe/Nicosia → UTC`.
   - If the optional K2 corrected S2 replication is approved, apply `server_epoch_to_utc_epoch()` in-memory at load time via a new opt-in flag (keeping v1.2.1 behavior untouched for reproducibility).
