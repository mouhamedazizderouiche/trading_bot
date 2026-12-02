# Stage S2 — Phase 3b Run Plan (DRAFT ONLY — NOT EXECUTED)

**Protocol:** `04_validation_protocol_v1_2.md` (`MANIFEST_v1.2.sha256`)
**Partition Scope:** **Training (`2025-06-20 → 2026-04-01`) ONLY**, then **STOP** for explicit user approval before Validation. **OOS stays completely untouched.**

---

## 1. Eligible Strategies & Pre-Declared Trial Budget

| Strategy | Status under v1.2 | Trials Allocated (Phase 3b-Train) | Max Allowed Verdict |
| --- | --- | ---: | --- |
| `s2_a_trend_pullback` (default) | Eligible if pooled spaced ≥ 300; else diagnostic-only | 1 | `PASSES GATES` (if ≥300) / `INCONCLUSIVE` (if <300) |
| `s2_b_pullback_window` (default) | Eligible (763 spaced pooled) | 1 | `PASSES GATES (CONDITIONAL)` |
| `s2_c_session_breakout` (default) | Eligible (674 spaced pooled) | 1 | `PASSES GATES (CONDITIONAL)` |
| `s2_d_range_reversion` | **`NOT TESTABLE`** (Condition D5) | **0 (excluded)** | `NOT TESTABLE` |
| **Total Phase 3b-Train Trials** | — | **3 trials** (out of 41 cap) | — |

---

## 2. Frozen Cost Matrix & Controls

- **Spread tiers (`1 point = $0.01`, asserted via `SymbolSpec`):**
  - **Primary gate tier:** `25 points` (`$0.25`) + `5 pts/side` slippage + `$7.00/lot` RT commission (`ESTIMATE_UNVERIFIED`)
  - **Sensitivities:** `15 points` (optimistic), `35 points` (stress), and `25 points` with **doubled spread (`50 pts`) in `22:00–01:00 UTC`** (report-only)
  - Every table stamped **`CONDITIONAL`**.
- **Null Controls (fixed seed `20261128`, evaluated at `25`-point tier):**
  - **Random-entry control:** matched trade count & session distribution (`200` Monte Carlo draws → mean & 95th percentile Net R)
  - **Direction placebo:** `BUY ↔ SELL` flip at identical entry timestamps with symmetric stop distance
- **Metrics:** Decimal R-unit `net_expectancy_r` + **95% bootstrap CI** (`B = 2,000`, seed `20261128`), `net_profit_factor`, `max_drawdown_pct` (at `0.5%` **estimated risk** per `1R`), scratch/breakeven count (`|Net R| <= 0.10R`), `gap_interrupted_count`, `MDE`, `DSR` (`prior_trials: "unknown"`).

---

## 3. Pre-Declared Kill Rule (Condition D6)

> **HARD KILL RULE:** If a strategy's default configuration on **Training** at the `25`-point tier produces a 95% bootstrap CI for `net_expectancy_r` that is **below or includes zero (`ci95_low_r <= 0`)**, that strategy is **STOPPED immediately** — **no parameter variants may be tried to rescue it**.

---

## 4. Immutable Outputs & Approval Gate

- **Output directory:** `results/s2/phase3b_train_v1_2/` containing:
  - `train_summary.csv`, `train_summary.json`, `controls_summary.json`, `metadata.json` (git commit, manifest SHA-256, dataset SHA-256, Python/lib versions), and `SHA256SUMS.txt`
- **Trials ledger:** `results/s2/trials_ledger.jsonl` (3 pre-declared entries appended).
- **STOP Gate:** Present full Training tables + kill-rule dispositions and wait for explicit user approval before touching **Validation** (`2026-04-01 → 2026-08-01`). **OOS remains locked.**
