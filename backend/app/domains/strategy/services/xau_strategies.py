from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Protocol

from app.domains.strategy.services.configuration import (
    STRATEGY_TYPE_EMA_RSI_ATR,
    STRATEGY_TYPE_ENGULFING_TRAP,
    STRATEGY_TYPE_GOLD_VOLUME_PROFILE,
    STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER,
    STRATEGY_TYPE_SUPERTREND_MOMENTUM,
    required_candles_for_configuration,
    validate_strategy_configuration,
)
from app.domains.strategy.services.signal_evaluator import (
    SignalAction,
    StrategyEvaluationError,
    evaluate_moving_average_crossover,
)


class CandleLike(Protocol):
    timestamp: datetime
    open: Decimal | float
    high: Decimal | float
    low: Decimal | float
    close: Decimal | float
    volume: Decimal | float | int | None


@dataclass(frozen=True, slots=True)
class OHLCVCandle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(frozen=True, slots=True)
class EvaluatedSignal:
    action: SignalAction
    reason: str
    indicators: dict[str, Any]
    proposed_stop_loss: Decimal | None = None
    proposed_take_profit: Decimal | None = None
    evaluated_at: datetime | None = None


def _to_float(value: Decimal | float | int | None) -> float:
    if value is None:
        return 0.0
    return float(value)


def _to_decimal_price(value: float | None) -> Decimal | None:
    if value is None or value <= 0:
        return None
    return Decimal(f"{value:.5f}")


def compute_ema_series(values: Sequence[float], period: int) -> list[float]:
    if len(values) < period:
        return []
    k = 2.0 / (period + 1)
    sma = sum(values[:period]) / period
    emas = [sma]
    for val in values[period:]:
        emas.append(val * k + emas[-1] * (1.0 - k))
    return emas


