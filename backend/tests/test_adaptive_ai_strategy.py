from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from app.domains.execution.services.auto_trading_engine import evaluate_session_signal


def _make_candle(ts: datetime, o: float, h: float, l: float, c: float, vol: float = 100.0):
    return SimpleNamespace(
        id=int(ts.timestamp()),
        timestamp=ts,
        open=Decimal(f"{o:.2f}"),
        high=Decimal(f"{h:.2f}"),
        low=Decimal(f"{l:.2f}"),
        close=Decimal(f"{c:.2f}"),
        volume=Decimal(f"{vol:.2f}"),
    )


def _make_trend_candles(
    now: datetime,
    step_minutes: int,
    count: int,
    start_price: float,
    step_delta: float,
    wick: float = 0.6,
    vol: float = 100.0,
):
    candles = []
    p = start_price
    for i in range(count):
        ts = now - timedelta(minutes=step_minutes * (count - i))
        o = p
        c = p + step_delta
        h = max(o, c) + wick
        l = min(o, c) - wick
        candles.append(_make_candle(ts, o, h, l, c, vol=vol))
        p = c
    return candles


def _make_quotes(now: datetime, bid: float, ask: float, delta: float = 0.05):
    return [
        SimpleNamespace(
            timestamp=now - timedelta(seconds=3),
            bid=Decimal(f"{bid - delta:.2f}"),
            ask=Decimal(f"{ask - delta:.2f}"),
        ),
        SimpleNamespace(
            timestamp=now - timedelta(seconds=1),
            bid=Decimal(f"{bid:.2f}"),
            ask=Decimal(f"{ask:.2f}"),
        ),
    ]


def test_adaptive_ai_fails_closed_when_candles_missing():
    now = datetime(2026, 12, 11, 11, 30, tzinfo=timezone.utc)
    res = evaluate_session_signal(
        strategy_mode="adaptive_ai",
        inputs={
            "recent_quotes": _make_quotes(now, 3730.0, 3730.15),
            "m1": [],
            "m5": [],
            "m15": [],
            "h1": [],
            "h4": [],
        },
        now_utc=now,
        tick_size=Decimal("0.01"),
    )
    assert res["action"] == "UNAVAILABLE"
    assert res["regime"] == "DATA_UNAVAILABLE"


def test_adaptive_ai_plan_a_anti_chase_then_pullback_buy():
    now = datetime(2026, 12, 11, 11, 30, tzinfo=timezone.utc)
    # H4 bullish, H1 bearish (HTF conflict — trend_3tf would sit idle)
    h4 = _make_trend_candles(now, 240, 60, 3650.0, 1.5, wick=4.0)
    h1 = _make_trend_candles(now, 60, 60, 3780.0, -0.8, wick=2.0)
    # Strong intraday bull trend on M15 & M5
    m15 = _make_trend_candles(now, 15, 35, 3690.0, 1.2, wick=1.2)
    m5 = _make_trend_candles(now, 5, 35, 3700.0, 0.9, wick=1.0)
    m1 = _make_trend_candles(now, 1, 30, 3726.0, 0.12, wick=0.4)

    # Case 1: Price stretched near hi20 -> Plan A must HOLD (anti-chase)
    res_chase = evaluate_session_signal(
        strategy_mode="adaptive_ai",
        inputs={
            "recent_quotes": _make_quotes(now, 3732.00, 3732.15),
            "m1": m1,
            "m5": m5,
            "m15": m15,
            "h1": h1,
            "h4": h4,
        },
        now_utc=now,
        tick_size=Decimal("0.01"),
    )
    assert res_chase["action"] == "HOLD"
    assert res_chase["regime"] == "INTRADAY_TREND_PULLBACK"
    assert res_chase["selected_strategy"] == "pullback_value"

    # Case 2: Controlled 3-bar M5 pullback into M5 EMA9 / M5 EMA21 value zone (< 1.35x ATR) + bullish M1 bounce
    m5_pb = _make_trend_candles(now, 5, 32, 3700.0, 0.9, wick=1.5)
    last_p = float(m5_pb[-1].close)  # ~3728.8
    m5_pb.append(_make_candle(now - timedelta(minutes=15), last_p, last_p + 0.5, last_p - 1.8, last_p - 1.5))
    m5_pb.append(_make_candle(now - timedelta(minutes=10), last_p - 1.5, last_p - 1.0, last_p - 3.2, last_p - 2.8))
    m5_pb.append(_make_candle(now - timedelta(minutes=5), last_p - 2.8, last_p - 2.2, last_p - 4.2, last_p - 3.6))
    pb_px = last_p - 3.6  # ~3725.2 (inside M5 EMA9..EMA21 value zone)

    m1_pb = _make_trend_candles(now, 1, 29, pb_px - 0.2, 0.005, wick=0.35)
    m1_pb.append(_make_candle(now - timedelta(minutes=1), pb_px - 0.25, pb_px + 0.35, pb_px - 0.45, pb_px + 0.25))

    res_buy = evaluate_session_signal(
        strategy_mode="adaptive_ai",
        inputs={
            "recent_quotes": _make_quotes(now, pb_px + 0.20, pb_px + 0.35),
            "m1": m1_pb,
            "m5": m5_pb,
            "m15": m15,
            "h1": h1,
            "h4": h4,
        },
        now_utc=now,
        tick_size=Decimal("0.01"),
    )
    assert res_buy["action"] == "BUY"
    assert res_buy["regime"] == "INTRADAY_TREND_PULLBACK"
    assert res_buy["selected_strategy"] == "pullback_value"
    assert res_buy["stop_loss"] < res_buy["entry_price"] < res_buy["take_profit"]


