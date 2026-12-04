# Stage S2 — Phase 4 Final Research Report (Protocol v1.2.1)

**Date (UTC):** 2026-12-02  
**Protocol Version:** `v1.2.1` (frozen tag `s2-phase3b-v1.2.1-frozen`, commit `986f89ab110b01772579e8433ea8dfa64811f5ed`)  
**Manifest:** `docs/s2/MANIFEST_v1.2.1.sha256` (`3a67bc42ccdd972fb2ba92fb658276958104c097ed8c1168babb2047d866cb03`)  
**Dataset:** Fixed S1 M5 XAUUSD export (`99,999` candles, UTC, SHA-256 `2f5de132d11395b829d0622be4c1ac61589f0896bf6774b9c36e317c868172f3`)  
**Partition Evaluated:** **Training ONLY** (`2025-06-20 00:00 UTC` → `2026-04-01 00:00 UTC`, start inclusive / end exclusive)  
**Validation (`2026-04-01 → 2026-08-01`) & Out-of-Sample (`2026-08-01 → 2026-11-28`):** **100% LOCKED AND UNTOUCHED**

---

> ## Executive Verdict — NO VALIDATED DEFAULT STRATEGY
>
> **The S2 default strategy library currently has NO validated default strategy (0 of 4).**
>
> Every default strategy configuration failed the pre-declared Phase 3b Training gate under Protocol v1.2.1 (`NO EDGE FOUND` for `s2_b` and `s2_c`; `DIAGNOSTIC ONLY / INCONCLUSIVE` with negative expectancy for `s2_a`; `NOT TESTABLE` with 0 trials for `s2_d`).
>
> Per the pre-declared E6 kill rule:
> - **0 of 4 strategies advance to Validation.**
> - **No parameter variants were tried** to rescue failing default configs.
> - **Validation and OOS partitions remain 100% unspent and locked.**
> - All library strategies are explicitly marked **`UNVALIDATED / NO EDGE FOUND`** in code (`research/strategy_s2/library/__init__.py`, `research/strategy_s2/advisor/rule_selector.py`, `research/strategy_s2/advisor/llm_adapter.py`) and documentation. The frontend UI (`frontend/src/StrategyWorkspace.tsx`) does not expose S2 library strategies and contains only the S1 SMA 10/30 offline research baseline.
>
> **Timestamp Erratum (K2 — Proven in J2/K1):** All S2 Phase 3b Training verdicts below (`s2_a`, `s2_b`, `s2_c`, `s2_d`) were **`obtained with mis-timed sessions (server time labeled UTC)`** because `XAUUSD_M5_raw.csv` stored `MetaQuotes-Demo` server time (`Europe/Nicosia`, `UTC+2` winter / `UTC+3` summer) stamped as `+00:00`. Consequently, session windows (`07:00–17:00`, `07:00–12:00`, etc.) and rollover cost tiers ran `2–3` hours earlier in real UTC. See `docs/s2/11_timestamp_impact_audit_k1.md` for exact shifts. **No re-run has been executed.**
>
> **Result Label:** All empirical metrics below are **`CONDITIONAL`** (simulated fixed spread tiers `15 / 25 / 35` points + `5` pts/side slippage + `\$7.00/lot` RT commission marked `ESTIMATE_UNVERIFIED`; `prior_trials = "unknown"`). All drawdown and per-trade R figures represent **estimated risk**, never maximum possible loss.

---

## 1. Per-Strategy Verdict Summary

| Strategy ID | Status in Code & Docs | Session-Time Caveat (K2) | Trials Consumed | Training Trades (`25pt`) | `25pt` Net Exp (R) | `25pt` Block 95% CI (R) | Advance to Validation? |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- | :--- |
| `s2_a_trend_pullback` | `UNVALIDATED / NO EDGE FOUND (DIAGNOSTIC ONLY — INCONCLUSIVE)` | **Obtained with mis-timed sessions (server time labeled UTC)** | 1 | 166 *(under 300 gate)* | -0.1338 | [-0.2607, -0.0139] | **NO** |
| `s2_b_pullback_window` | `UNVALIDATED / NO EDGE FOUND` | **Obtained with mis-timed sessions (server time labeled UTC)** | 1 | 740 | -0.0842 | [-0.1635, -0.0062] | **NO** |
| `s2_c_session_breakout` | `UNVALIDATED / NO EDGE FOUND` | **Obtained with mis-timed sessions (server time labeled UTC)** | 1 | 862 | -0.1344 | [-0.1990, -0.0710] | **NO** |
| `s2_d_range_reversion` | `UNVALIDATED / NOT TESTABLE` | **Obtained with mis-timed sessions (server time labeled UTC)** | 0 | — *(excluded per D5)* | — | — | **NO** |