def compute_rsi(closes: Sequence[float], period: int) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        delta = closes[i] - closes[i - 1]
        if delta >= 0:
            gains += delta
        else:
            losses -= delta
    avg_gain = gains / period
    avg_loss = losses / period
    for i in range(period + 1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gain = delta if delta > 0 else 0.0
        loss = -delta if delta < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0.0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def compute_atr(candles: Sequence[CandleLike], period: int) -> float:
    if len(candles) < period + 1:
        return 0.0
    trs: list[float] = []
    for i in range(1, len(candles)):
        h = _to_float(candles[i].high)
        l = _to_float(candles[i].low)
        prev_c = _to_float(candles[i - 1].close)
        tr = max(h - l, abs(h - prev_c), abs(l - prev_c))
        trs.append(tr)
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def compute_volume_profile(
    candles: Sequence[CandleLike],
    price_bins: int,
    value_area_pct: float,
) -> tuple[float, float, float]:
    """Compute (val, poc, vah) over the provided candle window."""
    lows = [_to_float(c.low) for c in candles]
    highs = [_to_float(c.high) for c in candles]
    min_price = min(lows)
    max_price = max(highs)
    if max_price <= min_price:
        return min_price, min_price, max_price

    bin_width = (max_price - min_price) / price_bins
    volumes = [0.0] * price_bins

    for c in candles:
        h = _to_float(c.high)
        l = _to_float(c.low)
        cl = _to_float(c.close)
        vol = _to_float(c.volume)
        if vol <= 0:
            # Fallback to range-weighted proxy when broker tick volume is zero.
            vol = max(h - l, 0.01)
        typical = (h + l + cl) / 3.0
        idx = int((typical - min_price) / bin_width)
        idx = max(0, min(price_bins - 1, idx))
        volumes[idx] += vol

    total_vol = sum(volumes)
    if total_vol <= 0:
        mid = (min_price + max_price) / 2.0
        return min_price, mid, max_price

    poc_idx = max(range(price_bins), key=lambda i: volumes[i])
    target_vol = total_vol * value_area_pct

    low_idx = poc_idx
    high_idx = poc_idx
    cum_vol = volumes[poc_idx]

    while cum_vol < target_vol and (low_idx > 0 or high_idx < price_bins - 1):
        next_low_vol = volumes[low_idx - 1] if low_idx > 0 else -1.0
        next_high_vol = volumes[high_idx + 1] if high_idx < price_bins - 1 else -1.0
        if next_high_vol >= next_low_vol and high_idx < price_bins - 1:
            high_idx += 1
            cum_vol += volumes[high_idx]
        elif low_idx > 0:
            low_idx -= 1
            cum_vol += volumes[low_idx]
        else:
            break

    val = min_price + low_idx * bin_width
    poc = min_price + (poc_idx + 0.5) * bin_width
    vah = min_price + (high_idx + 1) * bin_width
    return val, poc, vah


def compute_supertrend(
    candles: Sequence[CandleLike],
    atr_period: int,
    atr_multiplier: float,
) -> tuple[list[float], list[int]]:
    """Return (supertrend_values, directions) where direction is +1 (bullish) or -1 (bearish)."""
    n = len(candles)
    if n < atr_period + 2:
        return [], []

    trs: list[float] = [0.0]
    for i in range(1, n):
        h = _to_float(candles[i].high)
        l = _to_float(candles[i].low)
        prev_c = _to_float(candles[i - 1].close)
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))

    atrs: list[float] = [0.0] * n
    first_atr = sum(trs[1 : atr_period + 1]) / atr_period
    atrs[atr_period] = first_atr
    for i in range(atr_period + 1, n):
        atrs[i] = (atrs[i - 1] * (atr_period - 1) + trs[i]) / atr_period

    upper_band = [0.0] * n
    lower_band = [0.0] * n
    supertrend = [0.0] * n
    direction = [1] * n

    for i in range(atr_period, n):
        h = _to_float(candles[i].high)
        l = _to_float(candles[i].low)
        c = _to_float(candles[i].close)
        hl2 = (h + l) / 2.0
        basic_upper = hl2 + atr_multiplier * atrs[i]
        basic_lower = hl2 - atr_multiplier * atrs[i]

        if i == atr_period:
            upper_band[i] = basic_upper
            lower_band[i] = basic_lower
            direction[i] = 1 if c >= hl2 else -1
            supertrend[i] = lower_band[i] if direction[i] == 1 else upper_band[i]
            continue

        prev_c = _to_float(candles[i - 1].close)
        upper_band[i] = (
            basic_upper
            if basic_upper < upper_band[i - 1] or prev_c > upper_band[i - 1]
            else upper_band[i - 1]
        )
        lower_band[i] = (
            basic_lower
            if basic_lower > lower_band[i - 1] or prev_c < lower_band[i - 1]
            else lower_band[i - 1]
        )

        if direction[i - 1] == 1:
            if c < lower_band[i]:
                direction[i] = -1
                supertrend[i] = upper_band[i]
            else:
                direction[i] = 1
                supertrend[i] = lower_band[i]
        else:
            if c > upper_band[i]:
                direction[i] = 1
                supertrend[i] = lower_band[i]
            else:
                direction[i] = -1
                supertrend[i] = upper_band[i]

    return supertrend, direction


