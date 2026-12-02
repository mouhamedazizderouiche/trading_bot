# Stage S2 — Default XAUUSD Strategy Library Specification (v1.1)

**Scope:** Simulation and MT5 demo research only. No profitability claims. Every strategy produces **signals only** (`side`, mandatory `proposed_stop_loss`, `rationale`, `indicator_snapshot`) on completed M5 candles (`t`), executing at earliest at `t+1` open.
**Multiple-testing control:** Strictly **4 strategies maximum** (`S2-A` through `S2-D`). `SMA 10/30` remains a pipeline-test strategy only and is excluded from the product library.
**Parameter provenance (Amendment A5):** Every default parameter and bounded range below is justified strictly by the strategy's economic/microstructure hypothesis — **never** copied from tuned values in any external reference repository.

---

## Global Rules (Apply to All 4 Strategies)

1. **Completed candles only:** Signals at bar `t` use data `≤ t` only; fill occurs at `t+1` open.
2. **Segment isolation:** All indicators and state machines reset at every timestamp discontinuity (408 interruptions / 409 segments in the immutable M5 export) and partition boundary. Warm-up bars are excluded.
3. **Mandatory stop-loss:** Every directional signal emits a `proposed_stop_loss` constrained to `[min_stop_points, max_stop_points]` (`1 point = $0.01`). Signals whose stop falls outside bounds are discarded as `HOLD`.
4. **Exit discipline (Baseline v1.1 Section 7):**
   - At `+1R`: close 50% (where enabled), move remaining stop to breakeven + estimated exit cost.
   - After `+1R`: monotonic trailing stop on closed candles only (may tighten, **never** widen).
   - Time stop: close if unrealized progress `< time_stop_min_r` after `time_stop_bars`.
   - Calendar-known boundary (Amendment A3): close open simulated positions only at calendar-known market boundaries (session end, daily rollover `22:00 UTC`, Friday weekend close). Unplanned data holes are **never** exited with foresight; any trade open across an unplanned hole is marked `GAP_INTERRUPTED` and valued conservatively per Protocol v1.1.
   - Opposite signal: close existing position; never reverse in one step.
5. **Rollover exclusion:** No new entries during `22:00–01:00 UTC` (`exclude_rollover_22_01_utc = true`).

---

## Strategy S2-A — XAU/USD Trend-Pullback (`s2_a_trend_pullback`)

*Fulfills Architecture Baseline v1.1 Section 11 ("Version 1 XAU/USD trend-pullback strategy specification").*

### Hypothesis
Gold exhibits sustained intraday directional flows during the London and New York liquidity windows driven by macro rate expectations and institutional order execution. Entering on shallow counter-trend pullbacks toward a medium-term moving average—only when higher-timeframe trend direction and trend strength agree—seeks to participate in continuation moves with tighter, volatility-calibrated initial stops than chasing breakouts.

### Exact Rules
- **Higher-Timeframe Bias (causal H1 resampled from completed M5 bars within segment):**
  - Long bias: `H1 Close > H1 EMA(50)` and `H1 EMA(50)` slope > 0.
  - Short bias: `H1 Close < H1 EMA(50)` and `H1 EMA(50)` slope < 0.
- **M5 Indicators:** `EMA(20)`, `EMA(50)`, `ADX(14)`, `ATR(14)`, `RSI(14)`.
- **Long Entry (evaluated at completed bar `t`):**
  1. H1 long bias active AND `M5 EMA(20) > M5 EMA(50)` AND `ADX(14) >= adx_min`.
  2. Pullback: at least `1` and at most `3` prior bars had `low <= EMA(20)` (touch/dip into value zone) without closing below `EMA(50)`.
  3. Trigger: bar `t` closes bullish (`close > open`) AND `close > EMA(20)` AND `RSI(14) <= 70`.
- **Short Entry:** Mirror conditions (`H1` short bias, `EMA(20) < EMA(50)`, `ADX(14) >= adx_min`, `high >= EMA(20)` without closing above `EMA(50)`, bearish close below `EMA(20)`, `RSI(14) >= 30`).
- **Mandatory Proposed Stop-Loss:** `swing_structure` (lowest low / highest high of last `structure_lookback_bars = 8` bars minus/plus `0.5 * ATR(14)`), clamped/rejected outside `[50, 1500]` points.
- **Exits:** `partial_close_at_1r = 0.50` + breakeven-plus-cost; trailing stop after `+1R` at `1.5 * ATR(14)`; `take_profit_r = 2.5`; `time_stop_bars = 36` (3 hours, `min_r = 0.25`).
- **Eligible Sessions (UTC):** `07:00–17:00 UTC` (London + London/NY overlap).
- **Eligible Regimes:** `TREND_UP`, `TREND_DOWN`.

