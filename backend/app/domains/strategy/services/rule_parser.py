from __future__ import annotations

import re
from typing import Any

from app.domains.strategy.services.configuration import (
    STRATEGY_TYPE_EMA_RSI_ATR,
    STRATEGY_TYPE_ENGULFING_TRAP,
    STRATEGY_TYPE_GOLD_VOLUME_PROFILE,
    STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER,
    STRATEGY_TYPE_SUPERTREND_MOMENTUM,
    describe_strategy_rules,
    validate_strategy_configuration,
)


_TIMEFRAME_ALIASES = {
    "1M": "M1",
    "M1": "M1",
    "3M": "M5",
    "5M": "M5",
    "M5": "M5",
    "15M": "M15",
    "M15": "M15",
    "30M": "M30",
    "M30": "M30",
    "1H": "H1",
    "H1": "H1",
    "4H": "H4",
    "H4": "H4",
    "12H": "H4",
    "1D": "D1",
    "D1": "D1",
}


def _extract_timeframe(text: str, default: str) -> str:
    match = re.search(
        r"\b(M1|M5|M15|M30|H1|H4|D1|1M|3M|5M|15M|30M|1H|4H|12H|1D)\b",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return default
    return _TIMEFRAME_ALIASES.get(match.group(1).upper(), default)


def _extract_float(pattern: str, text: str, default: float, lo: float, hi: float) -> float:
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return default
    try:
        val = float(match.group(1))
        return max(lo, min(hi, val))
    except ValueError:
        return default


def _extract_int(pattern: str, text: str, default: int, lo: int, hi: int) -> int:
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return default
    try:
        val = int(match.group(1))
        return max(lo, min(hi, val))
    except ValueError:
        return default


def parse_prompt_to_strategy(prompt: str) -> dict[str, Any]:
    """
    Deterministic plain-English strategy parser (CandleStack Build-mode equivalent).
    Converts a natural-language XAUUSD strategy idea into a validated configuration,
    editable parameters, and 4-category structured rules.
    """
    cleaned = (prompt or "").strip()
    lower = cleaned.lower()

    assumptions: list[str] = []

    if any(k in lower for k in ("volume profile", "val", "vah", "poc", "value area")):
        timeframe = _extract_timeframe(cleaned, "H4")
        lookback = _extract_int(r"(\d+)\s*(?:bar|candle|period)?\s*lookback", cleaned, 48, 12, 500)
        bins = _extract_int(r"(\d+)\s*bins?", cleaned, 24, 8, 100)
        atr_mult = _extract_float(r"(\d+(?:\.\d+)?)\s*x?\s*atr", cleaned, 1.5, 0.5, 5.0)
        rr = _extract_float(r"(\d+(?:\.\d+)?)\s*r\b", cleaned, 2.2, 1.0, 6.0)
        cfg = validate_strategy_configuration({
            "type": STRATEGY_TYPE_GOLD_VOLUME_PROFILE,
            "lookback_bars": lookback,
            "price_bins": bins,
            "value_area_pct": 0.7,
            "rsi_period": 14,
            "rsi_oversold_max": 45.0,
            "rsi_overbought_min": 55.0,
            "atr_period": 14,
            "atr_stop_mult": atr_mult,
            "risk_reward": rr,
        })
        name = f"Gold Volume Profile ({timeframe})"
        category = "Reversal"
        assumptions.append("Uses 70% Value Area (VAL/POC/VAH) and RSI(14) exhaustion confirmation.")

    elif any(k in lower for k in ("engulf", "trap", "liquidity", "sweep", "stop hunt")):
        timeframe = _extract_timeframe(cleaned, "M5")
        swing = _extract_int(r"(\d+)\s*(?:bar|candle)?\s*swing", cleaned, 12, 5, 100)
        vol_mult = _extract_float(r"(\d+(?:\.\d+)?)\s*x?\s*vol", cleaned, 1.15, 0.5, 5.0)
        atr_mult = _extract_float(r"(\d+(?:\.\d+)?)\s*x?\s*atr", cleaned, 1.3, 0.5, 5.0)
        rr = _extract_float(r"(\d+(?:\.\d+)?)\s*r\b", cleaned, 2.0, 1.0, 6.0)
        cfg = validate_strategy_configuration({
            "type": STRATEGY_TYPE_ENGULFING_TRAP,
            "swing_lookback": swing,
            "volume_lookback": 10,
            "volume_mult": vol_mult,
            "atr_period": 14,
            "min_body_atr_ratio": 0.45,
            "atr_stop_mult": atr_mult,
            "risk_reward": rr,
        })
        name = f"Engulfing Trap ({timeframe})"
        category = "Reversal"
        assumptions.append("Requires prior candle sweep beyond swing extreme followed by strong engulfing close.")

    elif any(k in lower for k in ("supertrend", "super trend")):
        timeframe = _extract_timeframe(cleaned, "M15")
        atr_period = _extract_int(r"atr\s*\(?(\d+)\)?", cleaned, 10, 5, 50)
        atr_mult = _extract_float(r"(\d+(?:\.\d+)?)\s*x?\s*(?:mult|multiplier|atr)", cleaned, 3.0, 1.0, 6.0)
        trend_ema = _extract_int(r"ema\s*\(?(\d+)\)?", cleaned, 100, 10, 500)
        rr = _extract_float(r"(\d+(?:\.\d+)?)\s*r\b", cleaned, 2.2, 1.0, 6.0)
        cfg = validate_strategy_configuration({
            "type": STRATEGY_TYPE_SUPERTREND_MOMENTUM,
            "atr_period": atr_period,
            "atr_multiplier": atr_mult,
            "trend_ema_period": trend_ema,
            "risk_reward": rr,
        })
        name = f"SuperTrend Momentum ({timeframe})"
        category = "Trend"
        assumptions.append("Filters SuperTrend flips in the direction of the trend EMA.")

    elif any(k in lower for k in ("ema", "rsi")):
        timeframe = _extract_timeframe(cleaned, "H1")
        pair_match = re.search(r"(\d+)\s*/\s*(\d+)", cleaned)
        fast_ema = int(pair_match.group(1)) if pair_match else 20
        slow_ema = int(pair_match.group(2)) if pair_match else 50
        if fast_ema >= slow_ema:
            fast_ema, slow_ema = 20, 50
        atr_mult = _extract_float(r"(\d+(?:\.\d+)?)\s*x?\s*atr", cleaned, 1.5, 0.5, 5.0)
        rr = _extract_float(r"(\d+(?:\.\d+)?)\s*r\b", cleaned, 2.0, 1.0, 6.0)
        cfg = validate_strategy_configuration({
            "type": STRATEGY_TYPE_EMA_RSI_ATR,
            "fast_ema": max(2, min(500, fast_ema)),
            "slow_ema": max(3, min(1000, slow_ema)),
            "rsi_period": 14,
            "rsi_long_min": 52.0,
            "rsi_short_max": 48.0,
            "atr_period": 14,
            "atr_stop_mult": atr_mult,
            "risk_reward": rr,
        })
        name = f"EMA {fast_ema}/{slow_ema} + RSI + ATR ({timeframe})"
        category = "Trend"
        assumptions.append("Confirmed by RSI(14) momentum regime and ATR protective stop.")

    else:
        timeframe = _extract_timeframe(cleaned, "M5")
        pair_match = re.search(r"(\d+)\s*/\s*(\d+)", cleaned)
        fast = int(pair_match.group(1)) if pair_match else 10
        slow = int(pair_match.group(2)) if pair_match else 30
        if fast >= slow:
            fast, slow = 10, 30
        cfg = validate_strategy_configuration({
            "type": STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER,
            "fast_period": max(1, min(10000, fast)),
            "slow_period": max(2, min(10000, slow)),
        })
        name = f"SMA {fast}/{slow} Crossover ({timeframe})"
        category = "Trend"
        assumptions.append("Defaulted to SMA crossover baseline; mention 'volume profile', 'engulfing trap', 'supertrend', or 'EMA + RSI' for specialized XAUUSD templates.")

    return {
        "name": name,
        "instrument": "XAUUSD",
        "timeframe": timeframe,
        "category": category,
        "description": cleaned or f"Structured {name} configuration for XAUUSD research.",
        "configuration": cfg,
        "rules": describe_strategy_rules(cfg),
        "assumptions": assumptions,
    }
