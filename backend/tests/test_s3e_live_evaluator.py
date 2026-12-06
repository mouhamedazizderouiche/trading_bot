"""Unit tests for Stage S3-E live read-only strategy evaluator."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.domains.strategy.services.s3e_live_evaluator import (
    SimpleBar,
    evaluate_s3e_from_bars,
)


def _make_bars(count: int, start_price: float, step: float, hours: int) -> list[SimpleBar]:
    t0 = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    bars: list[SimpleBar] = []
    price = start_price
    for i in range(count):
        o = price
        c = price + step
        h = max(o, c) + 4.0
        l = min(o, c) - 4.0
        bars.append(SimpleBar(timestamp=t0 + timedelta(hours=i * hours), o=o, h=h, l=l, c=c))
        price = c
    return bars


def test_s3e_returns_buy_trigger_on_uptrend_breakout():
    d1 = _make_bars(30, start_price=2600.0, step=5.0, hours=24)
    h4 = _make_bars(60, start_price=2600.0, step=2.0, hours=4)
    # Final H4 bar breaks out sharply above prior 20-bar high
    last = h4[-1]
    h4[-1] = SimpleBar(
        timestamp=last.timestamp,
        o=last.o,
        h=last.h + 25.0,
        l=last.l,
        c=last.h + 22.0,
    )
    res = evaluate_s3e_from_bars(h4, d1)
    assert res["signal"] == "BUY_TRIGGER"
    assert res["ai_approved"] is True
    assert res["metrics"]["d1_trend_bullish"] is True
    assert res["metrics"]["suggested_stop_loss"] < res["metrics"]["h4_close"]
    assert res["research_benchmark"]["profit_factor"] == 1.73


def test_s3e_stays_in_cash_during_d1_downtrend():
    d1 = _make_bars(30, start_price=2800.0, step=-6.0, hours=24)
    h4 = _make_bars(60, start_price=2800.0, step=-1.5, hours=4)
    res = evaluate_s3e_from_bars(h4, d1)
    assert res["signal"] == "CASH_DOWNTREND"
    assert res["metrics"]["d1_trend_bullish"] is False


def test_s3e_handles_insufficient_bars_gracefully():
    res = evaluate_s3e_from_bars([], [])
    assert res["signal"] == "INSUFFICIENT_DATA"
    assert res["ai_approved"] is False
