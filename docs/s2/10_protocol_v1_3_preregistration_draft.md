# Protocol v1.3 Pre-Registration DRAFT (F4, Revised per K3–K7)

> **STATUS: `DRAFT — NOT FROZEN, NOT RUN.`**  
> **No P&L run, no v1.3 freeze, and no Validation/OOS access is authorized until you explicitly approve this draft and we freeze `MANIFEST_v1.3.sha256` + git tag.**

---

## 1. Design, Primary Window, Caveats & Trial Budget (K3, J6)

- **Selected Design:** **Design `(b)` — Single Pre-Declared Canonical Primary Variant (`H1-V2`) on Full Primary Window + Fixed-Sequence Testing (`H1 → H2 → H3`)** at full one-sided `alpha = 0.025` (exact family-wise error rate control `alpha_FWER = 0.025`).
- **Primary Evaluation Window (K3 — pre-declared `8%` rule kept unchanged):** **`2005-01-01 → 2025-06-19` (`20.47` years)** from verified UTC-converted `MetaQuotes-Demo` H1 bars (`DATA_MANIFEST.sha256`), with H4 and D1 rebuilt causally in true UTC (`00/04/08/12/16/20 UTC`). Failing year `2004` (`8.99% > 8.0%`) is reported separately as a sensitivity only.
- **Demo-Server Historical Caveat (K3):** Old `MetaQuotes-Demo` history (especially `2005–2012`) consists of demo-server quotes that may differ from real executable live-broker prices, liquidity, and fills. All results remain `CONDITIONAL` and require live/licensed-feed cross-check and forward demo validation.
- **Trial Budget:** `41` total (`3` consumed in v1.2.1; **`38` remaining**). Under Design `(b)`, fixed-sequence testing consumes `1` trial if H1 fails, `2` if H1 passes and H2 fails, or at most `3` if both pass. Every DSR calculation reports **`prior_trials = "unknown"`** (upper-bound DSR).
- **Locked Partitions:** `Validation` (`2026-04-01 → 2026-08-01`) and `Out-of-Sample` (`2026-08-01 → 2026-11-28`) remain **100% locked** and serve strictly as **sanity checks only** (sign & drawdown vs. expectation; no statistical significance claim).

---

## 2. Full Definitions of `H1-V2`, `H2-V2`, and `H3-V1` + Literature Mapping & Provenance (K4)

### 2.1 Provenance of `H1-V2` Canonical Selection (K4)
- **Before J5 Counts:** `H1-V2` (`L = 40` H4 Donchian, `K = 40` D1 return sign, `2.5x ATR_H4` stop & Chandelier trail) was explicitly designated as the **single pre-declared literature-canonical primary variant** in `docs/s2/10_protocol_v1_3_preregistration_draft.md` during the **H3/H5 revision at `2026-12-03 00:14 CET`** — **prior to** the MT5 demo availability check (`2026-12-03 00:33 CET`), **prior to** the J1 MT5 export (`2026-12-03 02:09 CET`), and **prior to** the J5 count-only audit (`2026-12-03 02:09 CET`).
- *(Transparency note: `docs/s2/10_protocol_v1_3_preregistration_draft.md` has intentionally NOT been committed yet because v1.3 is NOT frozen; the last git commit is `986f89a` from `2026-12-02 08:09 +0100` for v1.2.1. The timestamped conversation transcript records the exact H3/H5 write at `2026-12-03 00:14:40 +0100` before any MT5 data existed.)*

