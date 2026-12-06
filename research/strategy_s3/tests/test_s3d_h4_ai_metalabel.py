"""Unit tests for Stage S3-D (H4/D1 Breakout + Purged Walk-Forward AI Meta-Labeler)."""

from __future__ import annotations

from datetime import datetime, timezone

from research.strategy_s3.s3d_h4_ai_metalabel import (
    CandidateTrade,
    apply_purged_walkforward_meta_labeler,
    count_rollover_nights,
)


def test_wednesday_triple_swap_rollover_counting():
    # Wed 2024-06-05 12:00 UTC -> Thu 2024-06-06 12:00 UTC crosses Wed 21:00 UTC (3 nights)
    e1 = int(datetime(2024, 6, 5, 12, 0, tzinfo=timezone.utc).timestamp())
    e2 = int(datetime(2024, 6, 6, 12, 0, tzinfo=timezone.utc).timestamp())
    assert count_rollover_nights(e1, e2) == 3

    # Mon 2024-06-03 12:00 UTC -> Tue 2024-06-04 12:00 UTC crosses Mon 21:00 UTC (1 night)
    m1 = int(datetime(2024, 6, 3, 12, 0, tzinfo=timezone.utc).timestamp())
    m2 = int(datetime(2024, 6, 4, 12, 0, tzinfo=timezone.utc).timestamp())
    assert count_rollover_nights(m1, m2) == 1


def test_purged_walkforward_separates_separable_features_without_leakage():
    trades: list[CandidateTrade] = []
    tid = 1
    for yr in (2007, 2008, 2009):
        for k in range(20):
            good = k % 2 == 0
            ep = int(datetime(yr, 2 + (k % 9), 5, 8, 0, tzinfo=timezone.utc).timestamp())
            trades.append(
                CandidateTrade(
                    trade_id=tid,
                    side="BUY",
                    entry_epoch=ep,
                    exit_epoch=ep + 14400,
                    entry_year=yr,
                    entry_month=2 + (k % 9),
                    bars_held=1,
                    entry_fill=2000.0,
                    exit_fill=2010.0 if good else 1990.0,
                    initial_risk=10.0,
                    gross_r=1.0 if good else -1.0,
                    comm_r=0.01,
                    swap_r=0.0,
                    net_r=0.99 if good else -1.01,
                    exit_reason="sl_trail",
                    features=(2.0 if good else -2.0, 1.0, 1.0 if good else -1.0, 0.5, 0.8, 1.0),
                )
            )
            tid += 1

    unfiltered, selected = apply_purged_walkforward_meta_labeler(trades, oos_start_year=2009)
    assert len(unfiltered) == 20
    assert len(selected) == 10
    assert all(t.net_r > 0 for t in selected)
