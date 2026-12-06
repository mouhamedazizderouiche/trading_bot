# Stage S2 — Phase 5 Closing Research Report

**Date (UTC):** 2026-12-06  
**Closure Tag:** `s2-phase5-closed`  
**Protocols Executed:** `v1.2.1` (`s2-phase3b-v1.2.1-frozen`, Trials #1–#3) and `v1.3` (`s2-phase4-v1.3-frozen`, Trial #4)  
**Final Library Status:** **`HAS_VALIDATED_DEFAULT_STRATEGY = False`** (`0` validated default strategies)  
**Trial Budget:** **`4` of `41` consumed** (**`37` trials remain unused**; `prior_trials = "unknown"`)  
**Validation (`2026-04-01 → 2026-08-01`) & Out-of-Sample (`2026-08-01 → 2026-11-28`):** **100% LOCKED AND NEVER TOUCHED**

---

## 1. Trial #4 (`H1-V2`) Verdict

- **Strategy:** `v13_h1_v2_h4_tsmom` (`40`-bar UTC H4 Donchian breakout, `40`-day D1 return sign, `2.5x ATR_H4` stop & Chandelier trail) on `2005-01-01 → 2025-06-19` (`20.47` years, `MetaQuotes-Demo` UTC-converted H1).
- **Pre-Declared Gate Outcome:** **FAIL** on the **matched random-entry p95 gate** (`+0.0966R` observed vs `> +0.0997R` p95 threshold across `200` matched draws; `7` of `8` gates passed).
- **Scientific Classification:** **`No edge demonstrated (borderline positive estimate)`** — **NOT** *"no edge proven absent"*.
- **Strict Anti-P-Hacking Statement:** The failed matched-random-p95 gate (`0.0031R` short of threshold) was **NOT rescued** by adding more random draws, changing RNG seeds, running `H1-V1`/`H1-V3` or `H2`/`H3`, or loosening any pre-declared threshold. The fixed-sequence kill rule closed immediately after Trial #4.

---

## 2. Complete Summary of All 4 Platform Trials (`CONDITIONAL`)

All metrics below are labeled **`CONDITIONAL`** (simulated/era-adjusted spreads + `ESTIMATE_UNVERIFIED` commission & swap; drawdown figures represent **estimated risk**).

| Trial # | Strategy ID | Protocol & Window | Realized Trades | Primary Net Exp (R) | Primary 95% Block CI (R) | Final Verdict |
| :---: | :--- | :--- | ---: | ---: | :--- | :--- |
| **#1** | `s2_a_trend_pullback` | v1.2.1, M5 Training `2025-06-20 → 2026-04-01` (`25pt`) | 166 *(under 300)* | `-0.1338R` | `[-0.2607, -0.0139]` *(week)* | `DIAGNOSTIC ONLY (INCONCLUSIVE)` *(mis-timed sessions per K2)* |
| **#2** | `s2_b_pullback_window` | v1.2.1, M5 Training `2025-06-20 → 2026-04-01` (`25pt`) | 740 | `-0.0842R` | `[-0.1635, -0.0062]` *(week)* | `NO EDGE FOUND` *(mis-timed sessions per K2)* |
| **#3** | `s2_c_session_breakout` | v1.2.1, M5 Training `2025-06-20 → 2026-04-01` (`25pt`) | 862 | `-0.1344R` | `[-0.1990, -0.0710]` *(week)* | `NO EDGE FOUND` *(mis-timed sessions per K2)* |
| **#4** | `v13_h1_v2_h4_tsmom` (`H1-V2`) | v1.3, UTC H4 Primary `2005-01-01 → 2025-06-19` (`1x` J4 era sp/sw) | 526 | `+0.0966R` (`+2.48R/yr`) | `[+0.0014, +0.1940]` *(month)* | **`FAIL` — no edge demonstrated (borderline positive estimate)** |

*(Excluded pre-run: `s2_d_range_reversion` = `0` trials, `NOT TESTABLE`. Unexecuted fixed-sequence steps: `H1-V1`, `H1-V3`, `H2-V2`, `H3-V1` = `0` trials.)*

---

## 3. Why Stage S2 Stops Here

Even beyond the strict `matched_random_p95` gate failure (`+0.0966R` vs `> +0.0997R`), five independent diagnostics confirm that `H1-V2` does not justify deployment or spending Validation/OOS:
1. **Half the planned annual edge:** Realized annualized net return is **`+2.48R/yr`** (`+50.81R` over `20.47` yrs), half of the pre-declared **`+5.0R/yr`** edge of interest.
2. **Knife-edge yearly consistency:** Exactly **`10 / 20` (`50%`)** positive full calendar years (`2005–2024`), sitting right on the minimum threshold (and `leave-best-year-out` 95% CI drops to `[-0.0206, ...]`).
3. **Stress-tier CIs include zero:** Both `2x` spread stress (`+0.0730R`, CI `[-0.0209, +0.1691]`) and `2x` swap stress (`+0.0755R`, CI `[-0.0193, +0.1714]`), as well as the `2004` sensitivity (`+0.0830R`, CI `[-0.0074, +0.1867]`), include `0`.
4. **Upper-bound DSR:** `DSR(N = 4) = 0.8718` is strictly an **upper bound** because `prior_trials = "unknown"` (informal literature exposure cannot be counted).
5. **Long bias inside a secular gold bull market:** Spot gold rose `+670.7%` across `2005–2025`; `H1-V2`'s gains were concentrated in `330` BUY trades (`+0.1220R`, CI `[+0.0081, +0.2437]`) while `196` SELL trades were statistically indistinguishable from zero (`+0.0538R`, CI `[-0.1046, +0.2301]`).

---

## 4. Limitations & Open/Closed Items

- **Demo-server historical quotes:** `2005–2025` data comes from `MetaQuotes-Demo` Bid-only bars and may differ from real executable live-broker prices, liquidity, and fills.
- **Estimated execution costs:** Era spreads (`25–50` pts), commission (`\$7.00/lot` RT), and multi-day swap financing (`2.0%–5.5%/yr`) are all **`ESTIMATE_UNVERIFIED`** until reconciled against live/demo closed deals.
- **Timestamp bug (`S2-BUG-TZ-001`):** MT5 bridge / S1 CSV stamped `Europe/Nicosia` (`UTC+2/+3`) server epochs as `+00:00` UTC (`docs/s2/11_timestamp_impact_audit_k1.md`). Remediation spec is closed as **`SPEC-ONLY COMPLETE`** (`docs/s2/12_k1_timestamp_fix_spec_m1.md`); no production code or DB migration was applied.
- **K2 corrected S2 replication:** **Dropped (low value)** — not worth spending 3 trials on M5 rules that were negative across sessions.
- **Library & Ledger State:** `HAS_VALIDATED_DEFAULT_STRATEGY = False` in `research/strategy_s2/library/__init__.py`; **`37` trials remain unused** in `results/s2/trials_ledger.jsonl`; **Validation and OOS remain 100% untouched** for any future stage.
