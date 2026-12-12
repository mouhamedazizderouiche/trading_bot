# Strategy S4-B Pre-Registration — Bidirectional D1 Macro Trend Breakout (Trial #15)

**Status:** FROZEN BEFORE EXECUTION  
**Trial Number:** `#15` of `41` (`26` remaining after this run)  
**Model Type:** 100% Rule-Based (NO AI/ML, zero fitted weights)  
**Dataset:** `xauusd_h1_mt5_20040611_20250619_utc.csv` aggregated to UTC D1 bars  
**Evaluation Window:** `2009-01-01 → 2025-06-19` (locked `2026-04-01 → 2026-11-28` UNTOUCHED)  
**Random Seed:** `20261215`

---

## 1. Exact Frozen Strategy Rules (No Tuning Permitted)

- **D1 Entry Signal (completed UTC D1 bar `i` close → fill at bar `i+1` open):**
  - `BUY`: `close[i] > EMA(50)[i]` AND `close[i] > max(high[i-20 : i])`
  - `SELL`: `close[i] < EMA(50)[i]` AND `close[i] < min(low[i-20 : i])`
- **Risk & Exit Rules (causal, broker-executable):**
  - Initial Stop-Loss (`1R`): `2.5 × ATR(20)[i]` from entry open.
  - Trailing Stop: `3.0 × ATR(20)` Chandelier trailing stop updated on completed D1 bar close (never widens initial stop).
  - Structural Trend Exit (classic 20/10 channel): if `BUY` closes `< min(low[j-10 : j])` or `SELL` closes `> max(high[j-10 : j])`, exit at next D1 bar `j+1` open.
  - Single concurrent position (`in_pos`).
- **Execution & Financing Costs (Tick-Derived + Realistic Overnight Swap):**
  - 1× entry/exit cost: `$0.14/oz` tick spread + `$0.07/oz` commission + `$0.10/oz` slippage = **`$0.31/oz`** round-trip.
  - Overnight swap/financing: conservative `era_annual_swap_rate(year) * (rollover_nights / 365) * entry_price` deducted on every trade (including 3× Wednesday rollover).
  - Stress tests: `2×` (`$0.62/oz`) and `3×` (`$0.93/oz`) entry/exit cost + full overnight swap.

---

## 2. Pre-Registered Pass Rule (ALL 5 Gates Required)

| Gate | Requirement |
|---|---|
| **G1** | Net expectancy beats `p95` of 200 matched random-entry draws (same direction mix, per-year frequency, exact same exits & swap costs) |
| **G2** | Quarter-block bootstrap 95% CI lower bound of net expectancy `> 0` (after all costs + swap) |
| **G3** | Deflated Sharpe Ratio `DSR(N=15) >= 0.95` (both repo formula and skew/kurtosis-adjusted Bailey & López de Prado) |
| **G4** | Edge survives excluding best calendar year (`net_exp_r > 0` and `CI_lo > 0`) |
| **G5** | Both Long and Short splits non-destructive (`>= -0.05R` each) AND `CI_lo > 0` at `2×` tick cost + swap |

If **ALL 5 PASS**: eligible for single-shot falsification on locked `2026-04-01 → 2026-11-28`, followed by live Demo forward test.  
If **ANY GATE FAILS**: record FAIL in `trials_ledger.jsonl`, do NOT touch locked `2026-04-01 → 2026-11-28`, and do NOT deploy to live code.