### 2.2 How Signals Map to Realized Trades (One Position at a Time) (K4)
- **Strict Single-Position Rule:** At most **one open position per strategy at any time**. While a position is open, all subsequent entry signals are ignored until the open trade exits via SL, trailing stop, TP, time-stop, or opposite-direction exit.
- **Causal Next-Bar Fill:** A signal triggered at the close of bar `t` enters strictly at the open of bar `t+1` (BUY at `ask_open + slip`, SELL at `bid_open - slip`; never same-bar fill; never across an unplanned data hole per Amendment A3).
- **Why J5 "Signals" Are an Upper Bound on Trades:** The J5 count-only audit used a fixed non-overlapping cooldown (`L // 2 = 20` H4 bars ≈ `3.3` trading days for `H1-V2`; `1` trade/day/session for `H2-V2`; `4` H4 bars for `H3-V1`) as a **minimum holding bound** without looking at prices or exits. In a real simulation, winning trend trades on `H1-V2` hold longer than `20` H4 bars (`~5–18` days) while stopped-out trades exit faster (`~1–4` days), so realized trades can be **lower** than J5's `542` (modeled in K5 via `75%` and `50%` haircuts).

### 2.3 Exact Strategy Definitions & Literature Mapping

#### Step 1 (PRIMARY): `H1-V2` — H4 Time-Series Momentum / Volatility-Scaled Breakout (`v13_h1_h4_tsmom`)
- **Literature Mapping:** Moskowitz, Ooi & Pedersen (2012, *JFE*, `10.1016/j.jfineco.2011.11.003`) & Hurst, Ooi & Pedersen (2017, *JPM*, `10.3905/jpm.2017.44.1.015`). Maps the literature's medium-horizon positive-sign time-series momentum filter (`K = 40` trading days ≈ 2 months, matching the 1–3 month fast/medium TSMOM leg in Hurst et al.) + Donchian channel breakout (`L = 40` H4 bars ≈ 7 trading days) + volatility-scaled risk (`ATR_H4(14)`).
- **Timeframes:** Signal/execution on UTC-rebuilt `H4` (`00/04/08/12/16/20 UTC`); macro trend-sign filter on strictly completed UTC `D1` bars (`d1_close_epoch <= h4_open_epoch`).
- **Entry Trigger (at H4 bar `t` close, fills at `t+1` open):**
  - **BUY:** `H4_close[t] > max(H4_high[t-40 : t])` AND `D1_close[d] > D1_close[d-40]` (strictly positive 40-day return).
  - **SELL:** `H4_close[t] < min(H4_low[t-40 : t])` AND `D1_close[d] < D1_close[d-40]` (strictly negative 40-day return).
  - **Rollover Guard:** No new entries during `21:00–01:00 UTC` rollover window.
- **Stop Loss & Exits (J4 Ask-Side Short Stops + A2 SL-First):**
  - Initial Stop: `2.5 * ATR_H4(14)` from entry fill (clamped `[100, 15000]` pts = `$1.00–$150.00`). Shorts trigger SL on **synthetic Ask high** (`ask_high >= stop_loss`).
  - Trailing Stop: Causal Chandelier trail (`highest_high_since_entry - 2.5 * ATR_H4(14)` for longs; `lowest_low_since_entry + 2.5 * ATR_H4(14)` for shorts), evaluated on closed H4 bars only, monotonic (tightens only, never widens).
  - Take Profit: None (uncapped right tail — core mechanism of trend-following).
  - Opposite Signal Exit: Exit at `t+1` open if opposite-direction entry signal fires.
  - Multi-Day Swap Financing (J4): Charged per daily rollover crossed (triple-swap Wednesday).
- **Robustness-Only Variants (NOT Selection):** `H1-V1` (`L=20, K=20, 2.0x ATR`) and `H1-V3` (`L=60, K=60, 3.0x ATR`) run ONLY if `H1-V2` passes, strictly as parameter-stability diagnostics.

