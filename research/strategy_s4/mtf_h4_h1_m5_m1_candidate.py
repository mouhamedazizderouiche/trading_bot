"""Research-only MTF H4 -> H1 -> M5 -> M1 Trend-Pullback Candidate (NOT activated in live engine).

Strictly for offline evaluation & independent review under Section C.
- Zero live-engine imports or activation.
- Zero OOS data access.
- Zero parameter optimization performed.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class MTFParams:
    """Explicit, documented research parameters (unoptimized baseline)."""

    h4_ema_period: int = 50          # Macro directional permission (~8 trading days on H4)
    h1_ema_period: int = 50          # Intermediate trend structure (~2 trading days on H1)
    h1_adx_period: int = 14          # Wilder ADX period on H1
    h1_adx_min: Decimal = Decimal("20")  # Minimum H1 trend strength to reject sideways regimes
    h1_pullback_max_atr: Decimal = Decimal("1.5")  # Reject overextended H1 moves > 1.5x ATR from EMA50
    m5_fast_ema: int = 9             # Short-term M5 momentum confirmation
    m5_slow_ema: int = 21            # M5 value/pullback reference
    m5_atr_period: int = 14          # Volatility unit for stop sizing
    m1_max_forming_atr: Decimal = Decimal("1.2")  # Timing-only: block chasing live forming spikes
    max_cost_to_stop_ratio: Decimal = Decimal("0.12")  # Refuse entry if spread+comm > 12% of stop distance
    sl_atr_mult: Decimal = Decimal("1.5")  # Initial stop in M5 ATR units (never fixed USD)
    tp_r_mult: Decimal = Decimal("2.2")    # Reward-to-risk multiple (subject to Section B review)


def evaluate_mtf_research_candidate(
    *,
    h4_close: Decimal,
    h4_ema50: Decimal,
    h1_close: Decimal,
    h1_ema50: Decimal,
    h1_adx14: Decimal,
    h1_atr14: Decimal,
    m5_open: Decimal,
    m5_close: Decimal,
    m5_ema9: Decimal,
    m5_ema21: Decimal,
    m5_atr14: Decimal,
    m1_tick_bias: str,
    m1_spike_blocked: bool,
    bid: Decimal,
    ask: Decimal,
    est_commission_per_oz: Decimal = Decimal("0.07"),
    params: MTFParams = MTFParams(),
) -> dict[str, Any]:
    """Pure, deterministic H4->H1->M5->M1 evaluator. M1 can ONLY veto timing, never set bias."""
    if m5_atr14 <= Decimal("0") or h1_atr14 <= Decimal("0"):
        return {"action": "HOLD", "reason": "Invalid ATR."}

    # 1. H4 Macro Permission
    h4_dir = "BUY" if h4_close > h4_ema50 else ("SELL" if h4_close < h4_ema50 else "FLAT")
    if h4_dir == "FLAT":
        return {"action": "HOLD", "reason": "H4 neutral."}

    # 2. H1 Structure & Sideways Regime Filter
    h1_dir = "BUY" if h1_close > h1_ema50 else ("SELL" if h1_close < h1_ema50 else "FLAT")
    if h1_dir != h4_dir:
        return {"action": "HOLD", "reason": f"H1 ({h1_dir}) disagrees with H4 ({h4_dir})."}
    if h1_adx14 < params.h1_adx_min:
        return {"action": "HOLD", "reason": f"H1 sideways regime (ADX14 {h1_adx14:.1f} < {params.h1_adx_min})."}
    if abs(h1_close - h1_ema50) > h1_atr14 * params.h1_pullback_max_atr:
        return {"action": "HOLD", "reason": "H1 extended from EMA50; awaiting pullback."}

    # 3. M5 Entry Confirmation
    if h4_dir == "BUY" and not (m5_ema9 > m5_ema21 and m5_close > m5_open):
        return {"action": "HOLD", "reason": "M5 bullish pullback confirmation absent."}
    if h4_dir == "SELL" and not (m5_ema9 < m5_ema21 and m5_close < m5_open):
        return {"action": "HOLD", "reason": "M5 bearish pullback confirmation absent."}

    # 4. M1 Execution Timing Only (never overrides H4/H1)
    if m1_spike_blocked:
        return {"action": "HOLD", "reason": "M1 timing veto: spike exhaustion active."}
    if h4_dir == "BUY" and m1_tick_bias == "SELL":
        return {"action": "HOLD", "reason": "M1 timing veto: live tick flow SELL."}
    if h4_dir == "SELL" and m1_tick_bias == "BUY":
        return {"action": "HOLD", "reason": "M1 timing veto: live tick flow BUY."}

    # 5. Cost-to-Stop Ratio Check (spread + commission vs ATR stop)
    spread = ask - bid
    stop_dist = m5_atr14 * params.sl_atr_mult
    rt_cost = spread + est_commission_per_oz
    if stop_dist <= Decimal("0") or (rt_cost / stop_dist) > params.max_cost_to_stop_ratio:
        return {
            "action": "HOLD",
            "reason": f"Cost-to-stop ratio too high ({rt_cost:.2f} / {stop_dist:.2f} > {params.max_cost_to_stop_ratio}).",
        }

    entry = ask if h4_dir == "BUY" else bid
    sl = entry - stop_dist if h4_dir == "BUY" else entry + stop_dist
    tp = entry + stop_dist * params.tp_r_mult if h4_dir == "BUY" else entry - stop_dist * params.tp_r_mult
    return {
        "action": h4_dir,
        "entry_price": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "stop_distance": stop_dist,
        "reason": f"MTF {h4_dir} (H4+H1 aligned, H1 ADX {h1_adx14:.1f}, M5 confirmed, M1 timing clear).",
    }
