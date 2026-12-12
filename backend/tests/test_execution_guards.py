from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from app.domains.execution.services.auto_trading_engine import (
    MAX_ENTRY_SPREAD_USD,
    _adx,
    _evaluate_fast_scalp_signal,
    _evaluate_intraday_signal,
    _is_gold_symbol,
    check_market_entry_guards,
)


def _bar(o: float, h: float, l: float, c: float) -> SimpleNamespace:
    return SimpleNamespace(
        open=Decimal(f"{o:.2f}"),
        high=Decimal(f"{h:.2f}"),
        low=Decimal(f"{l:.2f}"),
        close=Decimal(f"{c:.2f}"),
    )


def test_allows_normal_london_session_tight_spread() -> None:
    now = datetime(2026, 5, 12, 10, 30, tzinfo=timezone.utc)
    res = check_market_entry_guards(now, Decimal("3300.10"), Decimal("3300.28"))
    assert res is None


def test_blocks_rollover_hours_utc() -> None:
    for hour in (21, 22):
        now = datetime(2026, 5, 12, hour, 15, tzinfo=timezone.utc)
        res = check_market_entry_guards(now, Decimal("3300.10"), Decimal("3300.25"))
        assert res is not None
        assert "Rollover guard" in res


def test_blocks_asian_dead_hours_and_allows_london_ny_session() -> None:
    asian = datetime(2026, 5, 12, 3, 15, tzinfo=timezone.utc)
    res_asian = check_market_entry_guards(asian, Decimal("3300.10"), Decimal("3300.25"))
    assert res_asian is not None
    assert "Liquidity session guard" in res_asian

    london = datetime(2026, 5, 12, 7, 0, 1, tzinfo=timezone.utc)
    assert check_market_entry_guards(london, Decimal("3300.10"), Decimal("3300.25")) is None


def test_blocks_excessive_spread() -> None:
    now = datetime(2026, 5, 12, 14, 0, tzinfo=timezone.utc)
    wide_ask = Decimal("3300.00") + MAX_ENTRY_SPREAD_USD + Decimal("0.05")
    res = check_market_entry_guards(now, Decimal("3300.00"), wide_ask)
    assert res is not None
    assert "Spread guard" in res


def test_allows_exact_max_spread_boundary() -> None:
    now = datetime(2026, 5, 12, 14, 0, tzinfo=timezone.utc)
    exact_ask = Decimal("3300.00") + MAX_ENTRY_SPREAD_USD
    res = check_market_entry_guards(now, Decimal("3300.00"), exact_ask)
    assert res is None


def test_blocks_inverted_or_zero_quote() -> None:
    now = datetime(2026, 5, 12, 14, 0, tzinfo=timezone.utc)
    assert check_market_entry_guards(now, Decimal("3300.50"), Decimal("3300.10")) is not None
    assert check_market_entry_guards(now, Decimal("0"), Decimal("3300.10")) is not None


def test_gold_symbol_detection_covers_xauusd_and_gold_variants() -> None:
    for sym in ("XAUUSD", "XAUUSD.s", "XAUUSDm", "GOLD", "GOLD.s", "GOLDm"):
        assert _is_gold_symbol(sym) is True
    for non_gold in ("EURUSD", "BTCUSD", "", "XAGUSD"):
        assert _is_gold_symbol(non_gold) is False


def test_adx_distinguishes_strong_trend_from_flat_chop() -> None:
    trend = [_bar(3000 + i * 2.0, 3002 + i * 2.0, 2999 + i * 2.0, 3001.5 + i * 2.0) for i in range(40)]
    chop = [
        _bar(3000 + (0.5 if i % 2 == 0 else -0.5), 3001.2, 2998.8, 3000 + (-0.5 if i % 2 == 0 else 0.5))
        for i in range(40)
    ]
    adx_trend = _adx(trend, 14)
    adx_chop = _adx(chop, 14)
    assert adx_trend is not None and adx_trend > Decimal("30")
    assert adx_chop is not None and adx_chop < Decimal("15")


def test_three_tf_signal_generates_buy_on_aligned_uptrend_and_holds_on_h1_disagreement() -> None:
    m15_up = [_bar(3000 + i * 1.5, 3002.5 + i * 1.5, 2999 + i * 1.5, 3001.2 + i * 1.5) for i in range(40)]
    m5_up = [_bar(3040 + i * 0.2, 3042 + i * 0.2, 3039 + i * 0.2, 3040.8 + i * 0.2) for i in range(35)]
    h1_up = [_bar(2900 + i * 2.0, 2903 + i * 2.0, 2899 + i * 2.0, 2901.5 + i * 2.0) for i in range(60)]
    h1_dn = [_bar(3200 - i * 2.0, 3201 - i * 2.0, 3197 - i * 2.0, 3198.5 - i * 2.0) for i in range(60)]

    sig_buy = _evaluate_intraday_signal(
        m5_up, m15_up, Decimal("3047.50"), Decimal("3047.70"), Decimal("0.01"), candles_h1=h1_up
    )
    assert sig_buy["action"] == "BUY"
    assert sig_buy["stop_loss"] < sig_buy["entry_price"] < sig_buy["take_profit"]

    sig_blocked = _evaluate_intraday_signal(
        m5_up, m15_up, Decimal("3047.50"), Decimal("3047.70"), Decimal("0.01"), candles_h1=h1_dn
    )
    assert sig_blocked["action"] == "HOLD"


