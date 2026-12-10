# S3-E Pre-Registered Audit & Confirmation Protocol (v2.5)

**Date (UTC):** 2026-12-10  
**Status:** FROZEN BEFORE EXECUTION  
**Tag:** `s3e-audit-v2.5-preregistered`  
**Rules:** Zero tuning, zero new features, zero new variants, zero edits to frozen S3-E code or `auto_trading_engine.py`, zero placeholder weights. Every run is logged in the trial ledger.

---

## 1. Frozen Inputs & SHA-256 Manifest

| Artifact | SHA-256 |
|---|---|
| `research/strategy_s3/s3e_long_only_ai_metalabel.py` | `6cb0138a11dbc73b87ba10487eb13d18f3112209437876183e64825823f0cad4` |
| `research/strategy_s3/s3d_h4_ai_metalabel.py` | `db9dc8f6718858d7adaa8268b7f30246f4baf759e20293c45601c69ba09a0dc6` |
| `research/strategy_s3/s3a_asian_breakout.py` | `0a7c6ec3082f385ffaba1da5a74f33e8e3f42d5f558c8c5638f766c96cab3efeb` |
| `research/strategy_s2/validation/metrics.py` | `b875a6468e4b50a3c9b17e0768549a0e5fbef3107266e483699692105d754b45` |
| `C:\xau-trading-data\mt5_xauusd\xauusd_h1_mt5_20040611_20250619_utc.csv` | `c6405384a058e109235bf0c7e0fccdd7c9eae5c1434385ff2b125bdaa8b4cf5b` |
| `C:\xau-trading-data\XAUUSD_M5_tick_spread_comparison.csv` | `6e40391dd36cc33314328e47247f17e94152edbbbbb27035690bec749d83ec37` |
| `C:\xau-trading-data\XAUUSD_M5_raw.csv` (locked 2026-04-01→2026-11-28 partition) | `2f5de132d11395b829d0622be4c1ac61589f0896bf6774b9c36e317c868172f3` |

**Frozen Seed:** `FIXED_SEED = 20261206` (random control `FIXED_SEED + 1`, bootstrap `FIXED_SEED`).

---

## 2. Honest Trial Count Accounting (Before This Audit)

1. Trials `#1`–`#3`: `s2_a_trend_pullback`, `s2_b_pullback_window`, `s2_c_session_breakout` (S2 Phase 3b, `trials_ledger.jsonl`)
2. Trial `#4`: `v13_h1_v2_h4_tsmom` (S2 Phase 4, `trials_ledger.jsonl`)
3. Trial `#5`: `s3_a_asian_breakout` (`results/s3/trial5_s3a_asian_breakout`)
4. Trial `#6`: `s3_d_h4_ai_metalabel` (`results/s3/trial6_s3d_h4_ai_metalabel`, bidirectional, threshold `0.50`)
5. Trial `#7`: `s3_d_v2_base_rate_metalabel` (`results/s3/trial7_s3d_v2_base_rate`, bidirectional, threshold = `base_rate`)
6. Trial `#8`: `s3_e_long_only_ai_metalabel` (`results/s3/trial8_s3e_long_only_ai`, long-only selected **post-hoc** after Trial `#7` short split = `-0.175R`)
7. Trial `#9`: `s3_f_h4_pullback_reversion_ai` (`results/s3/trial9_s3f_h4_pullback_ai`)
8. Trials `#10`–`#12` (unlogged M5 intraday AI runs on `XAUUSD_M5_raw.csv` today): Model A (`M15/M5` EMA), Model B (`H1+M15+M5` pullback + Sec7), Model C (Model B + WF AI Meta-Labeler)
9. **Trial `#13` (this run):** S3-E Pre-Registered Confirmation Audit (`N_honest = 13`; DSR also reported at `N = 10` and `N = 41` sensitivity).

---

## 3. Audit Scope

1. **Exact Reproduction** of frozen S3-E (`s3e_long_only_ai_metalabel.py`) + verification against `results/s3/trial8_s3e_long_only_ai/summary.json`.
2. **Controls:**
   - **(a)** Matched random-entry LONG-ONLY control with **exact same exits (2×ATR initial SL + monotonic Chandelier trail + 30-bar max hold cap) and same per-year frequency**, 200 draws, p95 gate (plus comparison to original fixed-hold `matched_random_p95_h4`).
   - **(b)** Buy-and-hold XAUUSD over `2009-01-01 → 2025-06-19` expressed in equivalent R terms (using median S3-E initial risk `R` and capital-matched 1% risk-per-trade exposure).
   - **(c)** Ablation: Base long-only rule **WITHOUT AI** vs **WITH AI** (OOS ROC-AUC with bootstrap 95% CI, PF, net expectancy, trade count).
3. **Robustness:**
   - Per-year (`2009–2025`) and per-regime (`2009–2011` bull, `2012–2015` bear, `2016–2018` sideways, `2019–2023` macro bull, `2024–2025` breakout bull) table.
   - Share of total net R from top 10 trades and from `2024–2025`.
   - Result excluding best calendar year (`net_exp_r`, `PF`, `total_r`, block-bootstrap 95% CI).
   - Month-block bootstrap 95% CI on net expectancy.
   - Deflated Sharpe Ratio (`DSR`) using `deflated_sharpe_probability` at `N = 13` (and sensitivity at `N = 10`, `N = 41`).
   - Longest losing streak (consecutive `net_r < 0`).
   - Cost stress `×1`, `×2`, and `×3` using **tick-derived spreads** from `XAUUSD_M5_tick_spread_comparison.csv` (median & p75 tick spread, never the bar spread field) + commission + swap.
4. **Leakage Audit:**
   - D1/H4 bar-close availability & UTC calendar day vs broker rollover alignment.
   - Purge/embargo (`7 days = 604,800s`) vs actual maximum calendar holding time (`exit_epoch - entry_epoch`) across all trades.
   - Bidirectional `in_pos` coupling check in `generate_candidate_trades()`.
   - Timestamp & EU/US DST verification of `xauusd_h1_mt5_20040611_20250619_utc.csv` (check rollover hour alignment, duplicate timestamps, monotonic ordering, weekend gaps).

---

## 4. Pre-Registered Pass Rule (ALL 5 REQUIRED)

1. **Gate 1 (Matched Random Control):** `S3-E net_exp_r > matched_random_same_exits_p95`
2. **Gate 2 (Bootstrap CI):** `month_block_bootstrap_ci95_low > 0.0`
3. **Gate 3 (Deflated Sharpe Ratio):** `DSR(N=13) >= 0.95`
4. **Gate 4 (Ex-Best-Year Survival):** Excluding the single best calendar year, `net_exp_r > 0.0` AND `PF > 1.0` AND `month_block_bootstrap_ci95_low > 0.0`
5. **Gate 5 (AI Ablation):** `S3-E WITH AI net_exp_r >= Base rule WITHOUT AI net_exp_r` *(if `< 0`, drop AI layer and re-evaluate base rule — never keep a harmful AI filter)*.

**Disposition Rule:**
- **If ALL 5 PASS:** Execute **one single run** of the frozen S3-E model on the locked `2026-04-01 → 2026-11-28` partition (falsification only; no tuning).
- **If ANY FAILS:** **STOP.** Do NOT touch the locked `2026-04-01 → 2026-11-28` partition. Log the trial and write the closing report. No retraining.
