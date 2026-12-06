"""Unit tests for Stage S3-A (UTC Asian-Compression London/NY H1 Breakout)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from research.strategy_s3.s3a_asian_breakout import H1Bar, compute_causal_indicators, simulate_s3a


def _make_synthetic_days(num_days: int = 22) -> list[H1Bar]:
    """Generate clean UTC H1 bars with compressed Asia (00..06) and London breakout at 08:00 UTC."""
    bars: list[H1Bar] = []
    start = datetime(2024, 1, 2, 0, 0, tzinfo=timezone.utc)
    price = 2000.0
    for d in range(num_days):
        day_start = start + timedelta(days=d)
        # First 18 days: larger daily range (~20 pts) so D1 ATR ~ 20
        # Last 4 days: tight Asian range (~6 pts = 0.30 * ATR_D1), then strong London breakout up
        is_breakout_day = d >= 18
        for h in range(22):
            ts = day_start + timedelta(hours=h)
            if not is_breakout_day:
                o = price
                c = price + (1.0 if h < 12 else -0.5)
                hi = max(o, c) + 2.0
                lo = min(o, c) - 2.0
                price = c
            else:
                if h <= 6:
                    # Tight Asian box around price..price+4
                    o = price + (0.2 if h % 2 == 0 else -0.2)
                    c = price + (0.4 if h % 2 == 0 else 0.0)
                    hi = price + 2.0
                    lo = price - 2.0
                elif h == 7:
                    # Breakout bar closing cleanly above Asian high (price + 2.0) and EMA50
                    o = price + 1.0
                    c = price + 5.0
                    hi = price + 5.5
                    lo = price + 0.5
                elif h == 8:
                    # Next bar fills at open (price + 5.0) and rallies to TP
                    o = price + 5.0
                    c = price + 18.0
                    hi = price + 20.0
                    lo = price + 4.8
                else:
                    o = price + 18.0
                    c = price + 18.0
                    hi = price + 18.5
                    lo = price + 17.5
            bars.append(H1Bar(epoch=int(ts.timestamp()), ts=ts, o=o, h=hi, l=lo, c=c))
    return bars


def test_causal_d1_atr_has_zero_lookahead():
    bars = _make_synthetic_days(20)
    _, _, prior_d1_atr = compute_causal_indicators(bars)
    # First 14 days must not have prior_d1_atr; day 15+ has ATR from days 0..13 only
    first_day = (2024, 1, 2)
    assert first_day not in prior_d1_atr
    assert (2024, 1, 17) in prior_d1_atr


def test_s3a_triggers_and_closes_intraday_with_zero_overnight_hold():
    bars = _make_synthetic_days(22)
    start_ep = int(datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
    trades = simulate_s3a(bars, start_epoch=start_ep, spread_mult=1.0)
    assert len(trades) >= 1
    for t in trades:
        entry_dt = datetime.fromtimestamp(t.entry_epoch, tz=timezone.utc)
        exit_dt = datetime.fromtimestamp(t.exit_epoch, tz=timezone.utc)
        assert entry_dt.date() == exit_dt.date()
        assert t.exit_reason in ("tp", "sl", "sl_gap", "eod_flat")