---

## 2. Full Cost-Tier Results (Training Partition, `CONDITIONAL`)

Source: `results/s2/phase3b_train_v1_2_1/train_summary.csv` (SHA-256 `c9becff9739a23e9491f596d1e0352ca1a650088912f215c8e51bec363eb57ef`).  
Primary CI = calendar-week (ISO-week) block bootstrap (`B = 2000`, seed `20261128`); secondary CI = plain trade bootstrap (`B = 2000`).  
One open position enforced per strategy at a time (E4). `25pt_rollover_2x` (doubled spread during `22:00–01:00 UTC`) produced identical results to `25pt` for all three strategies because their active sessions (`07:00–17:00 UTC`) do not overlap the rollover window.

| Strategy | Tier | Trades (`Cal` / `Gap`) | Net Exp (R) | Block 95% CI (R) | Plain 95% CI (R) | PF | Est. Max DD | Win % | Avg W/L | Scratches | Med Stop (pts) | Cost % Gross | DSR (`N=3`, upper bound) |
| :--- | :--- | ---: | ---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `s2_a` | 15pt | 167 (11 / 0) | -0.1148 | [-0.2318, +0.0021] | [-0.2670, +0.0449] | 0.7860 | 12.29% | 44.91% | 0.9642 | 3 | 782.0 | 10.24% | 0.0204 |
| `s2_a` | **25pt** | **166 (11 / 0)** | **-0.1338** | **[-0.2607, -0.0139]** | [-0.2816, +0.0251] | **0.7549** | **13.77%** | **43.98%** | **0.9618** | **3** | **795.5** | **8.54%** | **0.0112** |
| `s2_a` | 35pt | 165 (11 / 0) | -0.1425 | [-0.2669, -0.0198] | [-0.2836, +0.0146] | 0.7406 | 14.01% | 43.64% | 0.9566 | 2 | 802.0 | 7.85% | 0.0083 |
| `s2_a` | 25pt_rollover_2x | 166 (11 / 0) | -0.1338 | [-0.2607, -0.0139] | [-0.2816, +0.0251] | 0.7549 | 13.77% | 43.98% | 0.9618 | 3 | 795.5 | 8.54% | 0.0112 |
| `s2_b` | 15pt | 744 (30 / 1) | -0.0709 | [-0.1480, +0.0066] | [-0.1482, +0.0025] | 0.8649 | 35.63% | 47.18% | 0.9684 | 4 | 542.5 | 25.67% | 0.0069 |
| `s2_b` | **25pt** | **740 (30 / 1)** | **-0.0842** | **[-0.1635, -0.0062]** | [-0.1563, -0.0103] | **0.8416** | **40.33%** | **46.49%** | **0.9688** | **4** | **548.0** | **20.44%** | **0.0024** |
| `s2_b` | 35pt | 738 (30 / 1) | -0.0997 | [-0.1835, -0.0215] | [-0.1758, -0.0255] | 0.8153 | 46.11% | 45.66% | 0.9701 | 5 | 557.5 | 16.47% | 0.0006 |
| `s2_b` | 25pt_rollover_2x | 740 (30 / 1) | -0.0842 | [-0.1635, -0.0062] | [-0.1563, -0.0103] | 0.8416 | 40.33% | 46.49% | 0.9688 | 4 | 548.0 | 20.44% | 0.0024 |
| `s2_c` | 15pt | 864 (148 / 1) | -0.1153 | [-0.1759, -0.0548] | [-0.1826, -0.0508] | 0.7776 | 58.72% | 45.49% | 0.9319 | 17 | 605.0 | 12.66% | 0.0000 |
| `s2_c` | **25pt** | **862 (149 / 1)** | **-0.1344** | **[-0.1990, -0.0710]** | [-0.2014, -0.0651] | **0.7459** | **66.79%** | **44.20%** | **0.9417** | **18** | **612.0** | **10.55%** | **0.0000** |
| `s2_c` | 35pt | 860 (150 / 1) | -0.1457 | [-0.2100, -0.0833] | [-0.2079, -0.0802] | 0.7262 | 70.75% | 43.60% | 0.9373 | 25 | 621.0 | 9.51% | 0.0000 |
| `s2_c` | 25pt_rollover_2x | 862 (149 / 1) | -0.1344 | [-0.1990, -0.0710] | [-0.2014, -0.0651] | 0.7459 | 66.79% | 44.20% | 0.9417 | 18 | 612.0 | 10.55% | 0.0000 |

