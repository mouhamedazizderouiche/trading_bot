# Stage S2 / Protocol v1.3 — XAUUSD Data Acquisition & Cost Specification (F3, Revised per J1–J4)

**Status:** `OPTION B APPROVED & EXPORTED (J1–J3 COMPLETE; NO AWS USED; ZERO VALIDATION/OOS CONTACT)`  
**Primary Source:** Own MT5 Demo Terminal (`MetaQuotes-Demo`, symbol `XAUUSD`, asserted `point_size = 0.01`, `digits = 2`, `contract_size = 100`).  
**Storage:** Strictly outside git under `C:\xau-trading-data\mt5_xauusd\`. Hashes frozen in `docs/s2/DATA_MANIFEST.sha256`.  
**Optional Later Cross-Check (Not Used Now):** Dukascopy AWS S3 (`s3://cfg-public-proper-wallaby/`) only if H1 passes Protocol v1.3. Any Dukascopy-derived results remain strictly `RESEARCH ONLY` (commercial/client use requires provider written confirmation or licensed/own-broker re-validation).

---

## 1. J1 Exported Datasets & Integrity

- **H1 Export:** `C:\xau-trading-data\mt5_xauusd\xauusd_h1_mt5_20040611_20250619_utc.csv` (`122,267` bars, `2004-06-11T04:00:00Z → 2025-06-19T23:00:00Z`, SHA-256 `c6405384a058e109235bf0c7e0fccdd7c9eae5c1434385ff2b125bdaa8b4cf5b`).
- **Native H4 Export:** `C:\xau-trading-data\mt5_xauusd\xauusd_h4_native_mt5_20040611_20250619_utc.csv` (`32,188` bars, `2004-06-11T01:00:00Z → 2025-06-19T21:00:00Z`, SHA-256 `3b327a14c7b041351d661dfff365676c1ff3ea0530d8e09dbbde707e030411dc`).
- **Strict Cutoff:** Nothing after `2025-06-19T23:59:59Z` was exported. `Validation` (`2026-04-01 → 2026-08-01`) and `OOS` (`2026-08-01 → 2026-11-28`) remain 100% untouched.

---

## 2. J2 Timezone & DST Verification + S1 Overlap Finding

### 2.1 Proven `MetaQuotes-Demo` Server Timezone & DST Rule
Verified via **7 independent US macro release anchors** (US CPI/PPI/NFP `08:30 ET = 12:30 UTC` summer / `13:30 UTC` winter) across summer, winter, and the US-vs-EU DST gap weeks (mid-March and late-October/early-November):
- **Mid-March & early-November (US already on EDT `12:30 UTC`, EU on CET winter):** M5 volatility spike occurs at **`14:30` server time** (`2024-03-12`, `2024-03-14`, `2023-03-14`, `2024-11-01`, `2023-11-03`) → **`UTC+2`**.
- **Summer (both US & EU on DST, `12:30 UTC` NFP):** M5 spike occurs at **`15:30` server time** (`2025-07-03`, `2025-08-01`) → **`UTC+3`**.
- **Winter (both US & EU on winter, `13:30 UTC` NFP):** M5 spike occurs at **`15:30` server time** (`2024-12-06`) → **`UTC+2`**.
- **Exact Rule:** `MetaQuotes-Demo` uses **`EET/EEST` (`Europe/Nicosia`, Cyprus — EU DST: `UTC+2` winter / `UTC+3` summer**, switching last Sunday of March `01:00 UTC` and last Sunday of October `01:00 UTC`).

### 2.2 S1 Overlap Hard Gate Finding (`2025-06-20 → 2025-12-31`, Spent `Training_Legacy` Only)
- Comparing raw MT5 H1 vs S1 `XAUUSD_M5_raw.csv` (resampled to `3,030` complete 12-bar H1 hours):
  - **Raw epoch match (`offset = 0h`):** **`3,030 / 3,030 (100.000%)` exact OHLC match** across summer, the Oct 26–Nov 1 DST gap, and winter.
  - **Root cause uncovered:** S1 `XAUUSD_M5_raw.csv`'s `time_epoch` / `time_utc` column actually stored raw `MetaQuotes-Demo` server timestamps (`Europe/Nicosia`) labeled `+00:00` (confirmed independently by `2025-07-03` and `2025-08-01` NFP spikes stamped `15:30:00+00:00` instead of `12:30:00+00:00`).
  - **Resolution:** When **both** the exported H1 and S1 M5 are converted via the proven `Europe/Nicosia → true UTC` rule, they match **`3,030 / 3,030 (100.000%)` exact OHLC**. Protocol v1.3 exports store true verified UTC (`epoch_utc` / `timestamp_utc`) alongside `server_time_raw` for full auditability.

