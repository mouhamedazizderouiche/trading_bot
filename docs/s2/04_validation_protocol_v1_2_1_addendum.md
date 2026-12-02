# Stage S2 — Validation Protocol Addendum v1.2.1 (FROZEN PRE-PHASE 3b)

**Amends:** `04_validation_protocol_v1_2.md` (v1.2).
**Status:** FROZEN BEFORE ANY REAL-DATA TRAINING RUN (covered by `MANIFEST_v1.2.1.sha256` and tag `s2-phase3b-v1.2.1-frozen`).
**Scope:** Phase 3b **TRAINING ONLY** (`2025-06-20 → 2026-04-01` UTC). Validation and OOS stay completely untouched.

---

## E1. Synthetic Harness Self-Test (Zero Real Data, Zero Trials Consumed)
Before touching real Training data, the harness MUST pass an automated self-test on synthetic M5 bars:
1. **Driftless Random Walk** with the real `25`-point `CostModel`: each strategy's net expectancy is approximately `-costs` (`<= 0R`), block-bootstrap CI lower bound `<= 0`, and controls/DSR flag no edge.
2. **Planted Known Edge:** a synthetic series containing a known causal edge is detected with block-bootstrap CI lower bound `> 0` and outperforms both random-entry 95th percentile and direction placebo.
3. **Multi-Seed Verification:** both checks are re-run with at least two independent seeds (`20261128` and `20261202`).
If any E1 check fails, execution **ABORTS** before touching real data.

## E2. Matched Drift, Side, Holding-Time & Time-of-Day Controls
- Random-entry control matches each strategy's exact **BUY/SELL side mix**, **UTC hour-of-day distribution**, and **holding-time (`bars_held`) distribution** (`100` Monte Carlo draws, fixed seed `20261128` → mean & 95th percentile Net R).
- Separate **BUY** and **SELL** performance breakdowns are reported per strategy.
- A **same-side drift benchmark** (matching side mix & holding time on random eligible bars at `0`-signal skill) is reported alongside controls.

## E3. Primary Calendar-Week Block Bootstrap CI
- **Primary CI:** Block bootstrap resampled by **ISO calendar week** (`B = 2,000`, fixed seed `20261128`) to account for intra-week serial correlation.
- **Secondary CI (Sensitivity):** Plain i.i.d. trade bootstrap (`B = 2,000`, fixed seed `20261128`).
- **Kill Rule Basis:** The kill rule and E6 decision table use the **calendar-week block-bootstrap CI**.

## E4. Single-Position Enforcement & Real Trade Counts
- Strictly **one open position per strategy at a time** (verified in simulator).
- Report **real simulated trade counts** (not signal upper bounds) vs the `300`-trade gate, plus explicit `GAP_INTERRUPTED` and `CALENDAR_CLOSE` counts.

## E5. Required Per-Strategy Reporting (15 / 25 / 35 pts + Rollover Sensitivity)
Per strategy at `15`, `25` (gate tier), `35` points spread (plus `25`-pt doubled-spread `22:00–01:00 UTC` rollover sensitivity):
- `net_expectancy_r` ± calendar-week block CI (and plain CI), `net_profit_factor`, `max_drawdown_pct` (at `0.5%` estimated risk/R), `win_rate_pct`, `avg_win / avg_loss`, `scratches` (`|Net R| <= 0.10R`), `median_stop_points`, `total_cost_pct_of_gross_r`, `max_single_month_share_pct`, `gap_interrupted_count`, `calendar_close_count`, and `DSR` with `trials = 3` plus `prior_trials = "unknown"` (S1 and undocumented exploration).

## E6. Pre-Declared Phase 3b Decision Table (Max Single-Month Share `X = 50%`)
| Condition at `25`-pt Gate Tier on Training | Verdict | Next Action |
| --- | --- | --- |
| `s2_a_trend_pullback` (pooled spaced `171 < 300`) | **DIAGNOSTIC ONLY** (capped at `INCONCLUSIVE`) | Cannot become a `PASS` candidate on current sample; no parameter variants |
| `block_ci95_low_r > 0` **AND** `net_expectancy_r > random_p95` **AND** `net_expectancy_r > direction_placebo` **AND** `trade_count > 0` **AND** `max_single_month_share_pct <= 50%` **AND** `net_expectancy_r_35pt > 0` | **ADVANCE CANDIDATE (TRAIN)** | Eligible for Validation ONLY after explicit user approval |
| Any of the above fails (including `block_ci95_low_r <= 0`) | **`NO EDGE FOUND`** | **STOP:** No Validation run for this strategy; **no parameter variants tried to rescue it** |

## E7. Clean-Tree Execution & Immutable Outputs
- Runner aborts if `docs/s2/` or `research/strategy_s2/` has uncommitted edits or `MANIFEST_v1.2.1.sha256` fails.
- Outputs aggregate report only to `results/s2/phase3b_train_v1_2_1/` with `SHA256SUMS.txt`, git commit hash, and Python/library versions. Any per-trade debugging inspection must be logged in `results/s2/peeking_log.jsonl`. Validation and OOS stay untouched.
