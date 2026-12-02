"""Pure, causal, DB-free technical indicators for Stage S2 (Decimal-safe).

Every indicator at index i uses strictly candles[0..i] within a single contiguous
segment. No future data is ever accessed.
"""

from __future__ import annotations

from decimal import Decimal
import math

from research.strategy_s2.types import Candle

ZERO = Decimal("0")
ONE = Decimal("1")
TWO = Decimal("2")
HUNDRED = Decimal("100")


def _extract_source(candles: list[Candle], source: str) -> list[Decimal]:
    if source == "close":
        return [c.close for c in candles]
    if source == "high":
        return [c.high for c in candles]
    if source == "low":
        return [c.low for c in candles]
    if source == "hlc3":
        return [(c.high + c.low + c.close) / Decimal("3") for c in candles]
    raise ValueError(f"Unsupported price source: {source}")


def sma_series(values: list[Decimal], period: int) -> list[Decimal | None]:
    out: list[Decimal | None] = [None] * len(values)
    if period < 1 or len(values) < period:
        return out
    running = ZERO
    p = Decimal(period)
    for i, v in enumerate(values):
        running += v
        if i >= period:
            running -= values[i - period]
        if i >= period - 1:
            out[i] = running / p
    return out


def ema_series(values: list[Decimal], period: int) -> list[Decimal | None]:
    out: list[Decimal | None] = [None] * len(values)
    if period < 1 or len(values) < period:
        return out
    k = TWO / Decimal(period + 1)
    one_minus_k = ONE - k
    seed = sum(values[:period], ZERO) / Decimal(period)
    out[period - 1] = seed
    prev = seed
    for i in range(period, len(values)):
        prev = values[i] * k + prev * one_minus_k
        out[i] = prev
    return out


def ema_slope_series(
    values: list[Decimal],
    period: int,
    lookback_bars: int = 3,
    point_size: Decimal = Decimal("0.01"),
) -> list[Decimal | None]:
    ema = ema_series(values, period)
    out: list[Decimal | None] = [None] * len(values)
    for i in range(lookback_bars, len(values)):
        cur = ema[i]
        prev = ema[i - lookback_bars]
        if cur is not None and prev is not None:
            out[i] = (cur - prev) / point_size
    return out


def atr_series(candles: list[Candle], period: int = 14) -> list[Decimal | None]:
    n = len(candles)
    out: list[Decimal | None] = [None] * n
    if period < 1 or n <= period:
        return out
    trs: list[Decimal] = [ZERO] * n
    trs[0] = candles[0].high - candles[0].low
    for i in range(1, n):
        c = candles[i]
        pc = candles[i - 1].close
        trs[i] = max(c.high - c.low, abs(c.high - pc), abs(c.low - pc))

    p = Decimal(period)
    prev_atr = sum(trs[1 : period + 1], ZERO) / p
    out[period] = prev_atr
    for i in range(period + 1, n):
        prev_atr = (prev_atr * Decimal(period - 1) + trs[i]) / p
        out[i] = prev_atr
    return out


def rsi_series(candles: list[Candle], period: int = 14) -> list[Decimal | None]:
    n = len(candles)
    out: list[Decimal | None] = [None] * n
    if period < 1 or n <= period:
        return out
    gains = ZERO
    losses = ZERO
    for i in range(1, period + 1):
        d = candles[i].close - candles[i - 1].close
        if d > ZERO:
            gains += d
        else:
            losses -= d
    p = Decimal(period)
    avg_g = gains / p
    avg_l = losses / p
    out[period] = HUNDRED if avg_l == ZERO else HUNDRED - (HUNDRED / (ONE + avg_g / avg_l))
    for i in range(period + 1, n):
        d = candles[i].close - candles[i - 1].close
        g = d if d > ZERO else ZERO
        l = -d if d < ZERO else ZERO
        avg_g = (avg_g * Decimal(period - 1) + g) / p
        avg_l = (avg_l * Decimal(period - 1) + l) / p
        out[i] = HUNDRED if avg_l == ZERO else HUNDRED - (HUNDRED / (ONE + avg_g / avg_l))
    return out