#### Step 2 (EXPLORATORY, TESTED ONLY IF H1 PASSES): `H2-V2` — H1 NY Open Volatility-Compression Breakout (`v13_h2_h1_ny_expansion`)
- **Literature Mapping:** Andersen & Bollerslev (1998, *JF*, `10.1111/0022-1082.85732`) & Bollerslev & Domowitz (1993, *JF*, `10.1111/j.1540-6261.1993.tb04760.x`). Merged into the **S2-C breakout family** (failed `s2_c_session_breakout`, Trial #3, counts as a prior failed trial in this family).
- **Entry Trigger (UTC H1 bars, max 1 trade/day):**
  - Pre-session range measured over `07:00–12:00 UTC` (`pre_hi`, `pre_lo`, `pre_rng = pre_hi - pre_lo`).
  - Compression filter: `pre_rng / ATR_H1(20) <= 1.2`.
  - Breakout window: `12:00–16:00 UTC` (NY COMEX open). **BUY** if `H1_close > pre_hi`; **SELL** if `H1_close < pre_lo`; fills at next H1 open.
- **Stop Loss & Exits:** Initial SL = `1.5 * ATR_H1(20)` (ask-side for shorts); `TP = 2.0R`; mandatory calendar close at `20:00 UTC` (no overnight hold).

#### Step 3 (OPTIONAL / LOW PRIOR, TESTED ONLY IF H2 PASSES): `H3-V1` — H4 Post-Shock Liquidity-Provision Mean Reversion (`v13_h3_h4_shock_reversion`)
- **Literature Mapping:** Nagel (2012, *RFS*, `10.1093/rfs/hhs066`) & Lo & MacKinlay (1990, *RFS*, `10.1093/rfs/3.2.175`).
- **Entry Trigger (UTC H4 bars):**
  - Non-trending filter: strictly completed `D1 ADX(14) < 22.0`.
  - Shock trigger: `|H4_close - H4_open| >= 2.0 * ATR_H4(14)`. **BUY** after negative shock (`close < open`), **SELL** after positive shock (`close > open`); fills at next H4 open.
- **Stop Loss & Exits:** Initial SL = `1.5 * ATR_H4(14)` (ask-side for shorts); fixed `TP = 1.0R`; strict time stop at `4` H4 bars (`16` hours).
- **Sample-Size Status:** `266` audited signals (`< 300` gate) → pre-labeled **`DIAGNOSTIC ONLY (INCONCLUSIVE)`** even if reached.

---

## 3. K5 Power Robustness for `H1-V2` (Haircuts, ESS & Pre-Declared Minimum Trade Count)

Target annual edge: **`>= +5.0R/yr`** at `alpha = 0.025` over `20.47` years, evaluated at both `sigma_R = 1.30` (F1/G1 baseline) and `sigma_R = 1.45` (skewed trend-following K6 payoff), across trade-count haircuts (`100% / 75% / 50%` of `542` signals) and effective-sample-size correction `N_eff = N * (1 - rho_1) / (1 + rho_1)`:

| Haircut (`N` trades, rate/yr) | `mu_trade` for `+5R/yr` | `rho_1` (lag-1 autocorr) | `N_eff` | Power (`sigma=1.30`) | Power (`sigma=1.45`) | 80% MDE (`sigma=1.45`) |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| **100% (`N = 542`, `26.5/yr`)** | `+0.1888R` | `0.00` | `542.0` | **92.2%** | **85.8%** | `+0.175R/tr` (`+4.62R/yr`) |
| 100% (`N = 542`) | `+0.1888R` | `0.10` | `443.5` | **86.4%** | `78.3%` | `+0.193R/tr` (`+5.11R/yr`) |
| 100% (`N = 542`) | `+0.1888R` | `0.20` | `361.3` | `78.9%` | `69.7%` | `+0.214R/tr` (`+5.66R/yr`) |
| **75% (`N = 407`, `19.9/yr`)** | `+0.2515R` | `0.00` | `407.0` | **97.4%** | **93.8%** | `+0.201R/tr` (`+4.00R/yr`) |
| 75% (`N = 407`) | `+0.2515R` | `0.10` | `333.0` | **94.2%** | **88.6%** | `+0.223R/tr` (`+4.43R/yr`) |
| 75% (`N = 407`) | `+0.2515R` | `0.20` | `271.3` | **89.0%** | **81.5%** | `+0.247R/tr` (`+4.90R/yr`) |
| **50% (`N = 271`, `13.2/yr`)** | `+0.3777R` | `0.10` | `221.7` | **99.1%** | **97.2%** | `+0.273R/tr` (`+3.61R/yr`) |

*(Fixed per-trade edge check at `mu = +0.1888R/trade`, `sigma = 1.30`: `N_min = 372` at `rho=0`, `455` at `rho=0.10`; at `sigma = 1.45`: `N_min = 463` at `rho=0`.)*

### Pre-Declared Minimum Realized Trade Count Gate (K5)
- **Hard Minimum Realized Trade Count:** **`N_min = 300` realized non-overlapping trades** (preserving the platform's 300-trade gate; at `N < 300`, `50%` haircut falls below 300 trades and a fixed `+0.19R` per-trade edge drops below 70% power).
- **Pre-Declared Verdict If `realized_trades < 300`:** Mandatory verdict **`INCONCLUSIVE (INSUFFICIENT REALIZED SAMPLE)` — NO `PASS` POSSIBLE**, regardless of point-estimate expectancy or CI.

---

## 4. K6 Month-Block Calibration & Empirical Power Curve (PASSED — No CI Fix Required)

Source: `results/s2/k6_h4_calibration/k6_h4_calibration.json` (**ZERO real data, ZERO trials consumed**; calendar-month blocks `N = 245` months `> ` typical H4 holding period, `B = 2000`, skewed trend-following payoff `sigma_R ≈ 1.63` with intra-month regime clustering `rho ≈ 0.10`):

- **300-Seed Null Calibration (`target ~2.5%`, `max <= 5.0%`):**
  - `N = 542 (100%)`: **`10 / 300 = 3.33%`** (95% Wilson CI `[1.82%, 6.03%]`) — **PASS (`<= 5.0%`)**
  - `N = 407 (75%)`: **`8 / 300 = 2.67%`** (95% Wilson CI `[1.36%, 5.17%]`) — **PASS (`<= 5.0%`)**
  - **Outcome:** Month-block percentile bootstrap (`B = 2000`) is well-calibrated under skewed trend-following returns; **no CI-method change needed**.
- **Planted-Edge Empirical Power Curve (`50` seeds/level, month-block `B = 2000`):**

| Planted Annual Net Edge | `N = 542 (100%)` Power (`sigma ≈ 1.63`) | `N = 407 (75%)` Power (`sigma ≈ 1.63`) |
| :--- | ---: | ---: |
| `+0.0R/yr` *(null)* | `1 / 50 (2.0%)` | `2 / 50 (4.0%)` |
| `+3.0R/yr` | `15 / 50 (30.0%)` | `25 / 50 (50.0%)` |
| **`+5.0R/yr` *(target)*** | **`46 / 50 (92.0%)`** | **`46 / 50 (92.0%)`** |
| `+7.5R/yr` | `50 / 50 (100.0%)` | `50 / 50 (100.0%)` |
| `+10.0R/yr` | `50 / 50 (100.0%)` | `50 / 50 (100.0%)` |

---

## 5. K7 Controls, Stress Tests, Consistency Justification & E6-Style Decision Table

### 5.1 Mandatory Controls & Benchmarks for `H1-V2`
1. **Matched Random-Entry Control (`200` draws):** Matches exact side mix (Long/Short %), holding-time distribution, and calendar era/month distribution. Must beat `random_p95_net_r`.
2. **Direction Placebo:** Invert every BUY ↔ SELL signal with identical stop/trail/swap rules. Must beat `placebo_net_r`.
3. **Time-in-Market-Matched Buy-and-Hold Benchmark:** Because XAUUSD rose from `~$430` (2005) to `~$3,350` (2025) (~`+10%/yr` secular drift), compute the net R of holding long XAUUSD over the **exact same calendar fraction / time-in-market** (and matched holding-window starts) to verify `H1-V2` adds genuine timing/short-side alpha rather than repackaging secular gold drift.
4. **Long vs. Short Split:** Report BUY and SELL separately (trades, net R, month-block 95% CI, PF, win rate, swap drag).
5. **Cost & Swap Stress Matrix (J4):**
   - `1x` era spread + `1x` swap (**Primary Gate Tier**)
   - `2x` era spread + `1x` swap (**Spread Stress Gate** — must stay `net_expectancy_r > 0`)
   - `1x` era spread + `2x` swap (**Swap Stress Gate** — must stay `net_expectancy_r > 0`)
   - `2x` era spread + `2x` swap (Combined worst-case sensitivity — reported).

### 5.2 Trend-Following Profit Concentration Justification & Declared Consequence (K7)
- **Justification:** Published trend-following studies (Hurst, Ooi & Pedersen 2017; Greyserman & Kaminski 2014) establish that trend-following payoffs are inherently **right-skewed ("crisis alpha")**: returns concentrate in major macro trend years (e.g., 2008, 2011, 2020, 2024) while range-bound years (e.g., 2013–2018) cluster near zero or slightly negative. Requiring `>= 65%` positive calendar years on single-asset gold trend-following contradicts the theoretical payoff distribution and would falsely reject a genuine trend-following edge.
- **Rescaled Hard Gate:** Positive net R in **`>= 10 of 20` full calendar years (`>= 50%`)** AND positive net R in **`>= 2 of 3` sub-eras** (`2005–2011`, `2012–2018`, `2019–2025-06`, with no sub-era `< -15R`).
- **Concentration Diagnostic & Declared Consequence:** Report `max_single_year_share_pct` (threshold `35%`) and `max_single_month_share_pct` (threshold `20%`) as diagnostics. **Declared Consequence:** If `max_single_year_share_pct > 35%`, execute a **leave-best-year-out sensitivity check**:
  - If `month_block_ci95_low_r > 0` *without* the single best calendar year → `PASS (CONCENTRATED — DIAGNOSTIC FLAGGED)`.
  - If removing the single best calendar year causes `net_expectancy_r <= 0` → **downgrade verdict to `INCONCLUSIVE (SINGLE-YEAR DEPENDENT)` — NO PASS**.

### 5.3 E6-Style Decision Table & Kill Rule
| Criterion (Primary `1x` J4 era spread + `1x` swap on `2005-01-01 → 2025-06-19`) | Pass Threshold |
| :--- | :--- |
| Realized non-overlapping trade count (K5) | `>= 300` (if `< 300` → mandatory `INCONCLUSIVE`, no PASS) |
| Month-block bootstrap 95% CI lower bound (`B = 2000`, `alpha = 0.025` one-sided) | `month_block_ci95_low_r > 0` |
| Matched random-entry control (side + holding time + calendar) | `net_expectancy_r > random_p95_net_r` |
| Direction placebo | `net_expectancy_r > placebo_net_r` |
| Time-in-market-matched buy-and-hold benchmark | Reported; beats on risk-adjusted R/DD or demonstrates non-drift alpha |
| `2x` era spread stress (`+ 1x` swap) | `net_expectancy_r_2x_spread > 0` |
| `2x` swap stress (`+ 1x` era spread) | `net_expectancy_r_2x_swap > 0` |
| Sub-era & yearly consistency (K7) | `>= 10/20` positive years, `>= 2/3` positive sub-eras, no sub-era `< -15R` |
| Single-year concentration diagnostic (K7) | If `max_year > 35%`, must stay `net_r > 0` leave-best-year-out (else `INCONCLUSIVE`) |
| `2004` sensitivity & DSR (`prior_trials = "unknown"`) | Reported transparently |

- **Kill Rule:** If `H1-V2` fails ANY gating criterion above, **STOP IMMEDIATELY** (`NO EDGE FOUND` or `INCONCLUSIVE`), do **NOT** test `H2-V2` or `H3-V1`, try **zero** rescue variants, and keep **Validation and OOS 100% locked**.