def evaluate_gold_volume_profile(
    candles: Sequence[CandleLike],
    cfg: dict[str, Any],
    evaluated_at: datetime,
) -> EvaluatedSignal:
    lookback = cfg["lookback_bars"]
    profile_window = candles[-(lookback + 1) : -1]
    latest = candles[-1]

    val, poc, vah = compute_volume_profile(
        profile_window,
        price_bins=cfg["price_bins"],
        value_area_pct=cfg["value_area_pct"],
    )
    closes = [_to_float(c.close) for c in candles]
    rsi = compute_rsi(closes[-(cfg["rsi_period"] * 3 + 2) :], cfg["rsi_period"])
    atr = compute_atr(candles[-(cfg["atr_period"] * 3 + 2) :], cfg["atr_period"])

    o = _to_float(latest.open)
    h = _to_float(latest.high)
    l = _to_float(latest.low)
    c = _to_float(latest.close)

    indicators = {
        "val": round(val, 4),
        "poc": round(poc, 4),
        "vah": round(vah, 4),
        "rsi": round(rsi, 2),
        "atr": round(atr, 4),
    }

    if atr <= 0 or vah <= val:
        return EvaluatedSignal(
            action=SignalAction.HOLD,
            reason="Flat volume profile or zero ATR",
            indicators=indicators,
            evaluated_at=evaluated_at,
        )

    # Bullish VAL liquidity sweep + reclaim
    if l < val and c >= val and c > o and rsi <= cfg["rsi_oversold_max"]:
        stop_dist = max(c - l, cfg["atr_stop_mult"] * atr)
        sl = c - stop_dist
        tp = max(poc, c + stop_dist * cfg["risk_reward"])
        return EvaluatedSignal(
            action=SignalAction.BUY,
            reason="VAL sweep & bullish reclaim with RSI confirmation",
            indicators=indicators,
            proposed_stop_loss=_to_decimal_price(sl),
            proposed_take_profit=_to_decimal_price(tp),
            evaluated_at=evaluated_at,
        )

    # Bearish VAH liquidity sweep + rejection
    if h > vah and c <= vah and c < o and rsi >= cfg["rsi_overbought_min"]:
        stop_dist = max(h - c, cfg["atr_stop_mult"] * atr)
        sl = c + stop_dist
        tp = min(poc, c - stop_dist * cfg["risk_reward"])
        return EvaluatedSignal(
            action=SignalAction.SELL,
            reason="VAH sweep & bearish rejection with RSI confirmation",
            indicators=indicators,
            proposed_stop_loss=_to_decimal_price(sl),
            proposed_take_profit=_to_decimal_price(tp),
            evaluated_at=evaluated_at,
        )

    return EvaluatedSignal(
        action=SignalAction.HOLD,
        reason="Price inside value area without sweep rejection",
        indicators=indicators,
        evaluated_at=evaluated_at,
    )


def evaluate_engulfing_trap(
    candles: Sequence[CandleLike],
    cfg: dict[str, Any],
    evaluated_at: datetime,
) -> EvaluatedSignal:
    swing_lb = cfg["swing_lookback"]
    vol_lb = cfg["volume_lookback"]

    prior_window = candles[-(swing_lb + 2) : -2]
    prev = candles[-2]
    curr = candles[-1]

    swing_low = min(_to_float(c.low) for c in prior_window)
    swing_high = max(_to_float(c.high) for c in prior_window)

    atr = compute_atr(candles[-(cfg["atr_period"] * 3 + 2) :], cfg["atr_period"])
    vol_window = [_to_float(c.volume) for c in candles[-(vol_lb + 1) : -1]]
    avg_vol = sum(vol_window) / len(vol_window) if vol_window else 0.0
    curr_vol = _to_float(curr.volume)

    po, ph, pl, pc = (
        _to_float(prev.open),
        _to_float(prev.high),
        _to_float(prev.low),
        _to_float(prev.close),
    )
    co, ch, cl, cc = (
        _to_float(curr.open),
        _to_float(curr.high),
        _to_float(curr.low),
        _to_float(curr.close),
    )

    body = abs(cc - co)
    vol_ok = True if avg_vol <= 0 else curr_vol >= avg_vol * cfg["volume_mult"]

    indicators = {
        "swing_low": round(swing_low, 4),
        "swing_high": round(swing_high, 4),
        "atr": round(atr, 4),
        "body_atr_ratio": round(body / atr, 3) if atr > 0 else 0.0,
        "volume_ratio": round(curr_vol / avg_vol, 3) if avg_vol > 0 else 1.0,
    }

    if atr <= 0:
        return EvaluatedSignal(
            action=SignalAction.HOLD,
            reason="Zero ATR",
            indicators=indicators,
            evaluated_at=evaluated_at,
        )

    strong_body = body >= cfg["min_body_atr_ratio"] * atr

    # Bullish Engulfing Trap: prev swept swing_low (bearish trap), curr engulfs bullishly
    prev_swept_low = pl < swing_low and pc < po
    bullish_engulf = cc > co and cc > po and co <= pc
    if prev_swept_low and bullish_engulf and strong_body and vol_ok:
        stop_dist = max(cc - min(pl, cl), cfg["atr_stop_mult"] * atr)
        sl = cc - stop_dist
        tp = cc + stop_dist * cfg["risk_reward"]
        return EvaluatedSignal(
            action=SignalAction.BUY,
            reason="Bullish engulfing trap after swing-low liquidity sweep",
            indicators=indicators,
            proposed_stop_loss=_to_decimal_price(sl),
            proposed_take_profit=_to_decimal_price(tp),
            evaluated_at=evaluated_at,
        )

    # Bearish Engulfing Trap: prev swept swing_high (bullish trap), curr engulfs bearishly
    prev_swept_high = ph > swing_high and pc > po
    bearish_engulf = cc < co and cc < po and co >= pc
    if prev_swept_high and bearish_engulf and strong_body and vol_ok:
        stop_dist = max(max(ph, ch) - cc, cfg["atr_stop_mult"] * atr)
        sl = cc + stop_dist
        tp = cc - stop_dist * cfg["risk_reward"]
        return EvaluatedSignal(
            action=SignalAction.SELL,
            reason="Bearish engulfing trap after swing-high liquidity sweep",
            indicators=indicators,
            proposed_stop_loss=_to_decimal_price(sl),
            proposed_take_profit=_to_decimal_price(tp),
            evaluated_at=evaluated_at,
        )

    return EvaluatedSignal(
        action=SignalAction.HOLD,
        reason="No liquidity sweep engulfing trap detected",
        indicators=indicators,
        evaluated_at=evaluated_at,
    )