### Parameters (1 Fixed Default + Small Justified Range)
| Parameter | Fixed Default | Justified Range (Max 8 Grid Variants) |
| --- | --- | --- |
| `adx_min` | `20` | `[18, 22, 25]` |
| `structure_lookback_bars` | `8` | `[6, 8, 12]` |
| `trailing_atr_mult` | `1.5` | `[1.25, 1.5, 2.0]` |

### Falsification Criteria
Falsified if, at the `25`-point conditional spread tier on Validation, net expectancy `≤ 0R` (or 95% bootstrap CI lower bound `< 0R`), or if net expectancy does not beat both the random-entry control and direction placebo, or if `PF < 1.5` / `max DD > 8%`.

---

## Strategy S2-B — Pullback-Window Breakout State Machine (`s2_b_pullback_window`)

*Hypothesis inspired by `ilahuerta-IA/backtrader-pullback-window-xauusd` (MIT, concepts only; no code copied, published metrics ignored).*

### Hypothesis
When XAUUSD initiates a strong directional impulse—evidenced by a fast EMA accelerating away from a stacked medium EMA basket with steep slope and elevated ATR—a brief 1–3 bar pause/pullback often traps counter-trend participants before volatility expands again in the impulse direction. Gating entries through an explicit 4-phase state machine (`SCANNING → ARMED → WINDOW_OPEN → ENTRY`) with strict invalidation aims to filter choppy noise and only enter on confirmed post-pullback breakouts.

### Exact Rules (Deterministic 4-Phase State Machine)
- **M5 Indicators:** `EMA(8)` (fast), EMA basket `EMA(14), EMA(18), EMA(24)`, `EMA_SLOPE(8, lookback=3)`, `ATR(14)`.
- **Phase 1 — `SCANNING`:** Wait for trend alignment (`EMA(8) > EMA(14) > EMA(18) > EMA(24)` for long; reverse for short) AND `|EMA_SLOPE(8)| >= min_ema_slope_points` AND `ATR(14) >= min_atr_points`. Transition → `ARMED` (recording direction).
- **Phase 2 — `ARMED`:** Count consecutive counter-trend pullback candles (bearish close for long setup; bullish close for short setup). Once count reaches `pullback_min_bars` (1) and remains `<= pullback_max_bars` (3), record pullback extreme (`window_trigger_high` / `window_trigger_low`) and transition → `WINDOW_OPEN`. If count exceeds `pullback_max_bars`, reset → `SCANNING`.
- **Phase 3 — `WINDOW_OPEN`:** Monitor for up to `window_max_bars` (6) completed bars. If completed bar `t` closes beyond `window_trigger_high + breakout_buffer_atr * ATR(14)` (long) or below `window_trigger_low - breakout_buffer_atr * ATR(14)` (short), transition → `ENTRY`, emit signal for `t+1` open, then reset → `SCANNING`. If window expires without breakout, reset → `SCANNING`.
- **Global Invalidation:** Any opposing EMA basket cross, `ATR(14) < min_atr_points`, session exit, or segment/gap boundary immediately resets state → `SCANNING`.
- **Mandatory Proposed Stop-Loss:** `atr_multiple` (`1.5 * ATR(14)`), rejected outside `[50, 1500]` points.
- **Exits:** `partial_close_at_1r = 0.50` + breakeven-plus-cost; trailing stop after `+1R` at `1.5 * ATR(14)`; `take_profit_r = 2.0`; `time_stop_bars = 24` (2 hours, `min_r = 0.25`).
- **Eligible Sessions (UTC):** `07:00–17:00 UTC`.
- **Eligible Regimes:** `TREND_UP`, `TREND_DOWN`, `VOLATILE_EXPANSION`.

### Parameters (1 Fixed Default + Small Justified Range)
| Parameter | Fixed Default | Justified Range (Max 8 Grid Variants) |
| --- | --- | --- |
| `min_atr_points` | `80` | `[60, 80, 110]` |
| `min_ema_slope_points` | `15` | `[10, 15, 25]` |
| `stop_atr_mult` | `1.5` | `[1.25, 1.5, 2.0]` |

### Falsification Criteria
Falsified if state-machine selectivity reduces trade count below `300` without meeting quality gates (`INSUFFICIENT SAMPLE`), or if net expectancy at `25`-point spread fails to beat random-entry / direction placebo controls or fails Baseline v1.1 gates (`PF < 1.5`, `max DD > 8%`).

---

## Strategy S2-C — Session / Volatility Breakout (`s2_c_session_breakout`)

### Hypothesis
Gold frequently compresses into a narrow Asian-session range (`00:00–07:00 UTC`) before European and US macro order flow enters at the London (`07:00 UTC`) and New York (`12:30 UTC`) opens. A breakout beyond a recent Donchian channel accompanied by rising volatility (ATR above its rolling median) captures directional expansion when liquidity shifts from range-bound Asia to trending London/NY sessions.