def adx_series(candles: list[Candle], period: int = 14) -> list[Decimal | None]:
    n = len(candles)
    out: list[Decimal | None] = [None] * n
    if period < 2 or n < 2 * period + 1:
        return out

    tr: list[Decimal] = [ZERO] * n
    plus_dm: list[Decimal] = [ZERO] * n
    minus_dm: list[Decimal] = [ZERO] * n

    for i in range(1, n):
        c = candles[i]
        p = candles[i - 1]
        tr[i] = max(c.high - c.low, abs(c.high - p.close), abs(c.low - p.close))
        up_move = c.high - p.high
        down_move = p.low - c.low
        plus_dm[i] = up_move if (up_move > down_move and up_move > ZERO) else ZERO
        minus_dm[i] = down_move if (down_move > up_move and down_move > ZERO) else ZERO

    sm_tr = sum(tr[1 : period + 1], ZERO)
    sm_pdm = sum(plus_dm[1 : period + 1], ZERO)
    sm_mdm = sum(minus_dm[1 : period + 1], ZERO)

    dx_vals: list[Decimal | None] = [None] * n
    for i in range(period, n):
        if i > period:
            sm_tr = sm_tr - (sm_tr / Decimal(period)) + tr[i]
            sm_pdm = sm_pdm - (sm_pdm / Decimal(period)) + plus_dm[i]
            sm_mdm = sm_mdm - (sm_mdm / Decimal(period)) + minus_dm[i]
        if sm_tr == ZERO:
            dx_vals[i] = ZERO
        else:
            pdi = HUNDRED * (sm_pdm / sm_tr)
            mdi = HUNDRED * (sm_mdm / sm_tr)
            denom = pdi + mdi
            dx_vals[i] = ZERO if denom == ZERO else HUNDRED * abs(pdi - mdi) / denom

    first_adx_idx = 2 * period - 1
    seed_slice = [x for x in dx_vals[period : first_adx_idx + 1] if x is not None]
    if len(seed_slice) < period:
        return out
    adx = sum(seed_slice, ZERO) / Decimal(period)
    out[first_adx_idx] = adx
    for i in range(first_adx_idx + 1, n):
        dx = dx_vals[i]
        if dx is not None:
            adx = (adx * Decimal(period - 1) + dx) / Decimal(period)
            out[i] = adx
    return out


def donchian_series(
    candles: list[Candle],
    period: int,
) -> dict[str, list[Decimal | None]]:
    """Causal Donchian channel over [i - period + 1 .. i]. Use shift=1 in rules to compare against prior N bars."""
    n = len(candles)
    upper: list[Decimal | None] = [None] * n
    lower: list[Decimal | None] = [None] * n
    middle: list[Decimal | None] = [None] * n
    for i in range(period - 1, n):
        window = candles[i - period + 1 : i + 1]
        hi = max(c.high for c in window)
        lo = min(c.low for c in window)
        upper[i] = hi
        lower[i] = lo
        middle[i] = (hi + lo) / TWO
    return {"upper": upper, "lower": lower, "middle": middle}


def bollinger_series(
    candles: list[Candle],
    period: int = 20,
    std_dev: Decimal = Decimal("2.0"),
) -> dict[str, list[Decimal | None]]:
    closes = [c.close for c in candles]
    mid = sma_series(closes, period)
    n = len(candles)
    upper: list[Decimal | None] = [None] * n
    lower: list[Decimal | None] = [None] * n
    for i in range(period - 1, n):
        m = mid[i]
        if m is None:
            continue
        var = sum((closes[j] - m) ** 2 for j in range(i - period + 1, i + 1)) / Decimal(period)
        sd = Decimal(str(math.sqrt(float(var))))
        upper[i] = m + std_dev * sd
        lower[i] = m - std_dev * sd
    return {"upper": upper, "middle": mid, "lower": lower}


def kaufman_efficiency_series(candles: list[Candle], period: int = 20) -> list[Decimal | None]:
    n = len(candles)
    out: list[Decimal | None] = [None] * n
    for i in range(period, n):
        direction = abs(candles[i].close - candles[i - period].close)
        volatility = sum(
            (abs(candles[j].close - candles[j - 1].close) for j in range(i - period + 1, i + 1)),
            ZERO,
        )
        out[i] = ZERO if volatility == ZERO else direction / volatility
    return out


def rolling_percentile_series(
    values: list[Decimal | None],
    window: int = 100,
) -> list[Decimal | None]:
    """Strictly backward rolling percentile rank in [0, 100] using only values <= i (Amendment A6)."""
    n = len(values)
    out: list[Decimal | None] = [None] * n
    for i in range(n):
        cur = values[i]
        if cur is None:
            continue
        start = max(0, i - window + 1)
        hist = [v for v in values[start : i + 1] if v is not None]
        if len(hist) < window:
            continue
        less_or_eq = sum(1 for v in hist if v <= cur)
        out[i] = (Decimal(less_or_eq) / Decimal(len(hist))) * HUNDRED
    return out


