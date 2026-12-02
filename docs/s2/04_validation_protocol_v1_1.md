# Stage S2 — Validation Protocol v1.1 (FROZEN PRE-REGISTRATION)

**Supersedes:** `04_validation_protocol_v1.md` (v1.0). Any subsequent modification requires a new protocol version (v1.2+) and a new `MANIFEST` SHA-256 hash before any run.
**Status:** FROZEN BEFORE ANY PHASE 3 EXECUTION (covered by `MANIFEST_v1.1.sha256`).
**Scope:** Simulation and MT5 demo research only. Passing a gate is **not** proof of future profitability and does not authorize unattended real-money trading. Every result produced under this protocol is labelled **`CONDITIONAL`**.

---

## 1. Immutable Dataset & Partition Lock

- **Dataset:** `C:\xau-trading-data\XAUUSD_M5_raw.csv` (99,999 M5 candles, UTC).
- **Required SHA-256:** `2f5de132d11395b829d0622be4c1ac61589f0896bf6774b9c36e317c868172f3`. Every runner invocation MUST verify this hash before loading.
- **Partitions (UTC, start inclusive / end exclusive):**
  - **Training:** `2025-06-20` → `2026-04-01` (54,669 candles, 237 segments)
  - **Validation:** `2026-04-01` → `2026-08-01` (22,881 candles, 87 segments)
  - **Out-of-Sample (OOS):** `2026-08-01` → `2026-11-28` (22,449 candles, 85 segments) — **READ-ONLY, touched at most once after Validation review and explicit user sign-off.**

---

## 2. Symbol Contract Spec & Conditional Cost Model (Amendment A1)

### 2.1 MT5 Symbol Metadata Assertion (Fail Loudly)
- `SymbolSpec(symbol, point_size, digits, contract_size)` MUST be loaded from MT5 symbol info / frozen symbol config export.
- For `XAUUSD`, the harness **MUST assert `point_size == Decimal("0.01")` and `digits == 2`**. If `point_size != Decimal("0.01")`, execution **fails loudly** (`ValueError`) rather than silently mis-scaling costs.
- All spread, slippage, and commission price conversions derive strictly from `SymbolSpec.point_size` and `SymbolSpec.contract_size` (`100` oz/lot) using Python `Decimal` (`NUMERIC(20,8)` precision).

### 2.2 Spread Tiers (Frozen)
Per `MT5_M5_Spread_Investigation_Report.md` (98.87% correspondence → FAIL), the CSV `spread_points` column is **never** used as a trading-cost source.

| Tier | Normal Spread | Role in Protocol | Rollover Sensitivity (`22:00–01:00 UTC`) |
| --- | ---: | --- | ---: |
| **Low (Sensitivity)** | `15 points` (`15 × point_size`) | Reported as optimistic sensitivity | `30 points` (report-only) |
| **Primary (Gate Tier)** | **`25 points` (`25 × point_size`)** | **ALL release gates are judged here** | **`50 points` (report-only)** |
| **Stress (Sensitivity)** | `35 points` (`35 × point_size`) | Reported as adverse sensitivity | `70 points` (report-only) |

### 2.3 Explicit Slippage & Commission Allowances
- **Slippage allowance:** `5 points` (`$0.05`) per side (`10 points` round-trip) applied adversely on every entry and exit. Audited separately from commission.
- **Commission estimate:** `$7.00` per standard `1.00` lot round-trip (`$3.50`/side = `7 points` round-trip at `contract_size = 100`). Explicitly marked **`ESTIMATE_UNVERIFIED`** per Baseline v1.1 Section 7 unless derived from actual closed MT5 broker deals.
- **No Double-Counting:** Spread is embedded in executable Bid/Ask prices; commission + slippage are tracked separately.
- **Total Effective Round-Trip Friction at Primary Gate Tier (`25` pts):** `25` (spread) + `10` (slippage) + `7` (commission, `ESTIMATE_UNVERIFIED`) = **`42 points`**.
- **Conditional Label:** Every metric table and summary report MUST carry **`CONDITIONAL (simulated spread/slippage + ESTIMATE_UNVERIFIED commission)`**.

---

## 3. Execution, Intra-Candle & Gap Rules (Amendments A2 & A3)

### 3.1 Entry & Intra-Candle Ordering (Amendment A2)
- **Entry Fill:** Signal on completed candle `t` (known at `t + 5 min`) enters at `t + 1` open:
  - Long entry: `Open[t+1] + spread + entry_slippage`
  - Short entry: `Open[t+1] - entry_slippage`
