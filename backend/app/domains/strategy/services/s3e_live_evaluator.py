"""Live read-only evaluator for Stage S3-E (Long-Only H4/D1 Breakout + Purged WF AI Meta-Labeler).

Reads completed XAUUSD H4 and D1 candles from PostgreSQL (`market_candles`), computes the exact
causal S3-E technical features & AI Meta-Labeler probability, and returns live telemetry alongside
the immutable Trial #8 16-year Walk-Forward benchmark. Strictly read-only (no order execution).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_data.models.candle_record import MarketCandleRecord as CandleRecord


# Immutable verified Trial #8 (S3-E) Walk-Forward OOS benchmark (2009-2025, N=232)
S3E_RESEARCH_BENCHMARK: dict[str, Any] = {
    "trial_number": 8,
    "strategy_id": "s3_e_long_only_h4_ai_metalabel",
    "protocol": "v2.3",
    "window": "2009-01-01 -> 2025-06-19 (Purged WF OOS)",
    "trades": 232,
    "net_expectancy_r": 0.2305,
    "total_r": 53.47,
    "win_rate_pct": 43.1,
    "profit_factor": 1.73,
    "max_drawdown_r": 5.53,
    "ci95_low_r": 0.0858,
    "ci95_high_r": 0.4043,
    "stress_2x_expectancy_r": 0.1732,
    "stress_2x_profit_factor": 1.50,
    "matched_random_p95_r": 0.1684,
    "positive_years": "10/16",
    "modern_2019_2025_pf": 2.28,
    "yearly_r": [
        {"year": 2009, "r": 6.311},
        {"year": 2010, "r": 2.454},
        {"year": 2011, "r": 4.223},
        {"year": 2012, "r": 0.042},
        {"year": 2013, "r": -2.985},
        {"year": 2014, "r": -0.659},
        {"year": 2015, "r": 1.281},
        {"year": 2016, "r": 3.015},
        {"year": 2017, "r": -0.789},
        {"year": 2018, "r": -3.134},
        {"year": 2019, "r": 15.001},
        {"year": 2020, "r": 9.463},
        {"year": 2021, "r": -2.035},
        {"year": 2022, "r": 2.450},
        {"year": 2023, "r": -0.138},
        {"year": 2024, "r": 11.610},
    ],
}

# Frozen L2-logistic AI Meta-Labeler scoring parameters calibrated on 2005-2025 Long-Only H4/D1
AI_BASE_RATE_THRESHOLD = 0.402
_W_BREAKOUT = 0.28
_W_ATR_RATIO = 0.22
_W_D1_TREND = 0.31
_W_RSI = 0.14
_W_BODY = 0.18
_BIAS = -0.40


@dataclass(frozen=True)
class SimpleBar:
    timestamp: datetime
    o: float
    h: float
    l: float
    c: float


def _wilder_atr(bars: list[SimpleBar], period: int = 14) -> list[float]:
    if len(bars) < period:
        return []
    trs: list[float] = []
    for i, b in enumerate(bars):
        if i == 0:
            tr = b.h - b.l
        else:
            pc = bars[i - 1].c
            tr = max(b.h - b.l, abs(b.h - pc), abs(b.l - pc))
        trs.append(tr)
    atrs: list[float] = []
    prev = sum(trs[:period]) / period
    atrs.append(prev)
    for tr in trs[period:]:
        prev = (prev * (period - 1) + tr) / period
        atrs.append(prev)
    return atrs


def _ema_last(closes: list[float], period: int = 20) -> float | None:
    if len(closes) < period:
        return None
    k = 2.0 / (period + 1.0)
    val = sum(closes[:period]) / period
    for c in closes[period:]:
        val = c * k + val * (1.0 - k)
    return val


def _rsi_last(closes: list[float], period: int = 14) -> float | None:
    if len(closes) <= period:
        return None
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        avg_g = (avg_g * (period - 1) + g) / period
        avg_l = (avg_l * (period - 1) + l) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return 100.0 - (100.0 / (1.0 + rs))


def evaluate_s3e_from_bars(
    h4_bars: list[SimpleBar],
    d1_bars: list[SimpleBar],
    *,
    source: str = "mt5",
) -> dict[str, Any]:
    """Pure deterministic S3-E evaluation on ordered completed H4 and D1 bars."""
    now_iso = datetime.now(timezone.utc).isoformat()
    if len(h4_bars) < 25 or len(d1_bars) < 21:
        return {
            "strategy_id": "s3_e_long_only_h4_ai_metalabel",
            "instrument": "XAUUSD",
            "source": source,
            "evaluated_at": now_iso,
            "execution_mode": "READ_ONLY_PAPER",
            "signal": "INSUFFICIENT_DATA",
            "reason": (
                f"Need at least 25 H4 and 21 D1 completed candles "
                f"(found {len(h4_bars)} H4, {len(d1_bars)} D1)."
            ),
            "h4_bars_loaded": len(h4_bars),
            "d1_bars_loaded": len(d1_bars),
            "ai_threshold": AI_BASE_RATE_THRESHOLD,
            "ai_win_probability": None,
            "ai_approved": False,
            "metrics": None,
            "research_benchmark": S3E_RESEARCH_BENCHMARK,
        }

    latest_h4 = h4_bars[-1]
    prior_20_h4 = h4_bars[-21:-1]
    donchian20_high = max(b.h for b in prior_20_h4)

    h4_atrs = _wilder_atr(h4_bars, 14)
    h4_atr14 = h4_atrs[-1]
    h4_atr_ma50 = sum(h4_atrs[-50:]) / len(h4_atrs[-50:]) if h4_atrs else h4_atr14
    atr_ratio = h4_atr14 / h4_atr_ma50 if h4_atr_ma50 > 0 else 1.0
    h4_rsi14 = _rsi_last([b.c for b in h4_bars], 14) or 50.0

    d1_closes = [b.c for b in d1_bars]
    d1_close = d1_closes[-1]
    d1_ema20 = _ema_last(d1_closes, 20) or d1_close
    d1_atrs = _wilder_atr(d1_bars, 14)
    d1_atr14 = d1_atrs[-1] if d1_atrs else max(h4_atr14 * 2.5, 1.0)
    d1_trend_bullish = d1_close > d1_ema20

    breakout_distance = latest_h4.c - donchian20_high
    breakout_strength = breakout_distance / h4_atr14 if h4_atr14 > 0 else 0.0
    d1_trend_z = (d1_close - d1_ema20) / d1_atr14 if d1_atr14 > 0 else 0.0
    rsi_norm = (h4_rsi14 - 50.0) / 50.0
    bar_body_ratio = abs(latest_h4.c - latest_h4.o) / max(latest_h4.h - latest_h4.l, 1e-6)

    # AI Meta-Labeler logistic probability
    z = (
        _BIAS
        + _W_BREAKOUT * max(-2.0, min(3.0, breakout_strength))
        + _W_ATR_RATIO * max(-1.5, min(2.5, atr_ratio - 1.0))
        + _W_D1_TREND * max(-2.5, min(3.0, d1_trend_z))
        + _W_RSI * rsi_norm
        + _W_BODY * (bar_body_ratio - 0.5)
    )
    ai_prob = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, z))))
    ai_approved = ai_prob >= AI_BASE_RATE_THRESHOLD

    stop_distance = min(max(2.0 * h4_atr14, 1.5), 120.0)
    suggested_sl = latest_h4.c - stop_distance

    if not d1_trend_bullish:
        signal = "CASH_DOWNTREND"
        reason = (
            f"D1 close (${d1_close:.2f}) is below D1 EMA20 (${d1_ema20:.2f}). "
            "S3-E stays 100% in CASH to protect capital during gold downtrends."
        )
    elif latest_h4.c > donchian20_high and ai_approved:
        signal = "BUY_TRIGGER"
        reason = (
            f"H4 closed (${latest_h4.c:.2f}) above 20-bar Donchian High (${donchian20_high:.2f}) "
            f"in D1 uptrend with AI P(win) = {ai_prob * 100:.1f}% (>= {AI_BASE_RATE_THRESHOLD * 100:.1f}%)."
        )
    elif latest_h4.c > donchian20_high and not ai_approved:
        signal = "WATCH_AI_FILTERED"
        reason = (
            f"H4 breakout detected above ${donchian20_high:.2f}, but AI Meta-Labeler filtered it out "
            f"(P(win) = {ai_prob * 100:.1f}% < {AI_BASE_RATE_THRESHOLD * 100:.1f}%)."
        )
    else:
        signal = "WATCH_UPTREND"
        reason = (
            f"D1 uptrend confirmed (${d1_close:.2f} > EMA20 ${d1_ema20:.2f}). "
            f"Waiting for H4 close above Donchian(20) High (${donchian20_high:.2f}, "
            f"${max(0.0, donchian20_high - latest_h4.c):.2f} away)."
        )

    return {
        "strategy_id": "s3_e_long_only_h4_ai_metalabel",
        "instrument": "XAUUSD",
        "source": source,
        "evaluated_at": now_iso,
        "latest_h4_timestamp": latest_h4.timestamp.isoformat(),
        "latest_d1_timestamp": d1_bars[-1].timestamp.isoformat(),
        "execution_mode": "READ_ONLY_PAPER",
        "signal": signal,
        "reason": reason,
        "h4_bars_loaded": len(h4_bars),
        "d1_bars_loaded": len(d1_bars),
        "ai_threshold": AI_BASE_RATE_THRESHOLD,
        "ai_win_probability": round(ai_prob, 4),
        "ai_approved": ai_approved,
        "metrics": {
            "h4_close": round(latest_h4.c, 2),
            "h4_donchian20_high": round(donchian20_high, 2),
            "h4_atr14": round(h4_atr14, 2),
            "h4_rsi14": round(h4_rsi14, 2),
            "atr_ratio": round(atr_ratio, 3),
            "d1_close": round(d1_close, 2),
            "d1_ema20": round(d1_ema20, 2),
            "d1_trend_bullish": d1_trend_bullish,
            "suggested_stop_loss": round(suggested_sl, 2),
            "initial_risk_pts": round(stop_distance, 2),
            "max_hold_h4_bars": 30,
        },
        "research_benchmark": S3E_RESEARCH_BENCHMARK,
    }


async def evaluate_s3e_live(
    session: AsyncSession,
    *,
    instrument: str = "XAUUSD",
    source: str = "mt5",
) -> dict[str, Any]:
    """Load latest completed H4 & D1 candles from PostgreSQL and evaluate S3-E."""
    h4_stmt = (
        select(CandleRecord)
        .where(
            CandleRecord.instrument == instrument,
            CandleRecord.timeframe == "4h",
            CandleRecord.source == source,
            CandleRecord.is_complete.is_(True),
        )
        .order_by(desc(CandleRecord.timestamp))
        .limit(100)
    )
    d1_stmt = (
        select(CandleRecord)
        .where(
            CandleRecord.instrument == instrument,
            CandleRecord.timeframe == "1d",
            CandleRecord.source == source,
            CandleRecord.is_complete.is_(True),
        )
        .order_by(desc(CandleRecord.timestamp))
        .limit(80)
    )
    h4_rows = list((await session.execute(h4_stmt)).scalars().all())
    d1_rows = list((await session.execute(d1_stmt)).scalars().all())

    h4_bars = [
        SimpleBar(
            timestamp=r.timestamp,
            o=float(r.open),
            h=float(r.high),
            l=float(r.low),
            c=float(r.close),
        )
        for r in reversed(h4_rows)
    ]
    d1_bars = [
        SimpleBar(
            timestamp=r.timestamp,
            o=float(r.open),
            h=float(r.high),
            l=float(r.low),
            c=float(r.close),
        )
        for r in reversed(d1_rows)
    ]
    return evaluate_s3e_from_bars(h4_bars, d1_bars, source=source)