### 2.3 H4 Alignment Choice (UTC-Rebuilt H4 vs. Native H4)
- Native MT5 H4 bars open at `00/04/08/12/16/20` *server time* (`21/01/05/09/13/17 UTC` in summer, `22/02/06/10/14/18 UTC` in winter), causing a 1-hour boundary shift across EU DST.
- **Protocol v1.3 uses H4 causally rebuilt from UTC-converted H1 bars** (`00/04/08/12/16/20 UTC` year-round) so session boundaries and D1/H4 alignment are DST-invariant and match Validation/OOS M5 resampling identically. Native H4 is exported alongside H1 for archival completeness.

---

## 3. J3 Pre-Declared Data-Quality Gates & Primary Window

- **Thresholds (declared before any outcome inspection):** max `8.0%` missing H1 bars per calendar year (vs. `23 × weekdays`), `0` invalid OHLC envelopes, `0` non-positive prices, `0` duplicate/non-monotonic timestamps, and outlier jumps (`|close_t / close_{t-1} - 1| > 5%`) flagged.
- **Result (`results/s2/j3_j5_mt5_audit/j3_j5_audit_report.json`):**
  - **Failing / Sensitivity-Only Year:** `2004` (`8.99%` missing H1 bars, partial year from Jun 11).
  - **Primary Window (contiguous passing years, K3 — pre-declared `8%` rule kept unchanged):** **`2005-01-01 → 2025-06-19` (`20.47` years)** — all 21 years pass (`1.05%–7.19%` missing; `0` invalid OHLC; `0` duplicates; `1` outlier jump `> 5%` in 2008 GFC). Logged in `results/s2/peeking_log.jsonl`.
  - **Demo-Server Historical Caveat (K3):** Historical `MetaQuotes-Demo` server quotes — especially older eras (`2005–2012`) — are demo-server feed quotes and may differ from real executable live-broker prices, liquidity depth, and fills. Any passing result on this dataset remains `CONDITIONAL` and must be cross-checked on a live/licensed feed and forward demo execution.

---

## 4. J4 Bid-Only Bar Cost Model (Extended Back to 2004, `CONDITIONAL`)

Because MT5 historical bars are **Bid-only** and the MT5 bar `spread` field is NOT a conservative cost source (zero in older years and minimum-only in recent years), Protocol v1.3 enforces the following conservative synthetic Ask & financing model:

1. **Synthetic Ask Construction:** `ask(t) = bid(t) + era_spread(year, session_utc)`
   - **BUY entries** fill at `ask_open + slippage`; **BUY exits (SL/TP/time-stop)** fill at `bid - slippage`.
   - **SELL entries** fill at `bid_open - slippage`; **SELL exits (including stops for shorts!)** evaluate trigger and fill on the **ask side** (`ask_high >= stop_loss` triggers short SL; fill at `max(ask_open, stop_loss) + slippage`, preserving Amendment A2).
2. **Conservative Era-Appropriate Spread & Commission Schedule (`1 pt = $0.01`):**

| Era | Approx. Gold Price / Liquidity Regime | Primary Spread Tier (pts) | Stress Tier (`2x` spread, pts) | Slippage / Side (pts) | Commission RT (`ESTIMATE_UNVERIFIED`) | Est. Annualized Swap Drag (multi-day holds, `ESTIMATE_UNVERIFIED`) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| **2004–2007** | `~$400–$840` (wider pre-electronic retail spreads) | `50` pts (`~8 bps`) | `100` pts | `10` pts | `\$7.00/lot` (`7` pts) | `4.5%` / yr (short-rate era) |
| **2008–2012** | `~$750–$1,900` (GFC + euro crisis vol) | `40` pts (`~3 bps`) | `80` pts | `10` pts | `\$7.00/lot` (`7` pts) | `2.0%` / yr (ZIRP + dealer markup) |
| **2013–2019** | `~$1,050–$1,550` (electronic ECN tightening) | `25` pts (`~2 bps`) | `50` pts | `5` pts | `\$7.00/lot` (`7` pts) | `2.5%` / yr |
| **2020–2021** | `~$1,500–$2,070` (COVID liquidity shock) | `35` pts (`~2 bps`) | `70` pts | `10` pts | `\$7.00/lot` (`7` pts) | `2.0%` / yr |
| **2022–2025** | `~$1,650–$3,400` (Fed hike cycle / high nominal price) | `25` pts (`~1 bps`) | `50` pts | `5` pts | `\$7.00/lot` (`7` pts) | `5.5%` / yr (long gold carry drag in high-rate regime) |

3. **Swap Financing for Multi-Day Holds:** Applied per daily rollover crossed (`21:00/22:00 UTC`, with triple-swap Wednesday convention) as `daily_swap_price = price * (era_annual_swap_rate / 365)`, conservatively charged against **both** long and short overnight holds unless broker-verified `swap_long`/`swap_short` history is supplied (labeled `ESTIMATE_UNVERIFIED`).
4. **Rollover Window Sensitivity (`22:00–01:00 UTC`):** `2.0x` era spread for any fill occurring in rollover.
5. **Result Label:** All backtest results remain **`CONDITIONAL`** until verified against live MT5 demo execution fills and closed-deal commissions/swaps.