---

## 3. E2 Side Breakdown & Matched Controls (`25pt` Gate Tier)

Matched random-entry controls preserve each strategy's exact side mix, UTC hour-of-day distribution, and holding-time distribution.

| Strategy | BUY (n / Net R / Block CI / WR) | SELL (n / Net R / Block CI / WR) | Matched Random (mean / p95) | Same-Side Drift (gross / net) | Direction Placebo (n / Net R) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `s2_a` | 96 / -0.2499 / [-0.3933, -0.1129] / 38.54% | 70 / +0.0253 / [-0.2434, +0.2425] / 51.43% | -0.0567 / +0.2191 | +0.0064 / -0.0567 | 168 / +0.0195 |
| `s2_b` | 419 / -0.1393 / [-0.2255, -0.0478] / 43.20% | 321 / -0.0123 / [-0.1305, +0.1121] / 50.78% | -0.1035 / +0.0981 | -0.0178 / -0.1035 | 808 / -0.0749 |
| `s2_c` | 447 / -0.0853 / [-0.1762, -0.0031] / 45.41% | 415 / -0.1873 / [-0.2902, -0.0774] / 42.89% | -0.0656 / +0.1037 | +0.0113 / -0.0656 | 1,196 / -0.0274 |

None of the three strategies beat their matched random-entry p95 or their own direction placebo. Even gross of simulated costs, the M5 rules exhibit negative or near-zero expectancy on Training.

---

## 4. Harness Verification: E1 Self-Test & F1 Power Test (Synthetic Only, 0 Trials)

### 4.1 E1 Synthetic Self-Test (`results/s2/phase3b_train_v1_2_1/e1_selftest.json`) — **PASSED**
- **Driftless Random Walk** (2 seeds: `20261128`, `20261202`, 50 trading days / ~10 ISO weeks, real `25`-pt cost model): all 6 strategy-seed runs stayed non-positive or indistinguishable from zero (`block_ci95_low_r <= 0`, `DSR < 0.29`); zero false edges.
- **Planted Known Edge** (both seeds, 60 trades): `+1.7071R` net, block CI `[+1.7071, +1.7071]`, beat matched random p95 (`+0.9993R` / `+0.9420R`) and direction placebo (`-1.0471R`).

### 4.2 F1 Synthetic Harness Power Test (`results/s2/f1_power_test/f1_power_test.json`)
Zero real data read, zero trials consumed. Planted calibrated net edges at `740` trades across `37` ISO weeks (~9 months), `20` independent seeds per edge level (`20261200–20261219`), realistic return dispersion (`sigma_R ≈ 1.26–1.33`), real `simulate_trades` engine, real `25`-pt CostModel, and ISO-week block bootstrap (`B = 2000`):

| Planted Net Edge | Mean Trades | Mean Realized Net R | Mean `sigma_R` | Block-CI Detection (`low > 0`) | Plain-CI Detection (`low > 0`) | Analytical 80% MDE |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `+0.00R` *(null check)* | 740 | +0.0151R | 1.264 | 2 / 20 (10.0%) | 1 / 20 (5.0%) | 0.1301R |
| `+0.05R` | 740 | +0.0631R | 1.281 | **7 / 20 (35.0%)** | 7 / 20 (35.0%) | 0.1318R |
| `+0.10R` | 740 | +0.1148R | 1.296 | **13 / 20 (65.0%)** | 13 / 20 (65.0%) | 0.1334R |
| `+0.15R` | 740 | +0.1637R | 1.309 | **16 / 20 (80.0%)** | 18 / 20 (90.0%) | 0.1347R |
| `+0.25R` | 740 | +0.2593R | 1.328 | **20 / 20 (100.0%)** | 20 / 20 (100.0%) | 0.1367R |

