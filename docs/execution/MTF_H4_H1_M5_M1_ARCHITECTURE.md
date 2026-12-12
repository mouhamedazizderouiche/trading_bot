# Multi-Timeframe Strategy Architecture — `H4 → H1 → M5 → M1` (Research Candidate)

**Status:** **RESEARCH-ONLY — NOT ACTIVATED IN LIVE ENGINE (`UNVALIDATED`)**  
**Code Location:** `research/strategy_s4/mtf_h4_h1_m5_m1_candidate.py`

## Hierarchy Principle
Lower timeframes **strictly filter and refine execution timing** and **never** generate standalone entries or override higher-timeframe directional bias:

1. **H4 (Macro Directional Permission):** `H4 close > H4 EMA(50)` permits `BUY` only; `H4 close < H4 EMA(50)` permits `SELL` only.
2. **H1 (Structure & Sideways Detection):** Must agree with `H4` direction (`H1 close` vs `H1 EMA(50)`), pass trend strength (`H1 ADX(14) >= 20`), and lie within pullback distance (`|H1 close - H1 EMA(50)| <= 1.5 × ATR(14)_H1`).
3. **M5 (Entry Confirmation):** Confirms momentum alignment (`M5 EMA(9)` vs `M5 EMA(21)`) and directional reclaim candle (`close > open` for BUY, `close < open` for SELL).
4. **M1 (Execution Timing Only):** Applies live tick-flow veto (fixed `STRONG_TICK_DELTA_USD = $0.25` rule), forming-bar + consecutive-bar spike exhaustion guard, and cost-to-stop ratio (`(spread + commission) / stop_dist <= 0.12`).

## Parameter Rationale
- `h4_ema_period = 50`, `h1_ema_period = 50`: Standard unoptimized institutional trend baselines (~8 days on H4, ~2 days on H1).
- `h1_adx_min = 20`: Standard Wilder threshold separating trending vs sideways/range regimes.
- `max_cost_to_stop_ratio = 0.12`: Ensures broker spread + commission never consumes more than 12% of initial risk `1R`.
- `max_concurrent_positions = 1`: Enforced at engine level (`ENGINE_MAX_CONCURRENT_POSITIONS = 1`) to eliminate 100%-correlated exposure stacking.

## Governance
- No P&L backtests have been run on this candidate yet (`trials_ledger.jsonl` unchanged at `15 / 41`).
- Locked `2026-04-01 → 2026-11-28` OOS partition remains untouched.
- Requires explicit pre-registration before Trial `#16` execution.
