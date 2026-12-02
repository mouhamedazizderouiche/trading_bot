"""Causality (look-ahead), segment gap-reset, and Amendment A3 GAP_INTERRUPTED tests."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from research.strategy_s2.engine import evaluate_strategy_signals
from research.strategy_s2.library import load_library_strategy
from research.strategy_s2.regime import compute_regime_series
from research.strategy_s2.types import Candle, Signal
from research.strategy_s2.validation.costs import CostModel
from research.strategy_s2.validation.simulator import simulate_trades


def _synthetic_candles(n: int, start_epoch: int = 1751353200, gap_at: int | None = None) -> list[Candle]:
    """Build deterministic M5 candles starting 2025-07-01 07:00 UTC (London open)."""
    candles: list[Candle] = []
    epoch = start_epoch
    seg = 0
    price = Decimal("2650.00")
    for i in range(n):
        if gap_at is not None and i == gap_at:
            epoch += 3600  # 1-hour unplanned data hole mid-session
            seg += 1
        delta = Decimal("1.20") if (i % 7 < 5) else Decimal("-1.50")
        o = price
        c = price + delta
        h = max(o, c) + Decimal("0.80")
        l = min(o, c) - Decimal("0.80")
        candles.append(
            Candle(
                epoch_sec=epoch,
                timestamp_utc=datetime.fromtimestamp(epoch, tz=timezone.utc),
                open=o,
                high=h,
                low=l,
                close=c,
                tick_volume=200 + i,
                segment_id=seg,
            )
        )
        price = c
        epoch += 300
    return candles


def test_zero_lookahead_signals_and_regime():
    """Mutating candles after index t MUST NOT change any signal or regime snapshot at <= t."""
    base_candles = _synthetic_candles(160)
    t = 120
    mutated = list(base_candles)
    for j in range(t + 1, len(mutated)):
        c = mutated[j]
        mutated[j] = Candle(
            epoch_sec=c.epoch_sec,
            timestamp_utc=c.timestamp_utc,
            open=c.open + Decimal("150.00"),
            high=c.high + Decimal("200.00"),
            low=c.low + Decimal("100.00"),
            close=c.close + Decimal("180.00"),
            tick_volume=c.tick_volume * 5,
            segment_id=c.segment_id,
        )

    for sid in ("s2_a_trend_pullback", "s2_b_pullback_window", "s2_c_session_breakout", "s2_d_range_reversion"):
        defn = load_library_strategy(sid)
        sig_base = evaluate_strategy_signals(defn, base_candles)
        sig_mut = evaluate_strategy_signals(defn, mutated)
        assert sig_base[: t + 1] == sig_mut[: t + 1], f"Look-ahead leak detected in {sid}"

    reg_base = compute_regime_series(base_candles)
    reg_mut = compute_regime_series(mutated)
    assert reg_base[: t + 1] == reg_mut[: t + 1], "Look-ahead leak detected in regime features"


def test_unplanned_gap_marks_gap_interrupted_without_foresight():
    """Amendment A3: An unplanned hole does NOT exit before the hole; it marks GAP_INTERRUPTED
    and values conservatively at worse of stop or first post-gap open."""
    defn = load_library_strategy("s2_c_session_breakout")
    # 5 bars: entry signal on bar 0 -> fills on bar 1 open -> unplanned hole before bar 3
    t0 = int(datetime(2025, 7, 1, 8, 0, tzinfo=timezone.utc).timestamp())
    candles = [
        Candle(t0, datetime.fromtimestamp(t0, tz=timezone.utc), Decimal("2650.00"), Decimal("2651.00"), Decimal("2649.00"), Decimal("2650.50"), 100, 0),
        Candle(t0 + 300, datetime.fromtimestamp(t0 + 300, tz=timezone.utc), Decimal("2650.50"), Decimal("2651.50"), Decimal("2650.00"), Decimal("2651.00"), 100, 0),
        Candle(t0 + 600, datetime.fromtimestamp(t0 + 600, tz=timezone.utc), Decimal("2651.00"), Decimal("2651.50"), Decimal("2650.50"), Decimal("2651.20"), 100, 0),
        # Unplanned 1-hour hole, post-gap opens BELOW stop (2645.00 < stop 2648.00)
        Candle(t0 + 4200, datetime.fromtimestamp(t0 + 4200, tz=timezone.utc), Decimal("2645.00"), Decimal("2646.00"), Decimal("2644.00"), Decimal("2645.50"), 100, 1),
    ]
    signals = [
        Signal("s2_c_session_breakout", candles[0].epoch_sec, candles[0].timestamp_utc, "BUY", Decimal("2648.00"), "test_buy"),
        Signal("s2_c_session_breakout", candles[1].epoch_sec, candles[1].timestamp_utc, "HOLD", None, "hold"),
        Signal("s2_c_session_breakout", candles[2].epoch_sec, candles[2].timestamp_utc, "HOLD", None, "hold"),
        Signal("s2_c_session_breakout", candles[3].epoch_sec, candles[3].timestamp_utc, "HOLD", None, "hold"),
    ]
    trades = simulate_trades(defn, candles, signals, CostModel(spread_points=25))
    assert len(trades) == 1
    tr = trades[0]
    assert tr.exit_reason == "GAP_INTERRUPTED"
    # Worse of stop (2648.00) or post-gap open (2645.00) = 2645.00 minus 0.05 slippage = 2644.95
    assert tr.exit_fill_price == Decimal("2644.95")


def test_calendar_rollover_closes_as_calendar_close():
    """Amendment A3: Calendar-known rollover boundary (21:55 UTC) exits cleanly as CALENDAR_CLOSE."""
    defn = load_library_strategy("s2_c_session_breakout")
    t0 = int(datetime(2025, 7, 1, 21, 45, tzinfo=timezone.utc).timestamp())
    candles = [
        Candle(t0, datetime.fromtimestamp(t0, tz=timezone.utc), Decimal("2650.00"), Decimal("2651.00"), Decimal("2649.50"), Decimal("2650.50"), 100, 0),
        Candle(t0 + 300, datetime.fromtimestamp(t0 + 300, tz=timezone.utc), Decimal("2650.50"), Decimal("2651.20"), Decimal("2650.00"), Decimal("2650.80"), 100, 0),
        Candle(t0 + 600, datetime.fromtimestamp(t0 + 600, tz=timezone.utc), Decimal("2650.80"), Decimal("2651.50"), Decimal("2650.40"), Decimal("2651.10"), 100, 0),  # 21:55 UTC
    ]
    signals = [
        Signal("s2_c_session_breakout", candles[0].epoch_sec, candles[0].timestamp_utc, "BUY", Decimal("2645.00"), "test_buy"),
        Signal("s2_c_session_breakout", candles[1].epoch_sec, candles[1].timestamp_utc, "HOLD", None, "hold"),
        Signal("s2_c_session_breakout", candles[2].epoch_sec, candles[2].timestamp_utc, "HOLD", None, "hold"),
    ]
    trades = simulate_trades(defn, candles, signals, CostModel(spread_points=25))
    assert len(trades) == 1
    assert trades[0].exit_reason == "CALENDAR_CLOSE"
