"""Unit & integration tests for P1 USD High-Impact Macro News Blackout Guard."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from app.domains.execution.services import auto_trading_engine as eng
from app.domains.execution.services.news_blackout_guard import (
    MacroNewsEvent,
    check_news_blackout,
    load_high_impact_usd_events,
)


def _sample_events() -> list[MacroNewsEvent]:
    return [
        MacroNewsEvent(
            event_id="cpi-1",
            title="US CPI (YoY / MoM)",
            currency="USD",
            impact="HIGH",
            timestamp_utc=datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc),
        ),
        MacroNewsEvent(
            event_id="fomc-1",
            title="FOMC Rate Decision",
            currency="USD",
            impact="HIGH",
            timestamp_utc=datetime(2026, 12, 16, 19, 0, tzinfo=timezone.utc),
        ),
    ]


def test_p1_loads_bundled_high_impact_usd_calendar() -> None:
    events = load_high_impact_usd_events()
    assert len(events) >= 5
    assert all(e.currency == "USD" and e.impact == "HIGH" and e.timestamp_utc.tzinfo is not None for e in events)


def test_p1_blocks_inside_before_and_after_window() -> None:
    evs = _sample_events()
    # 15 min before CPI -> blocked
    st_before = check_news_blackout(
        datetime(2026, 12, 15, 13, 15, tzinfo=timezone.utc), events=evs, before_minutes=20, after_minutes=20
    )
    assert st_before.is_blocked is True
    assert st_before.active_event is not None and "CPI" in st_before.active_event.title
    assert "Blackout active" in (st_before.reason or "")

    # 15 min after CPI -> blocked
    st_after = check_news_blackout(
        datetime(2026, 12, 15, 13, 45, tzinfo=timezone.utc), events=evs, before_minutes=20, after_minutes=20
    )
    assert st_after.is_blocked is True


def test_p1_allows_outside_window_and_surfaces_next_event() -> None:
    evs = _sample_events()
    # 30 min before CPI -> clear, and next_event points to CPI
    st_clear = check_news_blackout(
        datetime(2026, 12, 15, 13, 0, tzinfo=timezone.utc), events=evs, before_minutes=20, after_minutes=20
    )
    assert st_clear.is_blocked is False
    assert st_clear.next_event is not None
    assert st_clear.next_event.event_id == "cpi-1"

    # 30 min after CPI -> clear, and next_event advances to FOMC
    st_post = check_news_blackout(
        datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc), events=evs, before_minutes=20, after_minutes=20
    )
    assert st_post.is_blocked is False
    assert st_post.next_event is not None
    assert st_post.next_event.event_id == "fomc-1"


def test_p1_canonical_evaluator_holds_during_scheduled_usd_news_blackout() -> None:
    # 2026-12-15 13:20 UTC is 10 minutes before bundled US CPI (13:30 UTC) during active NY/London hours
    news_now = datetime(2026, 12, 15, 13, 20, tzinfo=timezone.utc)
    inputs = {
        "recent_quotes": [
            SimpleNamespace(
                instrument="XAUUSD",
                bid=Decimal("3650.00"),
                ask=Decimal("3650.20"),
                timestamp=news_now - timedelta(seconds=2),
            )
        ],
        "m1": [],
        "m5": [],
        "m15": [],
        "h1": [],
        "h4": [],
    }
    res = eng.evaluate_session_signal(
        strategy_mode="trend_3tf", inputs=inputs, now_utc=news_now, tick_size=Decimal("0.01")
    )
    assert res["action"] == "HOLD"
    assert "news blackout" in res["reason"].lower()
