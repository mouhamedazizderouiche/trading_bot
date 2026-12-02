# [SUPERSEDED BY v1.1] Stage S2 — Validation Protocol v1.0

> **SUPERSEDED:** This v1.0 draft is superseded by [`04_validation_protocol_v1_1.md`](04_validation_protocol_v1_1.md) and `MANIFEST_v1.1.1.sha256`. Do not use for any S2 runs.

**Status:** SUPERSEDED (retained for audit trail only).
**Scope:** Simulation and MT5 demo research only. Passing a gate is **not** proof of future profitability and does not authorize unattended real-money trading. Every result produced under this protocol is labelled **`CONDITIONAL`**.

---

## 1. Immutable Dataset & Partition Lock

- **Dataset:** `C:\xau-trading-data\XAUUSD_M5_raw.csv` (99,999 M5 candles, UTC).
- **Required SHA-256:** `2f5de132d11395b829d0622be4c1ac61589f0896bf6774b9c36e317c868172f3`. Every runner invocation MUST verify this hash before loading.
- **Partitions (UTC, start inclusive / end exclusive):**
  - **Training:** `2025-06-20` → `2026-04-01` (54,669 candles, 237 segments)
  - **Validation:** `2026-04-01` → `2026-08-01` (22,881 candles, 87 segments)
  - **Out-of-Sample (OOS):** `2026-08-01` → `2026-11-28` (22,449 candles, 85 segments) — **READ-ONLY, touched at most once after Validation review and explicit user sign-off.**
- **Causality & Gap Rules:**
  - Signal generated on completed candle `t` is known at `t + 5 min` and fills at earliest at `t + 1` open.
  - Indicators, state machines, and positions reset at all 408 timestamp discontinuities (409 contiguous segments). No entry or open position may cross a gap; open positions are closed at the last bar before a gap.

---

## 2. Conditional Cost Model (Decimal Discipline)

Per `MT5_M5_Spread_Investigation_Report.md` (98.87% correspondence → FAIL), the CSV `spread_points` column is **excluded** as a trading-cost source.

### 2.1 Point Definition (MT5 Contract Spec)
- For standard 2-decimal MT5 `XAUUSD` (`digits = 2`), **`1 point = $0.01`** per troy ounce (`100 oz` per standard `1.00` lot → `1 point = $1.00` per `1.00` lot, or `$0.01` per `0.01` micro-lot).
- All price, stop distance, and cost math uses Python `Decimal` (`NUMERIC(20,8)` precision).

### 2.2 Spread Tiers (Frozen)
| Tier | Normal Spread | Role in Protocol | Rollover Sensitivity (`22:00–01:00 UTC`) |
| --- | ---: | --- | ---: |
| **Low (Sensitivity)** | `15 points` (`$0.15`) | Reported as optimistic sensitivity | `30 points` (`$0.30`, report-only) |
| **Primary (Gate Tier)** | **`25 points` (`$0.25`)** | **ALL release gates are judged here** | **`50 points` (`$0.50`, report-only)** |
| **Stress (Sensitivity)** | `35 points` (`$0.35`) | Reported as adverse sensitivity | `70 points` (`$0.70`, report-only) |

- **Executable Bid/Ask Simulation:** CSV OHLC represents Bid prices.
  - Long entry fills at `Ask = Open[t+1] + spread + entry_slippage`; Long exit fills at `Bid = exit_price - exit_slippage`.
  - Short entry fills at `Bid = Open[t+1] - entry_slippage`; Short exit fills at `Ask = exit_price + spread + exit_slippage`.
  - Spread is embedded in executable Bid/Ask prices and is **never** double-counted in commission/slippage fields (Baseline v1.1 Section 7).

### 2.3 Explicit Slippage & Commission Allowances
- **Slippage allowance:** `5 points` (`$0.05`) per side (`10 points` = `$0.10` round-trip) applied adversely on every entry and exit. Audited separately from commission.
- **Commission estimate:** `$7.00` per standard `1.00` lot round-trip (`$3.50` per side, equivalent to `7 points` = `$0.07` per oz round-trip).
  - **Mandatory Provenance Tag (Baseline v1.1 Section 7):** Because historical CSV has no broker deal records, this commission value is explicitly marked **`ESTIMATE_UNVERIFIED`** until replaced by actual closed-deal commission from the target MT5 demo account.
- **Total Effective Round-Trip Friction at Primary Gate Tier (`25` pts):** `25` (spread) + `10` (slippage) + `7` (commission, `ESTIMATE_UNVERIFIED`) = **`42 points` (`$0.42/oz`)**.
- **Conditional Label:** Every metric table and summary report MUST carry the label **`CONDITIONAL (simulated spread/slippage + ESTIMATE_UNVERIFIED commission)`**.

---

## 3. Result Unit (`R`) & Metrics Module

All trade outcomes are normalized to **initial estimated risk (`1R`)**, where `1R = |entry_fill_price - original_stop_loss|` (Decimal, strictly `> 0`), so results are independent of account size and consistent between backtest and demo sessions:

