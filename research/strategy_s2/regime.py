"""Causal deterministic market regime feature computation (Amendment A6: fixed a priori)."""

from __future__ import annotations

from decimal import Decimal

from research.strategy_s2.data_loader import split_into_segments
from research.strategy_s2.indicators import (
    adx_series,
    atr_series,
    ema_slope_series,
    kaufman_efficiency_series,
    rolling_percentile_series,
)
from research.strategy_s2.types import Candle, DEFAULT_XAUUSD_SPEC, RegimeSnapshot, RegimeState, SymbolSpec

ZERO = Decimal("0")

# Fixed a priori thresholds (frozen in docs/s2/03_regime_and_advisor_spec.md)
ATR_PCTILE_VOLATILE = Decimal("80")
ADX_VOLATILE = Decimal("22")
ADX_TREND = Decimal("20")
EFFICIENCY_TREND = Decimal("0.30")
ATR_PCTILE_RANGE_MAX = Decimal("75")


def classify_session_utc(hour: int) -> str:
    if hour >= 22 or hour < 1:
        return "ROLLOVER"
    if 1 <= hour < 7:
        return "ASIA"
    if 7 <= hour < 12:
        return "LONDON"
    if 12 <= hour < 16:
        return "OVERLAP"
    if 16 <= hour < 21:
        return "NY_LATE"
    return "TRANSITION"


def compute_regime_series(
    candles: list[Candle],
    *,
    symbol_spec: SymbolSpec = DEFAULT_XAUUSD_SPEC,
    spread_state: str = "NORMAL",
    scheduled_news_epochs: set[int] | None = None,
    calendar_source: str = "none",
) -> list[RegimeSnapshot]:
    """Compute strictly causal RegimeSnapshot per candle (resetting at every segment boundary)."""
    snapshots: list[RegimeSnapshot] = []
    news_set = scheduled_news_epochs or set()

    for seg in split_into_segments(candles):
        closes = [c.close for c in seg]
        atrs = atr_series(seg, 14)
        atr_pcts = rolling_percentile_series(atrs, 100)
        adxs = adx_series(seg, 14)
        effs = kaufman_efficiency_series(seg, 20)
        slopes = ema_slope_series(closes, 20, 3, symbol_spec.point_size)

        for i, c in enumerate(seg):
            session = classify_session_utc(c.timestamp_utc.hour)
            news_flag = c.epoch_sec in news_set
            atr_v = atrs[i]
            pct_v = atr_pcts[i]
            adx_v = adxs[i]
            eff_v = effs[i]
            slope_v = slopes[i]

            if atr_v is None or pct_v is None or adx_v is None or eff_v is None or slope_v is None:
                state: RegimeState = "INSUFFICIENT_WARMUP"
                atr_pts = ZERO if atr_v is None else (atr_v / symbol_spec.point_size)
                snapshots.append(
                    RegimeSnapshot(
                        epoch_sec=c.epoch_sec,
                        timestamp_utc=c.timestamp_utc,
                        atr_points=atr_pts,
                        atr_percentile_100=pct_v or ZERO,
                        adx_14=adx_v or ZERO,
                        trend_efficiency_20=eff_v or ZERO,
                        ema_slope_points=slope_v or ZERO,
                        regime_state=state,
                        session_utc=session,
                        spread_state=spread_state,
                        scheduled_news_window=news_flag,
                        calendar_source=calendar_source,
                    )
                )
                continue

            if pct_v >= ATR_PCTILE_VOLATILE and adx_v >= ADX_VOLATILE:
                state = "VOLATILE_EXPANSION"
            elif adx_v >= ADX_TREND and eff_v >= EFFICIENCY_TREND:
                state = "TREND_UP" if slope_v > ZERO else ("TREND_DOWN" if slope_v < ZERO else "NO_CLEAR_REGIME")
            elif adx_v < ADX_TREND and pct_v < ATR_PCTILE_RANGE_MAX:
                state = "RANGE"
            else:
                state = "NO_CLEAR_REGIME"

            snapshots.append(
                RegimeSnapshot(
                    epoch_sec=c.epoch_sec,
                    timestamp_utc=c.timestamp_utc,
                    atr_points=atr_v / symbol_spec.point_size,
                    atr_percentile_100=pct_v,
                    adx_14=adx_v,
                    trend_efficiency_20=eff_v,
                    ema_slope_points=slope_v,
                    regime_state=state,
                    session_utc=session,
                    spread_state=spread_state,
                    scheduled_news_window=news_flag,
                    calendar_source=calendar_source,
                )
            )

    return snapshots