def test_fast_scalp_signal_triggers_quick_3usd_tp_and_blocks_wide_spread_and_exhaustion() -> None:
    # Healthy uptrend with realistic pullbacks (RSI ~ 55-60 zone)
    m5_up = []
    px = 3000.0
    for i in range(30):
        step = 0.55 if i % 2 == 0 else -0.40
        m5_up.append(_bar(px, px + 1.0, px - 0.8, px + step))
        px += step
    m1_up = []
    px1 = 3010.0
    for i in range(25):
        step = 0.35 if i % 2 == 0 else -0.25
        m1_up.append(_bar(px1, px1 + 0.6, px1 - 0.4, px1 + step))
        px1 += step
    # Ensure final M1 bar is bullish
    m1_up.append(_bar(px1, px1 + 0.5, px1 - 0.2, px1 + 0.25))

    last_c = m1_up[-1].close
    sig = _evaluate_fast_scalp_signal(
        m1_up, m5_up, last_c - Decimal("0.10"), last_c + Decimal("0.10"), Decimal("0.01")
    )
    assert sig["action"] == "BUY"
    sl_dist = sig["entry_price"] - sig["stop_loss"]
    tp_dist = sig["take_profit"] - sig["entry_price"]
    assert Decimal("1.50") <= sl_dist <= Decimal("1.80")
    assert tp_dist == sl_dist * Decimal("2.0")

    # Vertical spike candle (body > 1.8x ATR) must be blocked so we never buy the top of a spike
    m1_spike = list(m1_up[:-1]) + [_bar(px1, px1 + 3.0, px1 - 0.1, px1 + 2.8)]
    sig_spike = _evaluate_fast_scalp_signal(
        m1_spike, m5_up, m1_spike[-1].close - Decimal("0.10"), m1_spike[-1].close + Decimal("0.10"), Decimal("0.01")
    )
    assert sig_spike["action"] == "HOLD"
    assert "spike guard" in sig_spike["reason"].lower()

    # Wide spread ($0.50 > $0.35 fast-scalp cap) must HOLD
    sig_wide = _evaluate_fast_scalp_signal(
        m1_up, m5_up, last_c - Decimal("0.25"), last_c + Decimal("0.25"), Decimal("0.01")
    )
    assert sig_wide["action"] == "HOLD"
    assert "spread guard" in sig_wide["reason"].lower()

    # Straight-down oversold crash (RSI -> 0) must be blocked by oversold bottom filter
    m5_dn = [_bar(3050 - i * 0.8, 3050.5 - i * 0.8, 3048.5 - i * 0.8, 3049.2 - i * 0.8) for i in range(30)]
    m1_dn = [_bar(3025 - i * 0.2, 3025.2 - i * 0.2, 3024.4 - i * 0.2, 3024.7 - i * 0.2) for i in range(25)]
    sig_oversold = _evaluate_fast_scalp_signal(m1_dn, m5_dn, Decimal("3020.00"), Decimal("3020.20"), Decimal("0.01"))
    assert sig_oversold["action"] == "HOLD"
    assert "oversold" in sig_oversold["reason"].lower()


def test_live_market_reader_blocks_buy_on_dumping_tick_flow_and_upper_wick_and_resistance() -> None:
    m5_up = []
    px = 3000.0
    for i in range(30):
        step = 0.55 if i % 2 == 0 else -0.40
        m5_up.append(_bar(px, px + 1.0, px - 0.8, px + step))
        px += step
    m1_up = []
    px1 = 3010.0
    for i in range(25):
        step = 0.35 if i % 2 == 0 else -0.25
        m1_up.append(_bar(px1, px1 + 0.6, px1 - 0.4, px1 + step))
        px1 += step
    m1_up.append(_bar(px1, px1 + 0.5, px1 - 0.2, px1 + 0.25))

    # 1. Live ticks actively dumping (-$0.50) must block BUY even though M1 closed green
    lc = float(m1_up[-1].close)
    dumping_quotes = [
        SimpleNamespace(bid=Decimal(f"{lc + 0.4 - i * 0.08:.2f}"), ask=Decimal(f"{lc + 0.6 - i * 0.08:.2f}"))
        for i in range(8)
    ]
    sig_flow = _evaluate_fast_scalp_signal(
        m1_up, m5_up, m1_up[-1].close - Decimal("0.10"), m1_up[-1].close + Decimal("0.10"), Decimal("0.01"), recent_quotes=dumping_quotes
    )
    assert sig_flow["action"] == "HOLD"
    assert "order-flow" in sig_flow["reason"].lower()

    # 2. Huge upper rejection wick (>55% of range) on latest M1 candle must block BUY
    m1_wick = list(m1_up[:-1]) + [_bar(px1, px1 + 1.1, px1 - 0.05, px1 + 0.25)]
    sig_wick = _evaluate_fast_scalp_signal(
        m1_wick, m5_up, m1_wick[-1].close - Decimal("0.10"), m1_wick[-1].close + Decimal("0.10"), Decimal("0.01")
    )
    assert sig_wick["action"] == "HOLD"
    assert "wick" in sig_wick["reason"].lower()