def causal_htf_ema_bias(
    candles: list[Candle],
    htf_seconds: int,
    period: int,
    *,
    persist_across_rollover: bool = False,
) -> tuple[list[Decimal | None], list[Decimal | None]]:
    """Causal higher-timeframe EMA and slope aligned to M5 bars.

    An M5 bar at time t ONLY sees HTF buckets that have COMPLETELY CLOSED at or before t.
    Never peeks into the currently forming HTF bar.

    Protocol v1.2 (Condition D2): When persist_across_rollover=True, HTF state persists
    across scheduled daily rollover gaps (B2: 3600-7500s in 22:00-01:00 UTC) without
    fabricating any bars during rollover, while STILL resetting on weekend boundaries
    and all unplanned data gaps.
    """
    from research.strategy_s2.data_loader import M5_STEP_SEC, is_scheduled_daily_rollover_gap

    n = len(candles)
    htf_ema_at_m5: list[Decimal | None] = [None] * n
    htf_slope_at_m5: list[Decimal | None] = [None] * n
    if n == 0:
        return htf_ema_at_m5, htf_slope_at_m5

    closed_htf_closes: list[Decimal] = []
    cur_bucket: int | None = None
    cur_close: Decimal = ZERO
    k = TWO / Decimal(period + 1)
    one_minus_k = ONE - k
    ema_val: Decimal | None = None
    prev_ema_val: Decimal | None = None

    for i, c in enumerate(candles):
        if i > 0:
            delta = c.epoch_sec - candles[i - 1].epoch_sec
            if delta != M5_STEP_SEC:
                if persist_across_rollover and is_scheduled_daily_rollover_gap(candles[i - 1].epoch_sec, c.epoch_sec):
                    # Scheduled daily rollover: close the last pre-rollover HTF bucket, keep EMA state
                    if cur_bucket is not None:
                        closed_htf_closes.append(cur_close)
                        if len(closed_htf_closes) == period:
                            ema_val = sum(closed_htf_closes, ZERO) / Decimal(period)
                        elif len(closed_htf_closes) > period and ema_val is not None:
                            prev_ema_val = ema_val
                            ema_val = cur_close * k + ema_val * one_minus_k
                    cur_bucket = None
                else:
                    # Weekend boundary or unplanned data gap -> hard reset HTF state
                    closed_htf_closes = []
                    cur_bucket = None
                    ema_val = None
                    prev_ema_val = None

        bucket = c.epoch_sec // htf_seconds
        if cur_bucket is not None and bucket != cur_bucket:
            closed_htf_closes.append(cur_close)
            if len(closed_htf_closes) == period:
                ema_val = sum(closed_htf_closes, ZERO) / Decimal(period)
            elif len(closed_htf_closes) > period and ema_val is not None:
                prev_ema_val = ema_val
                ema_val = cur_close * k + ema_val * one_minus_k
        cur_bucket = bucket
        cur_close = c.close
        htf_ema_at_m5[i] = ema_val
        if ema_val is not None and prev_ema_val is not None:
            htf_slope_at_m5[i] = ema_val - prev_ema_val

    return htf_ema_at_m5, htf_slope_at_m5


def compute_indicator_map(
    candles: list[Candle],
    indicator_specs: list[dict],
    point_size: Decimal = Decimal("0.01"),
) -> dict[str, dict[str, list[Decimal | None]]]:
    """Compute all allowlisted indicators declared in a StrategyDefinition for one segment."""
    result: dict[str, dict[str, list[Decimal | None]]] = {}
    for spec in indicator_specs:
        alias = spec["alias"]
        itype = spec["type"]
        params = spec.get("params", {})
        period = int(params.get("period", 14))
        src = params.get("source", "close")
        if itype == "EMA":
            result[alias] = {"value": ema_series(_extract_source(candles, src), period)}
        elif itype == "SMA":
            result[alias] = {"value": sma_series(_extract_source(candles, src), period)}
        elif itype == "ATR":
            result[alias] = {"value": atr_series(candles, period)}
        elif itype == "ADX":
            result[alias] = {"value": adx_series(candles, period)}
        elif itype == "RSI":
            result[alias] = {"value": rsi_series(candles, period)}
        elif itype == "DONCHIAN":
            result[alias] = donchian_series(candles, period)
        elif itype == "BOLLINGER":
            sd = Decimal(str(params.get("std_dev", 2.0)))
            result[alias] = bollinger_series(candles, period, sd)
        elif itype == "EMA_SLOPE":
            lb = int(params.get("lookback_bars", 3))
            result[alias] = {
                "value": ema_slope_series(_extract_source(candles, src), period, lb, point_size)
            }
        else:
            raise ValueError(f"Indicator type '{itype}' is not in the allowlist")
    return result
