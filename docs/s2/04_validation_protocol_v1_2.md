# Stage S2 — Validation Protocol v1.2 (FROZEN PRE-REGISTRATION)

**Supersedes:** `04_validation_protocol_v1_1.md` (v1.1).
**Status:** FROZEN BEFORE AUDIT v1.2 AND ANY PHASE 3b EXECUTION (covered by `MANIFEST_v1.2.sha256`).
**Scope:** Simulation and MT5 demo research only. Every result is labelled **`CONDITIONAL`**.

---

## 1. Summary of v1.2 Changes (Strictly Scoped — Conditions D2, D4, D5, D6)

1. **HTF Indicator State Across Scheduled Daily Rollover (D2 — Single Behavioral Change):**
   - **Rule:** For higher-timeframe (`HTF`) indicator state **only** (e.g., `H1 EMA(50)`), a scheduled daily rollover interruption (`B2`: `3,600s <= dt <= 7,500s` with both the first missing M5 bucket and first post-gap candle in `22:00–01:00 UTC`) does **NOT** reset HTF indicator state; HTF bars are simply not formed during the scheduled maintenance window.
   - **Preserved Resets:** Weekend boundaries (`B1`, `> 40h` covering full Saturday UTC) and all unplanned data holes (`D` / `C`) **still reset** HTF indicator state immediately.
   - **Justification (Causality + Specification Text, NOT Signal Counts):** An `H1 EMA(50)` spans 50 trading hours across a 5-day trading week; resetting HTF indicator state every 23 hours at the scheduled daily broker maintenance window is structurally incompatible with the specification of an `H1 EMA(50)` higher-timeframe trend filter. Carrying HTF state across scheduled daily rollover while resetting at weekend closures and unplanned holes preserves strict causality (only completed HTF bars `<= t` are ever read) and gap safety.
   - **Zero Other Changes:** No entry/exit rule, threshold, parameter, session window, or cost assumption is modified. `S2-B`, `S2-C`, and `S2-D` signals remain bit-for-bit identical.
2. **Post-Audit Freeze (D4):** After running `audit_signal_counts_v1_2`, **no further change of any kind** is permitted based on audit counts. If `S2-A` remains `< 300` spaced pooled signals, it stays `INSUFFICIENT SAMPLE EXPECTED` and capped at `INCONCLUSIVE`.
3. **S2-D Disposition (D5):** `s2_d_range_reversion` is marked **`NOT TESTABLE`** on the available M5 dataset (`12` spaced pooled signals, `MDE >= 0.8083R`). Its thresholds are NOT loosened, it is NOT run, zero trials are spent on it, and it is excluded from the active default library and deterministic rule-based selector (retained as research-only).
4. **Phase 3b Kill Rule (D6):** In Phase 3b (Training first, 1 trial per eligible default config), if a default config's Training net expectancy 95% bootstrap CI at the `25`-point tier is below or includes zero (`ci95_low_r <= 0`), **no parameter variants may be tried to rescue it**.

---

## 2. Carried-Forward Frozen Rules (Identical to Protocol v1.1)

- **Dataset:** `C:\xau-trading-data\XAUUSD_M5_raw.csv`, SHA-256 `2f5de132d11395b829d0622be4c1ac61589f0896bf6774b9c36e317c868172f3`.
- **Partitions (UTC `[start, end)`):** Training `2025-06-20 → 2026-04-01`, Validation `2026-04-01 → 2026-08-01`, OOS `2026-08-01 → 2026-11-28` (READ-ONLY locked, never accessible to Mode 1).
- **A1 Symbol Spec:** `XAUUSD` asserts `point_size == Decimal("0.01")`, `digits == 2`, `contract_size == Decimal("100")`; fails loudly otherwise.
- **Spread Tiers & Costs:** `15 / 25 / 35` points spread (`25` = gate tier; `15` & `35` = sensitivity; `22:00–01:00 UTC` doubled-spread rollover sensitivity = report-only) + `5` pts/side slippage + `$7.00/lot` RT commission (`ESTIMATE_UNVERIFIED`). All results labelled `CONDITIONAL`.
- **A2 Intra-Candle:** Stop hits before TP/+1R if both reachable in one M5 bar; gap-through-stop fills at worse of open or stop + slippage; entry at `t+1` open +/- spread/slippage.
- **A3 Calendar vs Unplanned Gaps:** Only calendar-known closes (session end, rollover `22:00 UTC`, Friday weekend) exit ahead of close. Unplanned holes mark open trades `GAP_INTERRUPTED`, valued conservatively at worse of stop or first post-gap open, counted and never dropped.
- **A5 Trials Budget:** Hard cap `<= 41` platform trials (reduced in practice since `S2-D` spends 0 trials); `prior_trials: "unknown"` in DSR/PBO.
- **A6–A9:** Per-fold training-only best single baseline, fixed a priori regime thresholds, Mode 1 OOS block + per-user ledger + resource limits, historical news blackout `UNTESTABLE`, forward-demo LLM advisor pre-registered (4–8 weeks, expiry, zero PII/secrets, no LLM in historical backtests).
- **Release Gates (at `25`-point tier):** `>= 300` trades (pooled Train+Val; reported separately on OOS), `PF >= 1.50`, `max DD <= 8.0%`, reference win/loss profile (`60–75%` WR with `avg_win >= 0.8× avg_loss`), beats random-entry + direction placebo, 95% CI `> 0R`.
