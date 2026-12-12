# S3-E Pre-Registered Audit & Confirmation — Closing Report (Protocol v2.5, Trial #13)

**Protocol Tag (frozen BEFORE execution):** `s3e-audit-v2.5-preregistered` (commit `f6c796f`)  
**Protocol SHA-256:** `c6032ddf7f39d545f5ae4ff540991db8e6be0ad8a765a00504cd9f58ca93b5f1`  
**Audit Output JSON:** `results/s3/trial13_s3e_audit_v2_5/audit_report.json`  
**Final Verdict:** **FAIL (4/5 gates passed; Gate 3 `DSR >= 0.95` FAILED)**  
**Locked 2026-04-01 → 2026-11-28 Partition:** **UNTOUCHED (0 runs)**  
**`auto_trading_engine.py`:** **UNTOUCHED**  
**Trial Budget:** `13 / 41` used (`28` remaining; `results/s2/trials_ledger.jsonl` updated)

---

## 1. Exact Reproduction & Full Trial Ledger

- **Exact Reproduction of Frozen S3-E (`s3e_long_only_ai_metalabel.py`, SHA-256 `6cb0138a...`, seed `20261206`):** **CONFIRMED EXACT MATCH** (`n=232`, `total_r=+53.4692R`, `net_exp_r=+0.2305R`, `PF=1.7320`, `WR=43.10%`, `MaxDD=5.53R`).
- **Was `"long-only"` decided BEFORE or AFTER seeing short-side results?**
  - **AFTER (post-hoc selection bias confirmed).** Trial `#6` (`s3_d_h4_ai_metalabel`, bidirectional, threshold `0.50`) and Trial `#7` (`s3_d_v2_base_rate_metalabel`, bidirectional, threshold = `base_rate`) both tested long + short. In Trial `#7`, the short split lost `-0.1750R` (`n=67`, `PF=0.594`, `MaxDD=14.32R`), causing `G7_both_sides_non_destructive = false` (`FAIL_PRIMARY`). Trial `#8` (`s3_e_long_only_ai_metalabel`) immediately dropped short trades and removed `G7`.

| Trial | Strategy | Timeframe / Features / Threshold | Trades | Net Exp (R) | PF | Verdict |
|---:|---|---|---:|---:|---:|---|
| 1 | `s2_a_trend_pullback` | M5 trend-pullback (S2 lib) | 166 | `-0.1338` | `0.75` | DIAGNOSTIC / FAIL |
| 2 | `s2_b_pullback_window` | M5 pullback window (S2 lib) | 740 | `-0.0842` | `0.84` | NO EDGE FOUND |
| 3 | `s2_c_session_breakout` | M5 session breakout (S2 lib) | 862 | `-0.1344` | `0.75` | NO EDGE FOUND |
| 4 | `v13_h1_v2_h4_tsmom` | H4 TSMOM (S2 v1.3) | 526 | `+0.0966` | `1.30` | FAIL / NO EDGE (`DSR=0.87`) |
| 5 | `s3_a_asian_breakout` | H1 Asian compression ORB | 3,820 | `-0.0757` | `0.87` | FAIL_PRIMARY |
| 6 | `s3_d_h4_ai_metalabel` | H4/D1 Donchian(20) + 6-feat L2-LR, `p >= 0.50`, bidir | 54 | `+0.1944` | `1.67` | INCONCLUSIVE |
| 7 | `s3_d_v2_base_rate_metalabel` | Same as #6, `p >= base_rate`, bidir | 392 | `+0.1155` | `1.33` | FAIL_PRIMARY (`short=-0.175R`) |
| 8 | `s3_e_long_only_ai_metalabel` | Same as #7, **post-hoc long-only**, 5-feat L2-LR, `p >= base_rate` | 232 | `+0.2305` | `1.73` | FAIL_PRIMARY (`n=232 < 300`) |
| 9 | `s3_f_h4_pullback_reversion_ai` | H4 pullback mean-reversion + WF AI | 108 | `-0.1193` | `0.79` | INCONCLUSIVE |
| 10 | `m5_intraday_model_a` | M15/M5 EMA alignment, fixed SL/TP, no AI | 14,292 | `-0.0612` | `0.91` | FAIL_PRIMARY |
| 11 | `m5_intraday_model_b` | H1+M15+M5 pullback + Sec7 partial/BE | 2,272 | `+0.0021` | `1.00` | FAIL_PRIMARY |
| 12 | `m5_intraday_model_c` | Model B + 8-feat M5 WF L2-LR (`AUC=0.485`) | 636 | `-0.0294` | `0.94` | FAIL_PRIMARY |
| **13** | **`s3_e` Confirmation Audit** | **Frozen Trial #8 reproduction + full controls/DSR/leakage** | **232** | **`+0.2305`** | **`1.73`** | **FAIL (`DSR=0.886 < 0.95`)** |

