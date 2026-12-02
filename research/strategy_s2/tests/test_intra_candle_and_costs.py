"""Tests for Amendment A1 (point-size assertion & rollover spread) and A2 (intra-candle SL-first & gap-through-stop)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import pytest

from research.strategy_s2.library import load_library_strategy
from research.strategy_s2.types import Candle, DEFAULT_XAUUSD_SPEC, Signal, SymbolSpec
from research.strategy_s2.validation.costs import CostModel
from research.strategy_s2.validation.simulator import simulate_trades


def test_point_size_assertion_fails_loudly_on_wrong_xauusd_spec():
    """Amendment A1: XAUUSD with point_size != 0.01 must raise ValueError immediately."""
    with pytest.raises(ValueError, match="point_size=0.01"):
        SymbolSpec(symbol="XAUUSD", point_size=Decimal("0.001"), digits=3, contract_size=Decimal("100"))

    assert DEFAULT_XAUUSD_SPEC.points_to_price(25) == Decimal("0.25")


def test_rollover_doubled_spread_sensitivity():
    cm = CostModel(spread_points=25, double_spread_in_rollover=True)
    normal_dt = datetime(2025, 7, 1, 10, 0, tzinfo=timezone.utc)
    rollover_dt = datetime(2025, 7, 1, 22, 30, tzinfo=timezone.utc)
    assert cm.spread_price(normal_dt) == Decimal("0.25")
    assert cm.spread_price(rollover_dt) == Decimal("0.50")
    assert cm.commission_provenance == "ESTIMATE_UNVERIFIED"
    assert cm.commission_price_rt == Decimal("0.07")


def test_intra_candle_sl_and_tp_both_hit_stop_wins_first():
    """Amendment A2: When both SL and TP are reachable in one M5 candle, STOP hits first."""
    defn = load_library_strategy("s2_d_range_reversion")
    t0 = int(datetime(2025, 7, 1, 2, 0, tzinfo=timezone.utc).timestamp())
    candles = [
        Candle(t0, datetime.fromtimestamp(t0, tz=timezone.utc), Decimal("2650.00"), Decimal("2651.00"), Decimal("2649.00"), Decimal("2650.00"), 100, 0),
        # Entry at 2650.00 + 0.25 spread + 0.05 slip = 2650.30; stop=2648.00 (1R=2.30), TP=2650.30+1.2*2.30=2653.06
        # Bar 1 touches BOTH 2647.00 (below stop) AND 2656.00 (above TP)
        Candle(t0 + 300, datetime.fromtimestamp(t0 + 300, tz=timezone.utc), Decimal("2650.00"), Decimal("2656.00"), Decimal("2647.00"), Decimal("2655.00"), 200, 0),
    ]
    signals = [
        Signal("s2_d_range_reversion", candles[0].epoch_sec, candles[0].timestamp_utc, "BUY", Decimal("2648.00"), "test_buy"),
        Signal("s2_d_range_reversion", candles[1].epoch_sec, candles[1].timestamp_utc, "HOLD", None, "hold"),
    ]
    trades = simulate_trades(defn, candles, signals, CostModel(spread_points=25))
    assert len(trades) == 1
    assert trades[0].exit_reason == "STOP_LOSS"
    assert trades[0].net_r < Decimal("0")


def test_gap_through_stop_fills_at_worse_of_open_or_stop_plus_slippage():
    """Amendment A2: Stop gapped through at candle open fills at Open - slippage (worse than stop)."""
    defn = load_library_strategy("s2_d_range_reversion")
    t0 = int(datetime(2025, 7, 1, 2, 0, tzinfo=timezone.utc).timestamp())
    candles = [
        Candle(t0, datetime.fromtimestamp(t0, tz=timezone.utc), Decimal("2650.00"), Decimal("2651.00"), Decimal("2649.00"), Decimal("2650.00"), 100, 0),
        Candle(t0 + 300, datetime.fromtimestamp(t0 + 300, tz=timezone.utc), Decimal("2650.00"), Decimal("2651.00"), Decimal("2649.00"), Decimal("2650.20"), 100, 0),
        # Bar 2 opens at 2644.00, far below stop 2648.00
        Candle(t0 + 600, datetime.fromtimestamp(t0 + 600, tz=timezone.utc), Decimal("2644.00"), Decimal("2649.00"), Decimal("2643.50"), Decimal("2646.00"), 150, 0),
    ]
    signals = [
        Signal("s2_d_range_reversion", candles[0].epoch_sec, candles[0].timestamp_utc, "BUY", Decimal("2648.00"), "test_buy"),
        Signal("s2_d_range_reversion", candles[1].epoch_sec, candles[1].timestamp_utc, "HOLD", None, "hold"),
        Signal("s2_d_range_reversion", candles[2].epoch_sec, candles[2].timestamp_utc, "HOLD", None, "hold"),
    ]
    trades = simulate_trades(defn, candles, signals, CostModel(spread_points=25))
    assert len(trades) == 1
    assert trades[0].exit_reason == "STOP_LOSS"
    # Open 2644.00 - 0.05 slippage = 2643.95 (worse than stop 2648.00)
    assert trades[0].exit_fill_price == Decimal("2643.95")