- **Same-Candle SL vs TP / +1R Conflict:** If both Stop-Loss and Take-Profit (or the `+1R` partial close target) are reachable within the same M5 candle `[Low, High]`, **the stop-loss is ALWAYS assumed hit first** (conservative worst-case ordering).
- **Gap-Through-Stop:** If a candle opens beyond the active stop level (`Open < stop` for long, `Open > stop` for short), the stop fills at the **worse of `Open` or `stop`**, plus adverse exit slippage (and spread for short exit).
- **Monotonic Trailing Stop:** Evaluated on closed candles only; stop may tighten, **never** widen.

### 3.2 Calendar Closes vs Unplanned Data Holes (Amendment A3)
- **Planned Exits (Calendar-Known Only):** Only calendar-known market boundaries may be used as planned exits:
  1. Strategy session end (`session_filter.allowed_utc_windows` end)
  2. Daily rollover boundary (`22:00 UTC`)
  3. Friday weekend market-close boundary
- **Unplanned Data Holes (Zero Foresight):** The simulator MUST NEVER inspect future timestamps to exit ahead of an unplanned data gap (`D` / `C` interruptions).
- **GAP_INTERRUPTED Valuation Rule:** If a position is still open when an unplanned timestamp discontinuity (`dt > 300s` that is not a calendar-known close) occurs:
  - The trade is marked **`GAP_INTERRUPTED`** (counted and reported separately, **never dropped**).
  - It is valued conservatively at the **worse of** the active `stop_loss` level OR the **first post-gap candle's `Open`** (plus adverse exit slippage/spread).

---

## 4. Sample-Size Pre-Audit, Peeking Log & Gate Scope (Amendments A4, C3, C4)

### 4.1 Signal-Count-Only Pre-Audit Rules (Pre-Declared — Condition C3)
- **Partitions read:** `Training` (`2025-06-20 → 2026-04-01`) and `Validation` (`2026-04-01 → 2026-08-01`) **ONLY**. `OOS` is never read.
- **Outputs strictly limited to counts:** `total_candles`, `buy_signals`, `sell_signals`, `hold_signals`, `directional_signals`, `upper_bound_trade_estimate` (explicitly an upper bound, not a real trade count), `spaced_signal_count` (collapsing signals closer than each strategy's declared `time_stop_bars` within each segment — uses **zero prices**), and `MDE` at 95% CI / 80% power for `σ_R ∈ {1.0, 1.25, 1.5}` (explicitly stating `σ_R` is an assumption). **Zero P&L, zero fills, zero timestamp lists, zero price-outcome data.**
- **Zero-Adaptation Rule:** No parameter, threshold, rule, or session window may be changed because of the audit results. Any subsequent change requires **Protocol v1.2**, a new manifest hash, and must be logged as exploration in `results/s2/peeking_log.jsonl`.
- **Peeking Log:** The audit itself is logged in `results/s2/peeking_log.jsonl` with UTC date, git commit hash, input dataset SHA-256, and output SHA-256.

### 4.2 Scope of the `>= 300` Trades Gate & Pre-Declared Consequence (Condition C4)
- **Primary Demo-Readiness Gate (`>= 300` trades):** Evaluated per partition AND on **pooled `Training + Validation`**, and reported separately on `OOS`.
- **Pre-Declared Consequence:** Any strategy marked **`INSUFFICIENT SAMPLE EXPECTED`** on pooled `Training + Validation` (using its spaced signal count) **may still be run** for diagnostic completeness, **but its final verdict CANNOT exceed `INCONCLUSIVE` — no `PASS` is possible**. Never loosen the `300`-trade gate. Extending the dataset is solely the user's decision and requires a new frozen protocol (`v1.2`) first.

---

## 5. Trials Ledger, Exact 41-Trial Cap & Multiple-Testing (Amendment A5)

### 5.1 Exact Derivation of the 41-Trial Global Cap
| Component | Fixed Default | Max Justified Grid Variants | Subtotal |
| --- | ---: | ---: | ---: |
| **S2-A** Trend-Pullback | 1 | 8 | 9 |
| **S2-B** Pullback-Window State Machine | 1 | 8 | 9 |
| **S2-C** Session/Volatility Breakout | 1 | 8 | 9 |
| **S2-D** Range Mean-Reversion | 1 | 8 | 9 |
| **Rule-Based Selector** | 1 | 4 | 5 |
| **Total Global Cap** | **5** | **36** | **41** |

- Every evaluated configuration appends an immutable JSON line to `trials_ledger.jsonl` (`trial_id`, `timestamp_utc`, `protocol_sha256`, `dataset_sha256`, `strategy_id`, `config_sha256`, `partition`, `cost_tier_points`, `seed`, `trade_count`, `net_expectancy_r`, `profit_factor`, `max_drawdown_pct`, `sharpe_per_trade`).
- **Prior Trials Disclosure:** S1 SMA work and any undocumented prior visual/manual exploration are recorded explicitly as **`prior_trials: "unknown"`** in DSR/PBO outputs, noting that computed DSR is an *upper bound* on true statistical significance.

---

## 6. Metrics, Controls, Walk-Forward & Selector Baselines (Amendment A6)

- **Result Unit (`R`):** `1R = |entry_fill - original_stop_loss|` (Decimal, `> 0`). All exposure labelled **"estimated risk"**, never "maximum loss" or "safe".
- **Metrics:** `trade_count`, `net_expectancy_r` + **95% Bootstrap CI** (`B = 2,000`, seed `20261128`), `net_profit_factor`, `max_drawdown_pct` (at `0.5%` estimated risk per `1R`), scratch/breakeven count (`|Net R| <= 0.10R`), win rate & `avg_win / avg_loss`, `gap_interrupted_count`, `MDE`, `DSR`.
- **Null Controls (Seed `20261128`):** Random-entry control (matched trade count & session distribution, `200` draws) and Direction placebo (`BUY ↔ SELL` flip).
- **Walk-Forward & Selector Baselines (Amendment A6):**
  - Fold 1: Train `2025-06-20 → 2025-12-01` → Test `2025-12-01 → 2026-02-01`
  - Fold 2: Train `2025-06-20 → 2026-02-01` → Test `2026-02-01 → 2026-04-01`
  - Fold 3 (Validation): Frozen from Training → Test `2026-04-01 → 2026-08-01`
  - **"Best single strategy" baseline** is selected **per fold using ONLY that fold's training window** (never peeking at the fold's test window).
  - **Regime thresholds** are fixed a priori (see `03_regime_and_advisor_spec.md`); ATR percentile and all regime features use strictly backward rolling/expanding data `≤ t`.
  - **No LLM in historical backtests.** Ship gate applies strictly to the deterministic rule-based selector.