def evaluate_ema_rsi_atr(
    candles: Sequence[CandleLike],
    cfg: dict[str, Any],
    evaluated_at: datetime,
) -> EvaluatedSignal:
    closes = [_to_float(c.close) for c in candles]
    fast_series = compute_ema_series(closes, cfg["fast_ema"])
    slow_series = compute_ema_series(closes, cfg["slow_ema"])
    rsi = compute_rsi(closes[-(cfg["rsi_period"] * 3 + 2) :], cfg["rsi_period"])
    atr = compute_atr(candles[-(cfg["atr_period"] * 3 + 2) :], cfg["atr_period"])

    if len(fast_series) < 2 or len(slow_series) < 2:
        raise StrategyEvaluationError("Insufficient candles for EMA RSI ATR evaluation")

    fast_now, fast_prev = fast_series[-1], fast_series[-2]
    slow_now, slow_prev = slow_series[-1], slow_series[-2]
    price = closes[-1]

    indicators = {
        "fast_ema": round(fast_now, 4),
        "slow_ema": round(slow_now, 4),
        "rsi": round(rsi, 2),
        "atr": round(atr, 4),
    }

    if atr <= 0:
        return EvaluatedSignal(
            action=SignalAction.HOLD,
            reason="Zero ATR",
            indicators=indicators,
            evaluated_at=evaluated_at,
        )

    if fast_prev <= slow_prev and fast_now > slow_now and rsi >= cfg["rsi_long_min"]:
        stop_dist = cfg["atr_stop_mult"] * atr
        return EvaluatedSignal(
            action=SignalAction.BUY,
            reason="Bullish EMA crossover confirmed by RSI regime",
            indicators=indicators,
            proposed_stop_loss=_to_decimal_price(price - stop_dist),
            proposed_take_profit=_to_decimal_price(price + stop_dist * cfg["risk_reward"]),
            evaluated_at=evaluated_at,
        )

    if fast_prev >= slow_prev and fast_now < slow_now and rsi <= cfg["rsi_short_max"]:
        stop_dist = cfg["atr_stop_mult"] * atr
        return EvaluatedSignal(
            action=SignalAction.SELL,
            reason="Bearish EMA crossover confirmed by RSI regime",
            indicators=indicators,
            proposed_stop_loss=_to_decimal_price(price + stop_dist),
            proposed_take_profit=_to_decimal_price(price - stop_dist * cfg["risk_reward"]),
            evaluated_at=evaluated_at,
        )

    return EvaluatedSignal(
        action=SignalAction.HOLD,
        reason="No EMA/RSI crossover trigger",
        indicators=indicators,
        evaluated_at=evaluated_at,
    )


