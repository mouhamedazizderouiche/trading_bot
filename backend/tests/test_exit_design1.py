"""Unit tests for Exit Design 1 (Net-BE at +1R, 60m time stop, 20:45 UTC pre-rollover flat)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domains.execution.services.auto_trading_engine import evaluate_exit_design1


def _pos(
    *,
    side: str = "BUY",
    open_px: str = "3650.00",
    curr_px: str = "3651.00",
    sl: str = "3647.00",
    opened_at: datetime | None = None,
) -> dict:
    return {
        "ticket": 123456,
        "symbol": "XAUUSD",
        "side": side,
        "price_open": open_px,
        "price_current": curr_px,
        "sl": sl,
        "tp": "3656.60" if side == "BUY" else "3643.40",
        "time_utc": (opened_at or datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)).isoformat(),
    }


def test_design1_holds_below_1r_and_under_60m() -> None:
    now = datetime(2026, 12, 11, 10, 25, tzinfo=timezone.utc)
    p = _pos(side="BUY", open_px="3650.00", curr_px="3652.00", sl="3647.00")  # +$2.00 < $3.00 1R
    res = evaluate_exit_design1(
        pos=p, now_utc=now, tick_size=Decimal("0.01"), initial_stop_dist=Decimal("3.00"), live_spread=Decimal("0.20")
    )
    assert res["action"] == "HOLD"


def test_design1_moves_to_net_breakeven_at_1r_net_covering_spread_and_commission() -> None:
    now = datetime(2026, 12, 11, 10, 25, tzinfo=timezone.utc)
    # 1R = 3.00, spread = 0.20, comm = 0.07 -> rt_cost = 0.27 -> triggers at >= +3.27
    p = _pos(side="BUY", open_px="3650.00", curr_px="3653.40", sl="3647.00")
    res = evaluate_exit_design1(
        pos=p, now_utc=now, tick_size=Decimal("0.01"), initial_stop_dist=Decimal("3.00"), live_spread=Decimal("0.20")
    )
    assert res["action"] == "MODIFY_SL"
    assert res["new_sl"] == Decimal("3650.27")


def test_design1_sell_net_breakeven_moves_sl_below_open_by_rt_cost() -> None:
    now = datetime(2026, 12, 11, 10, 25, tzinfo=timezone.utc)
    p = _pos(side="SELL", open_px="3650.00", curr_px="3646.50", sl="3653.00")
    res = evaluate_exit_design1(
        pos=p, now_utc=now, tick_size=Decimal("0.01"), initial_stop_dist=Decimal("3.00"), live_spread=Decimal("0.20")
    )
    assert res["action"] == "MODIFY_SL"
    assert res["new_sl"] == Decimal("3649.73")


def test_design1_time_stop_closes_stagnant_trade_after_60_minutes() -> None:
    opened = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    now = opened + timedelta(minutes=62)
    p = _pos(side="BUY", open_px="3650.00", curr_px="3650.50", sl="3647.00", opened_at=opened)
    res = evaluate_exit_design1(
        pos=p, now_utc=now, tick_size=Decimal("0.01"), initial_stop_dist=Decimal("3.00"), live_spread=Decimal("0.20")
    )
    assert res["action"] == "CLOSE"
    assert "time stop" in res["reason"].lower()


def test_design1_pre_rollover_flat_closes_at_2045_utc() -> None:
    opened = datetime(2026, 12, 11, 20, 20, tzinfo=timezone.utc)
    now = datetime(2026, 12, 11, 20, 45, tzinfo=timezone.utc)
    p = _pos(side="BUY", open_px="3650.00", curr_px="3651.20", sl="3647.00", opened_at=opened)
    res = evaluate_exit_design1(
        pos=p, now_utc=now, tick_size=Decimal("0.01"), initial_stop_dist=Decimal("3.00"), live_spread=Decimal("0.20")
    )
    assert res["action"] == "CLOSE"
    assert "pre-rollover" in res["reason"].lower()