def test_adaptive_ai_plan_b_breakout_expansion():
    now = datetime(2026, 12, 11, 11, 30, tzinfo=timezone.utc)
    h4 = _make_trend_candles(now, 240, 60, 3650.0, 1.5, wick=4.0)
    h1 = _make_trend_candles(now, 60, 60, 3780.0, -0.8, wick=2.0)
    m15 = _make_trend_candles(now, 15, 35, 3700.0, 0.8, wick=1.2)
    # 14-bar uptrend followed by 20-bar tight consolidation box, then clean M5 breakout above box
    m5 = _make_trend_candles(now, 5, 14, 3710.0, 0.8, wick=1.0, vol=100.0)
    base = float(m5[-1].close)
    for i in range(20):
        ts = now - timedelta(minutes=5 * (21 - i))
        osc = 0.4 if i % 2 == 0 else -0.4
        m5.append(_make_candle(ts, base + osc - 0.2, base + 1.0, base - 1.0, base + osc + 0.2, vol=100.0))
    prev_hi = float(max(c.high for c in m5[-20:]))
    m5.append(_make_candle(now - timedelta(minutes=5), prev_hi - 0.3, prev_hi + 1.4, prev_hi - 0.5, prev_hi + 1.1, vol=160.0))
    m1 = _make_trend_candles(now, 1, 30, prev_hi - 0.5, 0.05, wick=0.3)

    res = evaluate_session_signal(
        strategy_mode="adaptive_ai",
        inputs={
            "recent_quotes": _make_quotes(now, prev_hi + 0.9, prev_hi + 1.05),
            "m1": m1,
            "m5": m5,
            "m15": m15,
            "h1": h1,
            "h4": h4,
        },
        now_utc=now,
        tick_size=Decimal("0.01"),
    )
    assert res["action"] == "BUY"
    assert res["regime"] == "BREAKOUT_EXPANSION"
    assert res["selected_strategy"] == "breakout_retest"
    assert res["stop_loss"] < res["entry_price"] < res["take_profit"]