- **Gross R:** `(exit_price - entry_price) / 1R` (sign-adjusted for short; weighted across partial +1R close and remainder).
- **Net R:** `Gross R - (round_trip_cost_in_price / 1R)`.
- **Scratch / Breakeven Exits:** Tracked separately as trades with `|Net R| <= 0.10R` (reported as count and % of total trades, never inflated into "wins").
- **Metrics Computed (Decimal-safe, deterministic):**
  1. `trade_count` (total, wins, losses, scratches/breakevens)
  2. `net_expectancy_r` (mean Net R per trade) + **95% Bootstrap Confidence Interval** (`B = 2,000` resamples, fixed seed `20261128`)
  3. `net_profit_factor` (`sum(Net R > 0) / |sum(Net R < 0)|`)
  4. `max_drawdown_pct` (computed on a fixed `0.5%` **estimated risk** per `1R` equity curve, peak-to-trough)
  5. `win_rate_pct` (excluding scratches reported alongside including scratches) and `avg_win_to_avg_loss` (`avg_win_r / |avg_loss_r|`)
  6. `estimated_risk_note`: always labelled **"estimated risk"**, never "maximum loss" or "safe".

---

## 4. Controls & Walk-Forward Design

### 4.1 Null Controls (Fixed Seed `20261128`)
Every evaluated strategy is compared on the exact same partition and cost tier (`25` pts) against:
1. **Random-Entry Control:** Matches the strategy's exact trade count and session distribution, entering on uniformly random eligible bars with the same stop/exit rules (`200` Monte Carlo draws → mean & 95th percentile Net R).
2. **Direction Placebo:** Keeps the exact entry timestamps of the strategy, but flips `BUY ↔ SELL` (or randomly permutes direction 50/50) with symmetric stop/exit rules. A genuine directional edge must outperform its direction placebo.

### 4.2 Walk-Forward Protocol (Training & Validation Only)
- **Rolling / Anchored Windows** inside Training (`2025-06-20 → 2026-04-01`) + Validation (`2026-04-01 → 2026-08-01`):
  - Fold 1: Train `2025-06-20 → 2025-12-01` → Test `2025-12-01 → 2026-02-01`
  - Fold 2: Train `2025-06-20 → 2026-02-01` → Test `2026-02-01 → 2026-04-01`
  - Fold 3 (Validation): Frozen config from Training → Test `2026-04-01 → 2026-08-01`
- **No LLM in historical backtests:** Walk-forward tests the 4 strategies and the **deterministic rule-based selector** only.

---

## 5. Trials Ledger Design & Multiple-Testing Control

Every single backtest run (including failed or discarded configurations) MUST append one immutable JSON line to `research/strategy_s2/artifacts/trials_ledger.jsonl`:

```json
{
  "trial_id": 1,
  "timestamp_utc": "2026-12-02T00:00:00Z",
  "protocol_sha256": "<sha256 of 04_validation_protocol_v1.md>",
  "dataset_sha256": "2f5de132d11395b829d0622be4c1ac61589f0896bf6774b9c36e317c868172f3",
  "strategy_id": "s2_a_trend_pullback",
  "config_sha256": "<sha256 of canonical StrategyDefinition JSON>",
  "partition": "training",
  "cost_tier_points": 25,
  "seed": 20261128,
  "trade_count": 0,
  "net_expectancy_r": "0.0000",
  "profit_factor": "0.0000",
  "max_drawdown_pct": "0.0000",
  "sharpe_per_trade": "0.0000"
}
```

- **Hard Trial Cap:** Maximum **`≤ 41` total trials** across S2 (`≤ 9` per strategy × 4 + `≤ 5` for rule-based selector). The runner refuses to execute if the ledger exceeds the cap.
- **Overfitting Metrics:** Using total trial count `N_trials` from the ledger, compute **Deflated Sharpe Ratio (DSR)** (Bailey & López de Prado) and **Probability of Backtest Overfitting (PBO)** across folds so multiple testing is explicitly penalized.

---

## 6. Baseline v1.1 Release Gates & `INSUFFICIENT SAMPLE` Rule

Judged at the **`25`-point** conditional spread tier:

| Gate | Frozen Threshold | Failure / Insufficient Handling |
| --- | --- | --- |
| **Trade Count** | `>= 300` trades | If `< 300` trades on the evaluation dataset, verdict MUST be **`INSUFFICIENT SAMPLE`** — **never** loosen the gate. Report options (longer MT5 export, M1/M5 variant) for user decision. |
| **Net Profit Factor** | `>= 1.50` | Verdict `NO EDGE` or `INCONCLUSIVE` |
| **Max Drawdown** | `<= 8.0%` (at `0.5%` estimated risk/R) | Verdict `NO EDGE` |
| **Win/Loss Profile** | Reference `60–75%` win rate with `avg_win >= 0.8× avg_loss` (no TP-shrinking) | Flagged in verdict; high win rate via tiny TP fails |
| **Null Controls** | Net expectancy `> 0R` (95% CI > 0) AND beats random-entry + direction placebo | Verdict `NO EDGE` |
| **Rule-Based Selector Ship Gate** | Walk-forward Net R beats **both** best single strategy AND random choice | If failed, do not ship selector; keep single default |
| **Demo Forward Test** | 4–8 weeks on MT5 demo (post-S2) | Required before any demo promotion |

**Allowed Per-Strategy Verdicts:** `NO EDGE` | `INSUFFICIENT SAMPLE` | `INCONCLUSIVE` | `PASSES GATES (CONDITIONAL)`.