**Measured Minimum Detectable Edge (MDE):** At ~740 trades with `sigma_R ≈ 1.31` under the 25-pt cost model and ISO-week block bootstrap, the harness achieves **80% detection power at `~+0.15R` per trade** (consistent with the analytical 80%-power MDE of `0.135R`) and **100% power at `+0.25R`**. Weak edges of `+0.05R` to `+0.10R` are underpowered (`35%–65%` detection) at 9 months / 740 trades — reinforcing the need for multi-year history (see F3).

---

## 5. Trials Ledger & Peeking Log Accounting

- **Trials Ledger (`results/s2/trials_ledger.jsonl`):** **3 of 41** platform trials consumed (`38` remaining).
  - Trial #1: `s2_a_trend_pullback` (Training, `25pt`, `DIAGNOSTIC ONLY`)
  - Trial #2: `s2_b_pullback_window` (Training, `25pt`, `NO EDGE FOUND`)
  - Trial #3: `s2_c_session_breakout` (Training, `25pt`, `NO EDGE FOUND`)
  - `s2_d_range_reversion`: `0` trials (excluded pre-run as `NOT TESTABLE`).
  - **`prior_trials`: `"unknown"`** (historical/informal literature ideas predating this ledger cannot be counted precisely; all DSR figures remain upper bounds).
- **Peeking Log (`results/s2/peeking_log.jsonl`):** Records v1.1.1 count audit, v1.2 HTF rollover-persistence exploration fix, v1.2 count audit, and v1.2.1 addendum freeze. No per-trade or sub-slice inspection was performed to design new rules.

---

## 6. Key Limitations

1. **Single instrument:** XAUUSD only; no cross-market diversification or confirmation.
2. **Short Training horizon (~9 months):** `2025-06-20 → 2026-04-01` (~37–40 ISO weeks) spans a narrow macro/volatility regime and lacks statistical power for small edges (`< +0.15R`) or lower-frequency strategies (`s2_a`, `s2_d`).
3. **Conditional cost model:** Fixed spread tiers (`15 / 25 / 35` pts), assumed `5` pts/side slippage, and `\$7.00/lot` RT `ESTIMATE_UNVERIFIED` commission; no historical tick-level bid/ask spread series was available in the S1 export.
4. **Training partition is now known:** `2025-06-20 → 2026-04-01` has been evaluated once for S2-A/B/C and must be treated as **spent/known** for any rule inspired by these results. Future work (Protocol v1.3) must rely on newly acquired older historical data (F3) and literature-grounded hypotheses (F4) while keeping Validation and OOS locked.
5. **No production execution:** Research & simulation scope only; no live or demo auto-execution is authorized for any S2 strategy.

---

## 7. Artifact Integrity (SHA-256)

- `docs/s2/MANIFEST_v1.2.1.sha256` — 20/20 files `OK`
- `results/s2/phase3b_train_v1_2_1/SHA256SUMS.txt` — 4/4 files `OK`
- `results/s2/f1_power_test/SHA256SUMS.txt` — `f1_power_test.json` verified `OK`
- Unit test suite (`research/strategy_s2/tests/`): `30 passed`

---

## 8. Proposed (Not Executed) Optional Corrected Replication (K2)

Because the J2/K1 audit showed that `s2_a`, `s2_b`, and `s2_c` ran `2–3` hours early in real UTC on `XAUUSD_M5_raw.csv`, an **optional, clean replication** may be authorized by the user (NOT executed now):
- **Scope:** Exact same 3 frozen default configs (`s2_a`, `s2_b`, `s2_c`) on Training (`2025-06-20 → 2026-04-01`) with verified `Europe/Nicosia → true UTC` conversion applied at load time; zero parameter changes.
- **Trial Accounting:** Counts as **3 additional trials** in `results/s2/trials_ledger.jsonl` (raising cumulative count from `3` to `6` of `41`, leaving `35` remaining; `prior_trials = "unknown"`).
- **Guardrail:** Validation and OOS remain locked; subject to the exact same E6 kill rule.