### Exact Rules
- **M5 Indicators:** `DONCHIAN(24)` (2-hour high/low channel, strictly lagged by 1 bar so bar `t` compares against `[t-24..t-1]`), `ATR(14)`, `SMA(ATR(14), 50)` (volatility expansion baseline), `EMA(50)`.
- **Long Entry:**
  1. Inside session window AND `ATR(14) > atr_expansion_mult * SMA(ATR(14), 50)`.
  2. Completed bar `t` closes above `DONCHIAN_UPPER(24, shift=1)` AND `close > EMA(50)`.
  3. Maximum 1 breakout entry per session direction (cooldown of 12 bars after exit).
- **Short Entry:** Mirror (`close < DONCHIAN_LOWER(24, shift=1)` AND `close < EMA(50)` with ATR expansion).
- **Mandatory Proposed Stop-Loss:** `atr_multiple` (`1.75 * ATR(14)`), rejected outside `[60, 1800]` points.
- **Exits:** `partial_close_at_1r = 0.50` + breakeven-plus-cost; trailing stop after `+1R` at `1.75 * ATR(14)`; `take_profit_r = 2.5`; `time_stop_bars = 36` (`min_r = 0.25`).
- **Eligible Sessions (UTC):** `07:00–11:00 UTC` (London open) and `12:00–16:00 UTC` (NY open).
- **Eligible Regimes:** `VOLATILE_EXPANSION`, `TREND_UP`, `TREND_DOWN`.

### Parameters (1 Fixed Default + Small Justified Range)
| Parameter | Fixed Default | Justified Range (Max 8 Grid Variants) |
| --- | --- | --- |
| `donchian_period` | `24` | `[18, 24, 36]` |
| `atr_expansion_mult` | `1.1` | `[1.0, 1.1, 1.25]` |
| `stop_atr_mult` | `1.75` | `[1.5, 1.75, 2.0]` |

### Falsification Criteria
Falsified if breakout false-break losses exceed trend follow-through net of `25`-point spread + slippage (net expectancy `≤ 0R` or fails placebo/random controls), or if `max DD > 8%` / `PF < 1.5`.

---

## Strategy S2-D — Range Mean-Reversion (`s2_d_range_reversion`)

*Eligible **ONLY** in a deterministic `RANGE` regime.*

### Hypothesis
Outside major trend impulses—when trend strength (`ADX`) is low and higher-timeframe EMA slope is flat—short-term overextensions to Bollinger Band extremes in XAUUSD tend to revert toward the mean as liquidity providers absorb temporary order imbalances. Restricting execution strictly to low-ADX range regimes prevents the classic failure mode of fading strong gold trends.

### Exact Rules
- **Regime Gate (mandatory):** Active **only** when `ADX(14) < adx_max` AND `|H1 EMA(50) slope| <= htf_slope_max`.
- **M5 Indicators:** `BOLLINGER(20, 2.0)`, `RSI(14)`, `ADX(14)`, `ATR(14)`.
- **Long Entry:**
  1. Range gate satisfied.
  2. Completed bar `t` has `low <= BB_LOWER(20, 2.0)` AND `close > BB_LOWER(20, 2.0)` (rejection back inside band) AND `RSI(14) <= rsi_low`.
- **Short Entry:** Mirror (`high >= BB_UPPER(20, 2.0)` AND `close < BB_UPPER(20, 2.0)` AND `RSI(14) >= rsi_high`).
- **Mandatory Proposed Stop-Loss:** `atr_multiple` (`1.5 * ATR(14)`), rejected outside `[50, 1200]` points.
- **Exits:** `partial_close_at_1r = false` (mean-reversion targets the band midline / fixed R); `take_profit_r = 1.2` (minimum `≥ 0.8` per Baseline v1.1 win/loss quality rule); `trailing_stop = false`; `time_stop_bars = 18` (90 min, `min_r = 0.15`).
- **Eligible Sessions (UTC):** `01:00–07:00 UTC` (Asia) and `16:00–21:00 UTC` (late NY).
- **Eligible Regimes:** `RANGE` **only**.

### Parameters (1 Fixed Default + Small Justified Range)
| Parameter | Fixed Default | Justified Range (Max 8 Grid Variants) |
| --- | --- | --- |
| `adx_max` | `20` | `[18, 20, 22]` |
| `bb_std_dev` | `2.0` | `[1.8, 2.0, 2.2]` |
| `rsi_extreme` | `30 / 70` | `[25/75, 30/70, 35/65]` |

### Falsification Criteria
Falsified if tail losses from sudden range breakouts overwhelm mean-reversion wins net of `25`-point spread (net expectancy `≤ 0R`, `avg win < 0.8× avg loss` without compensating expectancy, `PF < 1.5`, or `max DD > 8%`).