---

## 2. Controls (Where Does the Edge Come From?)

- **(a) Matched Random-Entry LONG-ONLY Control (200 draws, EXACT SAME 2×ATR Chandelier Trail + 30-bar Cap & Per-Year Frequency):**
  - Random mean: **`+0.0622R`**, median: **`+0.0623R`**, **p95: `+0.1756R`** *(original fixed-hold random control had mean `+0.0323R`, p95 `+0.1684R`)*.
  - S3-E (`+0.2305R`) beats `p95` (`+0.1756R`) → **Gate 1 PASS**.
- **(b) Buy-and-Hold XAUUSD (`2009-01-01 → 2025-06-19`):**
  - Price: `874.20 → 3,368.72` (**`+285.35%`**, or **`+176.73R`** at S3-E's median initial risk `14.11 USD/oz`), vs S3-E `+53.47R` (`+53.47%` additive at 1% risk/trade).
- **(c) Ablation — Base Rule WITHOUT AI vs WITH AI:**
  - **Base Long-Only (WITHOUT AI):** `n = 435`, `net_exp_r = +0.1385R`, `total_r = +60.23R`, `PF = 1.41`, `WR = 40.2%`, `MaxDD = 11.59R`.
  - **S3-E (WITH AI):** `n = 232`, `net_exp_r = +0.2305R`, `total_r = +53.47R`, `PF = 1.73`, `WR = 43.1%`, `MaxDD = 5.53R` (**delta = `+0.0920R`** → **Gate 5 PASS**).
  - **Rejected by AI:** `n = 203`, `net_exp_r = +0.0333R`, `total_r = +6.76R`, `PF = 1.09`, `WR = 36.9%`.
  - **CRITICAL CAVEAT — AI OOS ROC-AUC:** **`0.5275` (`95% CI [0.4711, 0.5828]`)** — straddles `0.50` (not statistically distinguishable from random binary ranking!). Most of the apparent AI lift comes from capturing a handful of right-tail skew winners, not reliable per-trade classification.

---

## 3. Robustness, Concentration, DSR & Tick-Derived Cost Stress

### Per-Regime Breakdown
| Regime | Trades | Net Exp (R) | Total R | Win Rate | PF | Max DD (R) |
|---|---:|---:|---:|---:|---:|---:|
| `2009–2011` Bull | 51 | `+0.2547` | `+12.99` | `41.2%` | `1.85` | `3.17` |
| `2012–2015` Bear | 30 | **`-0.0774`** | **`-2.32`** | `26.7%` | **`0.80`** | `5.27` |
| `2016–2018` Sideways | 41 | **`-0.0221`** | **`-0.91`** | `41.5%` | **`0.93`** | `4.82` |
| `2019–2023` Macro Bull | 83 | `+0.2981` | `+24.74` | `44.6%` | `1.89` | `5.34` |
| `2024–2025` Breakout Bull | 27 | `+0.7025` | `+18.97` | `63.0%` | `4.06` | `1.87` |

- **Concentration:**
  - **Top 10 trades = `+45.13R` = `84.4%` of all 16.5-year net profit (`+53.47R`)!**
  - **`2024–2025` (27 trades) = `+18.97R` = `35.48%` of total net profit.**
- **Excluding Best Calendar Year (`2019 = +15.00R`):** `n = 214`, `net_exp_r = +0.1798R`, `total_r = +38.47R`, `PF = 1.58`, `CI95 = [+0.0411R, +0.3440R]` → **Gate 4 PASS**.
- **Longest Losing Streak:** `7` consecutive losing trades.
- **Deflated Sharpe Ratio (`SR_per_trade = 0.1793`, `skew = +2.36`, `kurt = 10.91`):**
  - Repo formula (`deflated_sharpe_probability`): `N=10 → 0.9102`, **`N=13 → 0.8860`**, `N=41 → 0.7528`.
  - Skew/kurtosis-adjusted Bailey & López de Prado DSR: `N=10 → 0.9228`, **`N=13 → 0.8971`**, `N=41 → 0.7438`.
  - **Gate 3 (`DSR >= 0.95`) FAILS under every honest trial count (`N = 10, 13, 41`).**
- **Tick-Derived Spread Cost Stress** *(empirical median tick spread `14.0 pts = $0.14/oz` from 36 tick intervals in `XAUUSD_M5_tick_spread_comparison.csv`, NOT bar spread)*:
  - **1× tick cost:** `n=239`, `+0.2162R`, `PF=1.68`, `CI95 [+0.0758, +0.3715]`
  - **2× tick cost:** `n=232`, `+0.2103R`, `PF=1.65`, `CI95 [+0.0640, +0.3835]`
  - **3× tick cost:** `n=237`, `+0.1344R`, `PF=1.39`, `CI95 [-0.0080, +0.2999]` *(lower CI crosses zero)*.

---

## 4. Leakage & Data Integrity Audit

1. **D1/H4 Bar-Close Availability:** Clean (no future lookahead). `prior_d1_ctx` uses strictly prior UTC calendar day; signals fire on completed H4 bar `i` close and fill at bar `i+1` open.
2. **Purge / Embargo vs Holding Time:** `PURGE_GAP_SEC = 7.0 days`, whereas **actual maximum calendar hold = `11.33 days`** (`4` trades held `> 7` calendar days across holidays/weekends). Zero actual fold-boundary overlaps occurred in `2009–2025`, but `PURGE_GAP_SEC` is formally shorter than max calendar hold.
3. **Bidirectional `in_pos` Coupling Defect (Frozen Code):** `s3e_long_only_ai_metalabel.py` calls bidirectional `generate_candidate_trades()` (which opens SELL positions and sets `in_pos = True`, suppressing concurrent BUY entries) before post-filtering `side == "BUY"`.
4. **21-Year H1 Timestamp / DST Verification (`xauusd_h1_mt5_20040611_20250619_utc.csv`):** `122,267` bars (`2004-06-11 → 2025-06-19`), `0` duplicate timestamps, `0` non-monotonic timestamps, `0` Saturday bars, Sunday opens strictly at `22:00 UTC` (648) & `23:00 UTC` (412) — clean EU DST → UTC conversion.

---

## 5. Final Pre-Registered Gate Verdict & Disposition

| Gate | Requirement | Observed | Result |
|---|---|---|---:|
| **G1** | Beats matched LONG-ONLY same-exit random `p95` | `+0.2305R > +0.1756R` | **PASS** |
| **G2** | Month-block bootstrap 95% CI lower bound `> 0` | `+0.0858R > 0` | **PASS** |
| **G3** | Deflated Sharpe Ratio `DSR(N=13) >= 0.95` | **`0.8860`** (`0.8971` skew/kurt adj.) | **FAIL** |
| **G4** | Edge survives excluding best year (`2019`) | `+0.1798R`, `PF=1.58`, `CI_lo=+0.0411R` | **PASS** |
| **G5** | AI ablation adds `>= 0` | `+0.0920R` *(caveat: AUC `0.5275`, CI crosses `0.50`)* | **PASS** |

**DISPOSITION: FAIL.** Per pre-registered rule #6, execution stops here. The locked `2026-04-01 → 2026-11-28` partition was **not touched**, no retraining was performed, and `auto_trading_engine.py` was **not modified**.
