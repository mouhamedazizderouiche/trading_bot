# Protocol v1.3 Pre-Registration DRAFT (F4, Revised per L1–L6 & M1–M2)

> **STATUS: `FROZEN — Protocol v1.3 (Tag: s2-phase4-v1.3-frozen; Trial #4 Authorized)`**  
> **Pre-Freeze Provenance Commit (L2):** `228659d6acb8f292047268fe2656eadae5f3db60` (`2026-12-04 17:08:36 +0100`) — commits `H1-V2` as canonical and all J1–J6 / K1–K7 audits **before** any v1.3 freeze or P&L run.  
> **Scope:** Trial #4 (`H1-V2` ONLY) on `2005-01-01 → 2025-06-19`. No parameter changes, no reruns, no V1/V3, Validation & OOS stay 100% locked.

---

## 1. Design, Primary Window, Caveats & Trial Budget (K3, L4, M2)

- **Selected Design:** **Design `(b)` — Single Pre-Declared Canonical Primary Variant (`H1-V2`) on Full Primary Window + Fixed-Sequence Testing (`H1 → H2 → H3`)** at full one-sided `alpha = 0.025` (exact family-wise error rate control `alpha_FWER = 0.025`).
- **Primary Evaluation Window (K3 — pre-declared `8%` rule kept unchanged):** **`2005-01-01 → 2025-06-19` (`20.47` years)** from verified UTC-converted `MetaQuotes-Demo` H1 bars (`DATA_MANIFEST.sha256`), with H4 and D1 rebuilt causally in true UTC (`00/04/08/12/16/20 UTC`). Failing year `2004` (`8.99% > 8.0%`) is reported separately as a sensitivity only.
- **Demo-Server Historical Caveat (K3):** Older `MetaQuotes-Demo` history (especially `2005–2012`) consists of demo-server quotes that may differ from real executable live-broker prices, liquidity, and fills. All results remain `CONDITIONAL` and require live/licensed-feed cross-check and forward demo validation.
- **Trial Budget & Numbering (L4):** `41` total (`3` consumed in v1.2.1; **`38` remaining**).
  - **`H1-V2` is Trial #4 of 41.**
  - **`H1-V1` and `H1-V3` may be run ONLY AFTER `H1-V2`**, and **each counts as a trial** in `results/s2/trials_ledger.jsonl` (Trials #5 and #6 if run).
  - **`H2-V2` and `H3-V1` may be run ONLY in the fixed sequence if `H1` passes** (each counting as an additional trial; `s2_c` counts as a prior failed trial in the H2 breakout family).
  - Every DSR calculation reports cumulative platform trials and **`prior_trials = "unknown"`** (upper-bound DSR).
- **K2 Replication Status (M2):** Optional corrected S2 replication is **NOT approved now** and remains an open option only.
- **Locked Partitions:** `Validation` (`2026-04-01 → 2026-08-01`) and `Out-of-Sample` (`2026-08-01 → 2026-11-28`) remain **100% locked** and serve strictly as **sanity checks only** (sign & drawdown vs. expectation; no significance claim).

---

## 2. Full Definitions of `H1-V2`, `H2-V2`, and `H3-V1` & Literature Relationship (K4, L6)

### 2.1 Literature Relationship & Transfer Risk Disclosure (L6)
> **Explicit Disclosure (L6):** The `H1-V2` parameters (`40`-bar H4 Donchian breakout, `40`-day D1 return sign, `2.5x ATR_H4` stop/trail) are **INSPIRED BY** the cited trend-following literature (Moskowitz, Ooi & Pedersen 2012, `10.1016/j.jfineco.2011.11.003`; Hurst, Ooi & Pedersen 2017, `10.3905/jpm.2017.44.1.015`), **NOT derived from it**. The cited papers study **monthly rebalancing horizons** across diversified portfolios of **58–67 exchange-traded futures markets**.
>
> **Transfer Risks to Single-Asset XAUUSD CFD:**
> 1. *Horizon shift:* H4 Donchian breakouts (~7 trading days) operate much faster than monthly TSMOM, increasing whipsaw frequency and turnover.
> 2. *Single-asset concentration:* Gold alone has materially lower Sharpe and longer multi-year flat/drawdown periods (e.g., 2013–2018) than a 58–67 market portfolio.
> 3. *CFD execution & carry drag:* Retail/demo XAUUSD CFDs carry wider spreads than institutional COMEX futures plus **negative daily overnight swap financing** on multi-day holds (explicitly modeled in J4).
> 4. *Demo-server quote risk:* Historical `MetaQuotes-Demo` Bid-only quotes (`2005–2025`) may differ from real executable live-broker fills.

### 2.2 Signal-to-Trade Mapping (One Position at a Time) (K4)
- Strict **one open position per strategy at a time**; causal fill at bar `t+1` open (BUY at `ask_open + slip`, SELL at `bid_open - slip`; shorts stop out on **synthetic Ask high** per J4; SL-first per A2; never across unplanned gaps per A3).
- J5 signals (`542` for `H1-V2`) used a minimum holding cooldown (`20` H4 bars ≈ `3.3d`) without looking at prices; realized trades may be lower because winning trend trades hold longer (`~5–18d`).

### 2.3 Exact Strategy Rules
- **Step 1 (PRIMARY — Trial #4): `H1-V2` (`v13_h1_h4_tsmom`):** UTC-rebuilt H4 close breakout above/below `40`-bar Donchian channel + strictly completed `D1` `40`-day return sign; `2.5x ATR_H4(14)` initial stop (`[100, 15000]` pts) + monotonic Chandelier trail (`2.5x ATR_H4`); uncapped TP; opposite-signal exit at `t+1` open; no new entries during `21:00–01:00 UTC` rollover; J4 multi-day swap financing.
- **Step 2 (EXPLORATORY — ONLY if H1 passes): `H2-V2` (`v13_h2_h1_ny_expansion`):** Merged into S2-C family (`s2_c` prior failed trial logged); UTC H1 NY open (`12:00–16:00 UTC`) breakout of `07:00–12:00 UTC` range when `range / ATR_H1(20) <= 1.2`; `1.5x ATR_H1` SL, `2.0R` TP, `20:00 UTC` calendar close.
- **Step 3 (OPTIONAL — ONLY if H2 passes): `H3-V1` (`v13_h3_h4_shock_reversion`):** UTC H4 counter-trend when `|close - open| >= 2.0 * ATR_H4(14)` and completed `D1 ADX(14) < 22`; `1.5x ATR` SL, `1.0R` TP, `4`-bar time stop. (`266 < 300` signals → `DIAGNOSTIC ONLY` even if reached.)

---

## 3. L1 Power Reconciliation & L3 Pre-Declared Classification

### 3.1 Declared Planning Parameters (L1)
- **Planning `sigma_R = 1.63`** (empirical dispersion of right-skewed trend-following payoffs from K6/L1: `62%` `-1R` stops, `38%` right-skewed winners; conservative vs. symmetric `1.30`).
- **Planning `rho = 0.10`** (conservative lag-1 serial dependence across consecutive multi-day H4 trend trades; `N_eff = N * (1 - rho) / (1 + rho) = 0.818 * N`).
- **Target Annual Edge:** `>= +5.0R/yr` at `alpha = 0.025` one-sided over `20.47` years (`245` calendar months).

### 3.2 Recomputed K5 Analytic Power (`sigma_R = 1.63`, `alpha = 0.025`)
| Haircut (`N`, rate/yr) | `mu_trade` (`+5R/yr`) | `rho` | `N_eff` | Analytic Power | 80% MDE (`per yr`) | Pre-Declared Classification (L3) |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| **100% (`542`, `26.5/y`)** | `+0.1888R` | `0.00` | `542.0` | `76.9%` | `+5.19R/yr` | `MARGINAL (70–80%)` |
| **100% (`542`, `26.5/y`)** | `+0.1888R` | **`0.10` *(plan)*** | **`443.5`** | **`68.4%`** | **`+5.74R/yr`** | **`UNDERPOWERED (<70%)`** |
| **75% (`407`, `19.9/y`)** | `+0.2515R` | `0.00` | `407.0` | `87.5%` | `+4.50R/yr` | `RUN (>=80%)` |
| **75% (`407`, `19.9/y`)** | `+0.2515R` | **`0.10` *(plan)*** | **`333.0`** | **`80.4%`** | **`+4.98R/yr`** | **`RUN (>=80%)`** |
| 50% (`271`, `13.2/y`) | `+0.3777R` | `0.10` | `221.7` | `93.2%` | `+4.06R/yr` | `FAILS <300 TRADE GATE` |

### 3.3 L1 300-Seed Empirical Power Curve & Reconciliation (`results/s2/l1_power_reconciliation/l1_power_reconciliation.json`)
Verified across **300 seeds per level** (`B = 2000`, `245` calendar-month blocks, simulated `sigma_R = 1.63–1.64`):

| Planted Edge | `N = 542 (100%)` Sim `sigma_R` | `N = 542` Empirical Power (`300` seeds, Wilson 95% CI) | Normal Analytic (`rho=0` / `rho=0.10`) | `N = 407 (75%)` Empirical Power (`300` seeds) |
| :--- | ---: | :--- | :--- | :--- |
| `+0.0R/yr` *(null)* | `1.643` | `10 / 300` (`3.33%`, `[1.82, 6.03]%`) | `2.50%` / `2.50%` | `4 / 300` (`1.33%`, `[0.52, 3.38]%`) |
| `+3.0R/yr` | `1.634` | `114 / 300` (`38.00%`, `[32.69, 43.61]%`) | `36.48%` / `30.87%` | `143 / 300` (`47.67%`, `[42.08, 53.31]%`) |
| **`+5.0R/yr` *(target)*** | **`1.644`** | **`240 / 300` (`80.00%`, `[75.11, 84.13]%`)** | **`76.25%` / `67.69%`** | **`275 / 300` (`91.67%`, `[87.99, 94.29]%`)** |
| `+7.5R/yr` | `1.631` | `298 / 300` (`99.33%`, `[97.60, 99.82]%`) | `98.14%` / `95.52%` | `300 / 300` (`100.00%`) |
| `+10.0R/yr` | `1.634` | `300 / 300` (`100.00%`) | `99.97%` / `99.82%` | `300 / 300` (`100.00%`) |

- **Exact Reconciliation of K6 (`92.0%`) vs. Analytic (`~77%` / `68.4%`):**
  1. **50-seed sampling variance (`+12.0%`):** K6's 50-seed draw averaged `+5.66R/yr` instead of `+5.00R/yr`. Expanding to 300 seeds (`realized = +5.08R/yr`) brings empirical power directly down from `92.0%` to **`80.00%`**.
  2. **Right-skewness under percentile bootstrap (`+3.75%`):** K6's 92% power came mainly from its harness using `sigma_R ~ 1.45` (L1 uses `1.63`), not only seed noise. The bootstrap's extra power vs the Normal analytic comes with a null false-positive rate of `3.33%`, so the conservative planning power is **`68.4%`**.
  3. **Conservative trade-level AR(1) ESS penalty (`-8.5%`):** Applying full trade-to-trade `rho = 0.10` (`N_eff = 443.5`) yields the conservative analytic planning bound **`68.4%` (`UNDERPOWERED`)**, whereas intra-month clustering in K6/L1 induces milder variance inflation (`80.0%`).

### 3.4 Pre-Declared L3 Running Decision & Minimum Trade Count
- **Classification under planning `sigma_R = 1.63, rho = 0.10`:** **`UNDERPOWERED (< 70%)`** at `100%` signals (`68.4%`; `MARGINAL 76.9%` at `rho = 0`; `RUN 80.4%` at `75%` haircut).
- **Pre-Declared User Authorization Rule (L3):** Because the conservative planning classification is `UNDERPOWERED` / `MARGINAL`, **the user has explicitly chosen to run `H1-V2` anyway as a single-trial test (Trial #4 of 41): a positive result passing all gates is valid; a 95% month-block CI that includes `0` is classified strictly as `INCONCLUSIVE` (not strong proof of zero edge).**
- **Minimum Realized Trade Count (K5):** `N_min = 300` realized non-overlapping trades. If actual trades `< 300`, mandatory verdict is **`INCONCLUSIVE` — NO `PASS` POSSIBLE**.

---

## 4. Controls, Stress Tests, Consistency Rule (L5) & E6-Style Decision Table

- **Controls & Benchmarks (K7):** Matched random entry (`200` draws: side mix + holding time + calendar), direction placebo, **time-in-market-matched buy-and-hold benchmark**, Long vs. Short split, `1x` & `2x` era spread stress, `1x` & `2x` swap stress.
- **Consistency Rule (K7, change `13/20 → 10/20` logged in `peeking_log.jsonl` per L5 BEFORE any outcome was seen):**
  - Hard gate: positive net R in **`>= 10 of 20` full calendar years (`>= 50%`)** AND **`>= 2 of 3` sub-eras** (`2005–2011`, `2012–2018`, `2019–2025-06`, none `< -15R`).
  - Concentration diagnostic & declared consequence: if `max_single_year_share > 35%` (or `max_month > 20%`), run **leave-best-year-out** — if net expectancy turns `<= 0` without the single best year, downgrade to **`INCONCLUSIVE (SINGLE-YEAR DEPENDENT)`** (no PASS).

| Criterion (Primary `1x` J4 era spread + `1x` swap on `2005-01-01 → 2025-06-19`) | Pass Threshold |
| :--- | :--- |
| Realized non-overlapping trades (K5) | `>= 300` (`< 300` → mandatory `INCONCLUSIVE`) |
| Month-block bootstrap 95% CI lower bound (`B = 2000`, `alpha = 0.025` one-sided) | `month_block_ci95_low_r > 0` (CI includes `0` → `INCONCLUSIVE` per L3) |
| Matched random-entry control & direction placebo | `net_expectancy_r > random_p95_net_r` AND `> placebo_net_r` |
| Time-in-market-matched buy-and-hold benchmark | Reported; non-drift alpha / risk-adjusted comparison |
| `2x` era spread stress (`+ 1x` swap) AND `2x` swap stress (`+ 1x` spread) | Both `net_expectancy_r > 0` |
| Sub-era & yearly consistency + leave-best-year-out consequence (K7) | `>= 10/20` yrs, `>= 2/3` sub-eras, leave-best-year-out `> 0` if `max_year > 35%` |
| `2004` sensitivity & DSR (`N = cumulative`, `prior_trials = "unknown"`) | Reported transparently |

- **Kill Rule:** If `H1-V2` does not PASS every gating row above, **STOP** (`INCONCLUSIVE` or `NO EDGE FOUND`), do **NOT** test `H2-V2` or `H3-V1`, try **zero** rescue variants, and keep **Validation & OOS 100% locked**.