---

## 7. Mode 1 Isolation, News & Advisor Rules (Amendments A7, A8, A9)

- **Mode 1 Isolation (A7):** User strategies run on `Training` / `Validation` ONLY — **never** on the platform `OOS` partition. Each user has an isolated `user_trials_ledger_<user_id>.jsonl`. Hard limits enforced by validator & runner: max `10` indicators, max `8` conditions/side, max JSON size `32 KB`, max nesting depth `6`, max runtime `30s`, max memory `256 MB`.
- **News Blackout (A8):** Marked **`UNTESTABLE`** in historical backtests (no bundled historical calendar for `2025-06-20 → 2026-11-28` UTC); live-demo safety rule only, zero credit in backtest metrics.
- **Advisor Forward Evaluation (A9):** Pre-registered for `4–8 weeks` continuous MT5 demo forward test comparing `advisor_accepted` sessions vs `default_single` on Net R expectancy after actual broker deal costs. Recommendations carry `expires_at_utc` (`+30m`). Zero account IDs, balances, or tokens sent to external LLMs.

---

## 8. Release Gates (Judged at `25`-Point Conditional Spread Tier)

| Gate | Frozen Threshold | Verdict on Failure |
| --- | --- | --- |
| Trade Count | `>= 300` (pooled Train+Val; reported separately on OOS) | `INSUFFICIENT SAMPLE` (never loosen) |
| Net Profit Factor | `>= 1.50` | `NO EDGE` / `INCONCLUSIVE` |
| Max Drawdown | `<= 8.0%` (at `0.5%` estimated risk/R) | `NO EDGE` |
| Win/Loss Profile | Reference `60–75%` win rate with `avg_win >= 0.8× avg_loss` | Flagged; TP-shrinking rejected |
| Null Controls | Net R `> 0` (95% CI `> 0`) AND beats random-entry + direction placebo | `NO EDGE` |
| Rule-Based Selector | Walk-forward Net R beats per-fold best single AND random choice | Do not ship selector |
| Demo Forward Test | 4–8 weeks MT5 demo (post-S2) | Required before demo promotion |
