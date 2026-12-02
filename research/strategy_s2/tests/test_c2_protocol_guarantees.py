"""Condition C2 mandatory protocol-guarantee unit tests."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import pytest

from research.strategy_s2.data_loader import (
    DEFAULT_DATASET_PATH,
    EXPECTED_DATASET_SHA256,
    load_date_range_candles,
    load_partition_candles,
    sha256_file,
)
from research.strategy_s2.engine import evaluate_strategy_signals
from research.strategy_s2.indicators import causal_htf_ema_bias
from research.strategy_s2.library import load_library_strategy
from research.strategy_s2.regime import compute_regime_series
from research.strategy_s2.types import Candle, Signal
from research.strategy_s2.validation.costs import CostModel
from research.strategy_s2.validation.simulator import simulate_trades

REPO_ROOT = Path(__file__).resolve().parents[3]
MANIFEST_PATH = REPO_ROOT / "docs" / "s2" / "MANIFEST_v1.1.1.sha256"


def test_every_manifest_hash_matches_its_file():
    """C2-1: Every SHA-256 entry in MANIFEST_v1.1.1.sha256 matches its file on disk."""
    assert MANIFEST_PATH.is_file(), "MANIFEST_v1.1.1.sha256 must exist"
    lines = [l.strip() for l in MANIFEST_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) >= 10
    for line in lines:
        expected, rel_path = line.split("  ", 1)
        target = REPO_ROOT / rel_path
        assert target.is_file(), f"Missing manifest file: {rel_path}"
        assert sha256_file(target) == expected, f"Hash mismatch for {rel_path}"


def test_signal_on_candle_t_fills_only_at_t_plus_1_open_never_same_candle():
    """C2-2: A signal on candle t fills strictly at candle t+1 open, never on candle t."""
    defn = load_library_strategy("s2_d_range_reversion")
    t0 = int(datetime(2025, 7, 1, 2, 0, tzinfo=timezone.utc).timestamp())
    c0 = Candle(t0, datetime.fromtimestamp(t0, tz=timezone.utc), Decimal("2650.00"), Decimal("2655.00"), Decimal("2649.00"), Decimal("2651.00"), 100, 0)
    c1 = Candle(t0 + 300, datetime.fromtimestamp(t0 + 300, tz=timezone.utc), Decimal("2652.00"), Decimal("2665.00"), Decimal("2651.50"), Decimal("2664.00"), 120, 0)

    # Only candle 0 present -> signal cannot fill on candle 0
    s0 = [Signal("s2_d_range_reversion", c0.epoch_sec, c0.timestamp_utc, "BUY", Decimal("2648.00"), "sig_t0")]
    assert simulate_trades(defn, [c0], s0, CostModel(spread_points=25)) == []

    # With candle 1 present -> fills at c1.open (2652.00) + spread (0.25) + slip (0.05) = 2652.30
    s01 = [s0[0], Signal("s2_d_range_reversion", c1.epoch_sec, c1.timestamp_utc, "HOLD", None, "hold")]
    trades = simulate_trades(defn, [c0, c1], s01, CostModel(spread_points=25))
    assert len(trades) == 1
    assert trades[0].signal_epoch_sec == c0.epoch_sec
    assert trades[0].entry_epoch_sec == c1.epoch_sec
    assert trades[0].entry_fill_price == Decimal("2652.30")


def test_htf_value_used_only_after_htf_candle_closes():
    """C2-3: An H1 value must not appear or change mid-hour before the H1 candle closes."""
    t0 = int(datetime(2025, 7, 1, 0, 0, tzinfo=timezone.utc).timestamp())
    # Build 3 full hours (36 M5 bars) with period=2 H1 EMA
    candles: list[Candle] = []
    for i in range(36):
        ep = t0 + i * 300
        px = Decimal("2600.00") + Decimal(i)
        candles.append(Candle(ep, datetime.fromtimestamp(ep, tz=timezone.utc), px, px + Decimal("1"), px - Decimal("1"), px, 100, 0))

    htf_ema, _ = causal_htf_ema_bias(candles, htf_seconds=3600, period=2)
    # Hours 0 and 1 (indices 0..23): fewer than 2 closed H1 bars -> must be None
    assert all(v is None for v in htf_ema[:24])
    # Hour 2 (indices 24..35): sees EMA of closed hours 0 & 1; must stay constant across all 12 M5 bars of hour 2
    assert htf_ema[24] is not None
    assert all(v == htf_ema[24] for v in htf_ema[24:36])


def test_buy_fills_at_ask_sell_at_bid_and_costs_have_adverse_sign():
    """C2-4: BUY fills at Ask (+spread+slip), SELL fills at Bid (-slip), and all costs reduce net_r."""
    defn = load_library_strategy("s2_d_range_reversion")
    cm = CostModel(spread_points=25, slippage_points_per_side=5, commission_usd_per_lot_rt=Decimal("7.00"))
    t0 = int(datetime(2025, 7, 1, 2, 0, tzinfo=timezone.utc).timestamp())
    candles = [
        Candle(t0, datetime.fromtimestamp(t0, tz=timezone.utc), Decimal("2650.00"), Decimal("2651.00"), Decimal("2649.00"), Decimal("2650.00"), 100, 0),
        Candle(t0 + 300, datetime.fromtimestamp(t0 + 300, tz=timezone.utc), Decimal("2650.00"), Decimal("2650.50"), Decimal("2649.50"), Decimal("2650.00"), 100, 0),
        # Calendar close at 06:55 (session end 07:00) forces flat exit at close=2650.00
        Candle(t0 + 600, datetime.fromtimestamp(t0 + 600, tz=timezone.utc), Decimal("2650.00"), Decimal("2650.20"), Decimal("2649.80"), Decimal("2650.00"), 100, 0),
    ]
    # BUY test
    buy_sigs = [
        Signal("s2_d_range_reversion", candles[0].epoch_sec, candles[0].timestamp_utc, "BUY", Decimal("2648.00"), "b"),
        Signal("s2_d_range_reversion", candles[1].epoch_sec, candles[1].timestamp_utc, "SELL", Decimal("2652.00"), "opp"),
        Signal("s2_d_range_reversion", candles[2].epoch_sec, candles[2].timestamp_utc, "HOLD", None, "h"),
    ]
    buy_tr = simulate_trades(defn, candles, buy_sigs, cm)[0]
    assert buy_tr.entry_fill_price == Decimal("2650.30")  # open 2650 + 0.25 spread + 0.05 slip
    assert buy_tr.exit_fill_price == Decimal("2649.95")   # close 2650 - 0.05 slip
    assert buy_tr.cost_r > Decimal("0")
    assert buy_tr.net_r < buy_tr.gross_r < Decimal("0")   # flat market loses spread+slippage+commission

    # SELL test
    sell_sigs = [
        Signal("s2_d_range_reversion", candles[0].epoch_sec, candles[0].timestamp_utc, "SELL", Decimal("2652.00"), "s"),
        Signal("s2_d_range_reversion", candles[1].epoch_sec, candles[1].timestamp_utc, "BUY", Decimal("2648.00"), "opp"),
        Signal("s2_d_range_reversion", candles[2].epoch_sec, candles[2].timestamp_utc, "HOLD", None, "h"),
    ]
    sell_tr = simulate_trades(defn, candles, sell_sigs, cm)[0]
    assert sell_tr.entry_fill_price == Decimal("2649.95")  # bid 2650 - 0.05 slip
    assert sell_tr.exit_fill_price == Decimal("2650.30")   # ask 2650 + 0.25 spread + 0.05 slip
    assert sell_tr.cost_r > Decimal("0")
    assert sell_tr.net_r < sell_tr.gross_r < Decimal("0")


def test_oos_blocked_by_partition_date_range_and_file_path_including_mode1():
    """C2-5: Any attempt to load OOS data raises PermissionError."""
    # By partition name
    with pytest.raises(PermissionError):
        load_partition_candles("out_of_sample", allow_oos=False)
    with pytest.raises(PermissionError):
        load_partition_candles("out_of_sample", is_mode1_user=True, allow_oos=True)

    # By date range overlapping OOS (>= 2026-08-01 UTC)
    with pytest.raises(PermissionError):
        load_date_range_candles(
            datetime(2026, 7, 15, 0, 0, tzinfo=timezone.utc),
            datetime(2026, 8, 5, 0, 0, tzinfo=timezone.utc),
            allow_oos=False,
        )
    with pytest.raises(PermissionError):
        load_date_range_candles(
            datetime(2026, 8, 1, 0, 0, tzinfo=timezone.utc),
            datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc),
            is_mode1_user=True,
            allow_oos=True,
        )

    # By file path containing out_of_sample
    with pytest.raises(PermissionError):
        load_partition_candles(
            "training",
            csv_path=Path(r"C:\xau-trading-data\s1_out_of_sample.csv"),
            allow_oos=False,
        )


def test_source_csv_sha256_matches_s1_value():
    """C2-7: Immutable source CSV hash equals the known S1 value."""
    assert DEFAULT_DATASET_PATH.is_file()
    assert sha256_file(DEFAULT_DATASET_PATH) == EXPECTED_DATASET_SHA256


def test_lookahead_mutation_on_real_training_partition_slice():
    """C2-6: Look-ahead causality check on a REAL slice of the Training partition."""
    real_slice = load_date_range_candles(
        datetime(2025, 7, 1, 0, 0, tzinfo=timezone.utc),
        datetime(2025, 7, 4, 0, 0, tzinfo=timezone.utc),
    )
    assert len(real_slice) >= 400
    t = 300
    mutated = list(real_slice)
    for j in range(t + 1, len(mutated)):
        c = mutated[j]
        mutated[j] = Candle(
            c.epoch_sec,
            c.timestamp_utc,
            c.open + Decimal("120.00"),
            c.high + Decimal("150.00"),
            c.low + Decimal("90.00"),
            c.close + Decimal("130.00"),
            c.tick_volume * 3,
            c.segment_id,
        )

    for sid in ("s2_a_trend_pullback", "s2_b_pullback_window", "s2_c_session_breakout", "s2_d_range_reversion"):
        defn = load_library_strategy(sid)
        assert evaluate_strategy_signals(defn, real_slice)[: t + 1] == evaluate_strategy_signals(defn, mutated)[: t + 1]

    assert compute_regime_series(real_slice)[: t + 1] == compute_regime_series(mutated)[: t + 1]
