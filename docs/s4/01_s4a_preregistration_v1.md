# Strategy S4-A Pre-Registration — Bidirectional H1 Volatility-Expansion Breakout (Trial #14)

**Status:** FROZEN BEFORE EXECUTION  
**Trial Number:** `#14` of `41` (`27` remaining after this run)  
**Model Type:** 100% Rule-Based (NO AI/ML, zero fitted weights)  
**Dataset:** `data/external/xauusd_h1_mt5_20040611_20250619_utc.csv`  
**Evaluation Window:** `2009-01-01 → 2025-06-19` (locked `2026-04-01 → 2026-11-28` UNTOUCHED)  
**Random Seed:** `20261210`

---

## 1. Exact Frozen Strategy Rules (No Tuning Permitted)

- **D1 Macro Trend Filter (strictly prior completed UTC calendar day):**
  - `BUY` permitted only when `prior_D1_close > prior_D1_EMA(50)`.
  - `SELL` permitted only when `prior_D1_close < prior_D1_EMA(50)`.
- **H1 Entry Signal (completed H1 bar `i` close → market fill at bar `i+1` open):**
  - Active liquidity hours: bar `i+1` open hour in `07:00–19:00 UTC` (excludes Asian chop and `21:00–23:00 UTC` rollover).
  - Trend strength filter: Wilder `ADX(14)[i] >= 20.0`.
  - Donchian(48) breakout:
    - `BUY`: `close[i] > max(high[i-48 : i])`
    - `SELL`: `close[i] < min(low[i-48 : i])`
- **Risk & Exit Rules (broker-executable, causal):**
  - Initial Stop-Loss (`1R`): `2.0 × ATR(14)[i]` from entry open.
  - Trailing Stop: `2.5 × ATR(14)` Chandelier trailing stop updated on each completed H1 bar close (only tightens in favorable direction, never widens initial stop).
  - Maximum Hold: `72` H1 bars (~3 trading days), closed at bar open on expiry.
  - Single concurrent position (`in_pos`).
- **Execution Costs (Tick-Derived, NOT Bar Spread):**
  - 1× cost: `$0.14/oz` empirical median tick spread + `$0.07/oz` commission + `$0.10/oz` slippage = **`$0.31/oz`** round-trip.
  - Stress tests: `2×` (`$0.62/oz`) and `3×` (`$0.93/oz`).

---

## 2. Pre-Registered Pass Rule (ALL 6 Gates Required)

| Gate | Requirement |
|---|---|
| **G1** | Trade count `n >= 300` (`2009-01-01 → 2025-06-19`) |
| **G2** | Net expectancy beats `p95` of 200 matched random-entry draws (same direction mix, per-year frequency, and exact same exits) |
| **G3** | Month-block bootstrap 95% CI lower bound of net expectancy `> 0` |
| **G4** | Deflated Sharpe Ratio `DSR(N=14) >= 0.95` (both repo formula and skew/kurtosis-adjusted Bailey & López de Prado) |
| **G5** | Edge survives excluding best calendar year (`net_exp_r > 0` and `CI_lo > 0`) |
| **G6** | Both Long and Short splits non-destructive (`>= -0.05R` each) AND `CI_lo > 0` at `2×` tick-derived cost |

If **ALL 6 PASS**: eligible for single-shot falsification on locked `2026-04-01 → 2026-11-28`, followed by live Demo forward test.  
If **ANY GATE FAILS**: record FAIL in `trials_ledger.jsonl`, do NOT touch locked `2026-04-01 → 2026-11-28`, and do NOT deploy to live code.