def test_adaptive_ai_s3e_h4_donchian_macro_breakout():
    now = datetime(2026, 12, 11, 11, 30, tzinfo=timezone.utc)
    # H4 bullish uptrend with a fresh Donchian(20) breakout on the last completed H4 bar
    h4 = _make_trend_candles(now, 240, 59, 3650.0, 1.0, wick=2.0)
    prev_h4_hi = float(max(c.high for c in h4[-20:]))
    h4.append(_make_candle(now - timedelta(hours=4), prev_h4_hi - 1.0, prev_h4_hi + 4.0, prev_h4_hi - 1.5, prev_h4_hi + 3.0))
    h1 = _make_trend_candles(now, 60, 60, 3680.0, 0.5, wick=1.5)
    m15 = _make_trend_candles(now, 15, 35, prev_h4_hi - 5.0, 0.2, wick=0.8)
    m5 = _make_trend_candles(now, 5, 35, prev_h4_hi - 2.0, 0.12, wick=0.6)
    m1 = _make_trend_candles(now, 1, 30, prev_h4_hi + 1.5, 0.05, wick=0.25)

    res = evaluate_session_signal(
        strategy_mode="adaptive_ai",
        inputs={
            "recent_quotes": _make_quotes(now, prev_h4_hi + 2.8, prev_h4_hi + 2.95),
            "m1": m1,
            "m5": m5,
            "m15": m15,
            "h1": h1,
            "h4": h4,
        },
        now_utc=now,
        tick_size=Decimal("0.01"),
    )
    assert res["action"] == "BUY"
    assert res["regime"] == "H4_MACRO_BREAKOUT"
    assert res["selected_strategy"] == "s3e_h4_donchian"
    assert res["stop_loss"] < res["entry_price"] < res["take_profit"]


def test_falling_knife_guard_blocks_buy_when_forming_m5_dumps():
    now = datetime(2026, 12, 11, 12, 4, tzinfo=timezone.utc)
    # H4 and H1 both bullish, last completed M5 closed green at ~3737.10
    h4 = _make_trend_candles(now, 240, 60, 3650.0, 1.5, wick=3.0)
    h1 = _make_trend_candles(now, 60, 60, 3680.0, 1.0, wick=2.0)
    m15 = _make_trend_candles(now, 15, 35, 3700.0, 1.0, wick=1.5)
    m5 = _make_trend_candles(now, 5, 35, 3728.0, 0.25, wick=1.8)  # last close ~3736.75, within 1.5x ATR of EMA21
    m1 = _make_trend_candles(now, 1, 30, 3736.7, -0.10, wick=0.4)  # gradual 4m dump down to ~3733.7

    # Live price has ALREADY dumped -$3.00 below last completed M5 close -> MUST NOT BUY!
    res = evaluate_session_signal(
        strategy_mode="trend_3tf",
        inputs={
            "recent_quotes": _make_quotes(now, 3733.50, 3733.65, delta=-0.02),
            "m1": m1,
            "m5": m5,
            "m15": m15,
            "h1": h1,
            "h4": h4,
        },
        now_utc=now,
        tick_size=Decimal("0.01"),
    )
    assert res["action"] == "HOLD"
    assert "Falling-knife guard" in res["reason"]


def test_breakout_retest_blocks_counter_htf_sell_trap():
    now = datetime(2026, 12, 11, 12, 30, tzinfo=timezone.utc)
    # H4, H1, and M15 are ALL strongly bullish -> must NOT sell a counter-trend M5 dip!
    h4 = _make_trend_candles(now, 240, 60, 3650.0, 1.5, wick=3.0)
    h1 = _make_trend_candles(now, 60, 60, 3680.0, 1.0, wick=2.0)
    m15 = _make_trend_candles(now, 15, 35, 3700.0, 0.9, wick=1.2)
    m5 = _make_trend_candles(now, 5, 34, 3726.0, 0.15, wick=0.8, vol=100.0)
    prev_lo = float(min(c.low for c in m5[-20:]))
    m5.append(_make_candle(now - timedelta(minutes=5), prev_lo + 0.5, prev_lo + 0.6, prev_lo - 1.2, prev_lo - 0.9, vol=150.0))
    m1 = _make_trend_candles(now, 1, 30, prev_lo + 1.0, -0.08, wick=0.25)

    res = evaluate_session_signal(
        strategy_mode="adaptive_ai",
        inputs={
            "recent_quotes": _make_quotes(now, prev_lo - 0.95, prev_lo - 0.80, delta=-0.05),
            "m1": m1,
            "m5": m5,
            "m15": m15,
            "h1": h1,
            "h4": h4,
        },
        now_utc=now,
        tick_size=Decimal("0.01"),
    )
    assert res["action"] != "SELL"