def evaluate_supertrend_momentum(
    candles: Sequence[CandleLike],
    cfg: dict[str, Any],
    evaluated_at: datetime,
) -> EvaluatedSignal:
    closes = [_to_float(c.close) for c in candles]
    st_values, directions = compute_supertrend(
        candles,
        atr_period=cfg["atr_period"],
        atr_multiplier=cfg["atr_multiplier"],
    )
    ema_series = compute_ema_series(closes, cfg["trend_ema_period"])
    if len(directions) < 2 or not ema_series:
        raise StrategyEvaluationError("Insufficient candles for SuperTrend evaluation")

    dir_now, dir_prev = directions[-1], directions[-2]
    st_now = st_values[-1]
    trend_ema = ema_series[-1]
    price = closes[-1]

    indicators = {
        "supertrend": round(st_now, 4),
        "direction": dir_now,
        "trend_ema": round(trend_ema, 4),
    }

    if dir_prev == -1 and dir_now == 1 and price > trend_ema:
        stop_dist = max(price - st_now, 0.5)
        return EvaluatedSignal(
            action=SignalAction.BUY,
            reason="SuperTrend flipped bullish above trend EMA",
            indicators=indicators,
            proposed_stop_loss=_to_decimal_price(st_now),
            proposed_take_profit=_to_decimal_price(price + stop_dist * cfg["risk_reward"]),
            evaluated_at=evaluated_at,
        )

    if dir_prev == 1 and dir_now == -1 and price < trend_ema:
        stop_dist = max(st_now - price, 0.5)
        return EvaluatedSignal(
            action=SignalAction.SELL,
            reason="SuperTrend flipped bearish below trend EMA",
            indicators=indicators,
            proposed_stop_loss=_to_decimal_price(st_now),
            proposed_take_profit=_to_decimal_price(price - stop_dist * cfg["risk_reward"]),
            evaluated_at=evaluated_at,
        )

    return EvaluatedSignal(
        action=SignalAction.HOLD,
        reason="SuperTrend direction unchanged",
        indicators=indicators,
        evaluated_at=evaluated_at,
    )


def evaluate_strategy_candles(
    *,
    strategy_id: int,
    strategy_version: int,
    instrument: str,
    configuration: dict[str, Any],
    candles: Sequence[CandleLike],
    evaluated_at: datetime | None = None,
) -> EvaluatedSignal:
    """Unified deterministic strategy evaluator supporting all registered strategy types."""
    cfg = validate_strategy_configuration(configuration)
    needed = required_candles_for_configuration(cfg)
    if len(candles) < needed:
        raise StrategyEvaluationError(
            f"Insufficient completed candles: expected at least {needed}, received {len(candles)}"
        )

    ts = (evaluated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    strategy_type = cfg["type"]

    if strategy_type == STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER:
        prices = [
            c.close if isinstance(c.close, Decimal) else Decimal(f"{float(c.close):.5f}")
            for c in candles
        ]
        result = evaluate_moving_average_crossover(
            strategy_id=strategy_id,
            strategy_version=strategy_version,
            instrument=instrument,
            configuration=cfg,
            prices=prices,
            evaluated_at=ts,
        )
        return EvaluatedSignal(
            action=result.action,
            reason=result.reason,
            indicators={
                "fast_sma": str(result.fast_sma),
                "slow_sma": str(result.slow_sma),
                "previous_fast_sma": str(result.previous_fast_sma),
                "previous_slow_sma": str(result.previous_slow_sma),
            },
            evaluated_at=result.evaluated_at,
        )

    if strategy_type == STRATEGY_TYPE_GOLD_VOLUME_PROFILE:
        return evaluate_gold_volume_profile(candles, cfg, ts)

    if strategy_type == STRATEGY_TYPE_ENGULFING_TRAP:
        return evaluate_engulfing_trap(candles, cfg, ts)

    if strategy_type == STRATEGY_TYPE_EMA_RSI_ATR:
        return evaluate_ema_rsi_atr(candles, cfg, ts)

    if strategy_type == STRATEGY_TYPE_SUPERTREND_MOMENTUM:
        return evaluate_supertrend_momentum(candles, cfg, ts)

    raise StrategyEvaluationError(f"Unsupported strategy type: {strategy_type}")
