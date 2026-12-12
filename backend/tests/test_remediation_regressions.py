"""Section E regression tests for Entry & Exit Intelligence Remediation."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from app.domains.execution.services import auto_trading_engine as eng


def _bar(o: float, h: float, l: float, c: float) -> SimpleNamespace:
    return SimpleNamespace(
        open=Decimal(f"{o:.2f}"),
        high=Decimal(f"{h:.2f}"),
        low=Decimal(f"{l:.2f}"),
        close=Decimal(f"{c:.2f}"),
    )


def _quote(bid: float, ask: float) -> SimpleNamespace:
    return SimpleNamespace(bid=Decimal(f"{bid:.2f}"), ask=Decimal(f"{ask:.2f}"))


def _trend_bars(start: float, step: float, count: int, wiggle: float = 0.2) -> list[SimpleNamespace]:
    bars = []
    px = start
    for i in range(count):
        delta = step if i % 2 == 0 else -step * 0.45
        o = px
        c = px + delta
        h = max(o, c) + wiggle
        l = min(o, c) - wiggle
        bars.append(_bar(o, h, l, c))
        px = c
    # Ensure final bar moves in `step` direction
    o = px
    c = px + step
    bars.append(_bar(o, max(o, c) + wiggle, min(o, c) - wiggle, c))
    return bars


# E1. M1 opposing H4/H1 direction must NEVER generate or reverse directional bias
def test_regression_m1_opposing_h4_h1_is_blocked() -> None:
    h4_dn = _trend_bars(3700.0, -3.0, 60, wiggle=0.8)
    h1_dn = _trend_bars(3660.0, -1.5, 60, wiggle=0.5)
    m15_up = _trend_bars(3600.0, 1.2, 40, wiggle=0.4)
    m5_up = _trend_bars(3620.0, 0.4, 35, wiggle=0.2)
    m1_up = _trend_bars(3630.0, 0.25, 25, wiggle=0.1)

    sig = eng._evaluate_intraday_signal(
        m5_up,
        m15_up,
        Decimal("3635.00"),
        Decimal("3635.20"),
        Decimal("0.01"),
        candles_h1=h1_dn,
        candles_h4=h4_dn,
        candles_m1=m1_up,
    )
    assert sig["action"] == "HOLD"


# E2. Strong negative tick delta (-$1.44) with more upticks than downticks MUST classify SELL, not NEUTRAL
def test_regression_strong_negative_tick_delta_not_neutral_despite_more_upticks() -> None:
    # 5 tiny upticks (+$0.04) and 3 sharp downticks (-$0.55) => net -$1.45, upticks (5) > downticks (3)
    mids = [3650.00, 3650.04, 3650.08, 3649.53, 3649.57, 3649.61, 3649.06, 3649.10, 3648.55]
    quotes = [_quote(m - 0.10, m + 0.10) for m in mids]
    m1 = _trend_bars(3648.0, 0.2, 20, wiggle=0.1)
    m5 = _trend_bars(3645.0, 0.4, 25, wiggle=0.2)

    ctx = eng.analyze_live_market_context(quotes, m1, m5, Decimal("3648.45"), Decimal("3648.65"))
    assert ctx["tick_delta"] <= Decimal("-1.40")
    assert ctx["upticks"] > ctx["downticks"]
    assert ctx["tick_bias"] == "SELL"


# E3. Forming-bar spike (live price moved > 1.2x ATR from last closed bar) must be blocked
def test_regression_forming_bar_spike_blocked() -> None:
    candles = [_bar(3650.0, 3650.6, 3649.6, 3650.2) for _ in range(15)]
    atr = Decimal("1.00")
    block = eng.check_spike_exhaustion(candles, atr, live_mid=Decimal("3651.80"))
    assert block is not None
    assert "Forming-bar spike" in block


# E4. Consecutive abnormal spike candles must be blocked
def test_regression_consecutive_spike_candles_blocked() -> None:
    base = [_bar(3650.0, 3650.6, 3649.6, 3650.2) for _ in range(12)]
    # Two consecutive bars each with body=1.40 (> 1.2x ATR=1.00) and combined span 3.00
    c1 = _bar(3650.2, 3651.7, 3650.1, 3651.6)
    c2 = _bar(3651.6, 3653.1, 3651.5, 3653.0)
    block = eng.check_spike_exhaustion(base + [c1, c2], Decimal("1.00"), live_mid=Decimal("3653.05"))
    assert block is not None
    assert "Consecutive spike" in block


# E5. Rapid re-entry after a stopped position must respect cooldown
def test_regression_rapid_reentry_blocked_by_cooldown() -> None:
    now = datetime.now(timezone.utc)
    sess = SimpleNamespace(
        id=10,
        mt5_account_id=1,
        risk_profile_id=2,
        scheduled_end_at=now + timedelta(minutes=30),
        budget_amount=Decimal("100"),
        budget_currency="USD",
        state="RUNNING",
        end_reason=None,
        config_snapshot={"strategy_mode": "trend_3tf"},
        magic_number=897001234,
        updated_at=now,
    )
    acct = SimpleNamespace(id=1, login=116353567, server="MetaQuotes-Demo")
    snap = SimpleNamespace(
        login=116353567, server="MetaQuotes-Demo", open_positions=[], reported_at=now - timedelta(seconds=2)
    )
    profile = SimpleNamespace(
        id=2,
        max_session_loss_fraction=Decimal("0.15"),
        max_concurrent_positions=1,
        max_trades_per_session=10,
        cooldown_seconds=60,
    )
    # Previous open intent occurred just 10 seconds ago (< 60s cooldown)
    recent_open = SimpleNamespace(id=77, kind="open", status="CLOSED", created_at=now - timedelta(seconds=10))

    class _FakeDB:
        def __init__(self, responses):
            self._r = list(responses)
            self.added = []

        async def execute(self, _stmt):
            val = self._r.pop(0) if self._r else []
            items = val if isinstance(val, list) else ([val] if val is not None else [])
            return SimpleNamespace(
                scalar_one_or_none=lambda: items[0] if items else None,
                scalar_one=lambda: items[0],
                scalars=lambda: SimpleNamespace(all=lambda: items),
            )

        def add(self, obj):
            self.added.append(obj)

        async def flush(self):
            return None

        async def commit(self):
            return None

    # Sequence: stale_intents, sess, acct, snap, deals, profile, in_flight,
    # daily_risk (state_row=None, prior_locked=None, daily_deals=[]), open_intents=[recent_open]
    db = _FakeDB([[], sess, acct, snap, [], profile, [], None, None, [], [recent_open]])
    asyncio.run(eng.tick_auto_trading_sessions(db))
    assert not [o for o in db.added if getattr(o, "kind", None) == "open"]


# E6. Engine-level max_concurrent_positions = 1 enforced even when profile allows 2
def test_regression_engine_enforces_max_concurrent_one_even_if_profile_allows_two() -> None:
    assert eng.ENGINE_MAX_CONCURRENT_POSITIONS == 1
    now = datetime.now(timezone.utc)
    sess = SimpleNamespace(
        id=10,
        mt5_account_id=1,
        risk_profile_id=3,
        scheduled_end_at=now + timedelta(minutes=30),
        budget_amount=Decimal("250"),
        budget_currency="USD",
        state="RUNNING",
        end_reason=None,
        config_snapshot={"strategy_mode": "trend_3tf"},
        magic_number=897001234,
        updated_at=now,
    )
    acct = SimpleNamespace(id=1, login=116353567, server="MetaQuotes-Demo")
    existing_pos = {
        "ticket": 999001,
        "symbol": "XAUUSD",
        "side": "BUY",
        "volume": "0.01",
        "price_open": "3650.00",
        "price_current": "3650.50",
        "sl": "3647.00",
        "tp": "3657.00",
        "profit": "0.50",
        "swap": "0",
        "magic": sess.magic_number,
    }
    snap = SimpleNamespace(
        login=116353567,
        server="MetaQuotes-Demo",
        open_positions=[existing_pos],
        symbol_spec={},
        reported_at=now - timedelta(seconds=2),
    )
    aggressive_profile = SimpleNamespace(
        id=3,
        max_session_loss_fraction=Decimal("0.25"),
        max_concurrent_positions=2,  # Profile says 2, engine must still cap at 1!
        max_trades_per_session=20,
        cooldown_seconds=10,
    )

    class _FakeDB:
        def __init__(self, responses):
            self._r = list(responses)
            self.added = []

        async def execute(self, _stmt):
            val = self._r.pop(0) if self._r else []
            items = val if isinstance(val, list) else ([val] if val is not None else [])
            return SimpleNamespace(
                scalar_one_or_none=lambda: items[0] if items else None,
                scalar_one=lambda: items[0],
                scalars=lambda: SimpleNamespace(all=lambda: items),
            )

        def add(self, obj):
            self.added.append(obj)

        async def flush(self):
            return None

        async def commit(self):
            return None

    db = _FakeDB([[], sess, acct, snap, [], aggressive_profile, []])
    asyncio.run(eng.tick_auto_trading_sessions(db))
    assert not [o for o in db.added if getattr(o, "kind", None) == "open"]


# E7. Restart and broker reconciliation by magic_number
def test_regression_startup_reconciliation_by_magic_number() -> None:
    now = datetime.now(timezone.utc)
    sess = SimpleNamespace(id=11, mt5_account_id=1, state="RUNNING", magic_number=897009999)
    acct = SimpleNamespace(id=1, login=116353567, server="MetaQuotes-Demo")
    snap = SimpleNamespace(
        login=116353567,
        server="MetaQuotes-Demo",
        open_positions=[
            {"ticket": 10, "symbol": "XAUUSD", "magic": 897009999},
            {"ticket": 11, "symbol": "XAUUSD", "magic": 12345},
        ],
        reported_at=now - timedelta(seconds=4),
    )

    class _FakeDB:
        def __init__(self, responses):
            self._r = list(responses)

        async def execute(self, _stmt):
            val = self._r.pop(0)
            items = val if isinstance(val, list) else [val]
            return SimpleNamespace(
                scalar_one_or_none=lambda: items[0] if items else None,
                scalars=lambda: SimpleNamespace(all=lambda: items),
            )

    db = _FakeDB([[sess], acct, snap])
    with patch.object(eng, "tick_auto_trading_sessions", return_value=None):
        res = asyncio.run(eng.reconcile_active_sessions_on_startup(db))
    assert res["reconciled"][0]["owned_positions"] == 1
    assert res["reconciled"][0]["foreign_gold_positions"] == 1


# E8. Spread and rollover restrictions
def test_regression_spread_and_rollover_restrictions() -> None:
    rollover_dt = datetime(2026, 12, 11, 21, 30, tzinfo=timezone.utc)
    assert eng.check_market_entry_guards(rollover_dt, Decimal("3650.00"), Decimal("3650.20")) is not None

    london_dt = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    assert eng.check_market_entry_guards(london_dt, Decimal("3650.00"), Decimal("3650.80")) is not None
    assert eng.check_market_entry_guards(london_dt, Decimal("3650.00"), Decimal("3650.20")) is None


def _stamped_trend_bars(
    start: float, step: float, count: int, last_ts: datetime, tf_minutes: int, wiggle: float = 0.2
) -> list[SimpleNamespace]:
    bars = _trend_bars(start, step, count, wiggle=wiggle)
    n = len(bars)
    for idx, b in enumerate(bars):
        b.timestamp = last_ts - timedelta(minutes=tf_minutes * (n - 1 - idx))
    return bars


# K4-1. UI preview and execution produce IDENTICAL decisions with identical inputs
def test_k4_ui_preview_and_execution_produce_identical_decision() -> None:
    now = datetime(2026, 12, 11, 10, 30, tzinfo=timezone.utc)  # Active London session
    m5 = _stamped_trend_bars(3620.0, 0.35, 35, now - timedelta(minutes=2), 5, wiggle=0.2)
    last_px = float(m5[-1].close)
    inputs = {
        "recent_quotes": [
            SimpleNamespace(
                instrument="XAUUSD",
                bid=Decimal(f"{last_px - 0.10:.2f}"),
                ask=Decimal(f"{last_px + 0.10:.2f}"),
                timestamp=now - timedelta(seconds=2),
            )
        ],
        "m1": _stamped_trend_bars(last_px - 1.5, 0.08, 25, now - timedelta(minutes=1), 1, wiggle=0.1),
        "m5": m5,
        "m15": _stamped_trend_bars(3600.0, 0.8, 40, now - timedelta(minutes=5), 15, wiggle=0.4),
        "h1": _stamped_trend_bars(3500.0, 1.8, 60, now - timedelta(minutes=30), 60, wiggle=0.6),
        "h4": _stamped_trend_bars(3300.0, 4.0, 60, now - timedelta(hours=2), 240, wiggle=1.2),
    }

    exec_sig = eng.evaluate_session_signal(
        strategy_mode="trend_3tf",
        inputs=inputs,
        now_utc=now,
        tick_size=Decimal("0.01"),
    )

    # Verify get_auto_trading_state uses the exact same shared loader + evaluator
    sess = SimpleNamespace(
        id=42,
        mt5_account_id=1,
        mode="mode2_platform_managed",
        instrument="XAUUSD",
        risk_profile_id=2,
        scheduled_start_at=now - timedelta(minutes=5),
        scheduled_end_at=now + timedelta(minutes=55),
        budget_amount=Decimal("100"),
        budget_currency="USD",
        state="RUNNING",
        end_policy="close_all",
        end_reason=None,
        config_snapshot={"strategy_mode": "trend_3tf"},
        magic_number=897001234,
        updated_at=now,
    )
    snap = SimpleNamespace(
        login=116353567,
        server="MetaQuotes-Demo",
        trade_mode="DEMO",
        margin_mode="hedging",
        currency="USD",
        leverage=100,
        balance=Decimal("10000"),
        equity=Decimal("10000"),
        margin_free=Decimal("10000"),
        profit=Decimal("0"),
        open_positions=[],
        symbol_spec={},
        reported_at=now - timedelta(seconds=2),
    )
    profile = SimpleNamespace(
        id=2,
        name="balanced",
        version=1,
        risk_per_trade_fraction=Decimal("0.05"),
        max_session_loss_fraction=Decimal("0.15"),
        max_trades_per_session=10,
        max_concurrent_positions=1,
    )

    class _StateDB:
        def __init__(self, responses):
            self._r = list(responses)

        async def execute(self, _stmt):
            val = self._r.pop(0) if self._r else []
            items = val if isinstance(val, list) else ([val] if val is not None else [])
            return SimpleNamespace(
                scalar_one_or_none=lambda: items[0] if items else None,
                scalars=lambda: SimpleNamespace(all=lambda: items),
            )

    # Sequence in get_auto_trading_state:
    # 1) _get_latest_snapshot, 2) latest_quote, 3) risk_profiles, 4) _get_active_session,
    # 5) deals, 6) intents, (then _load_strategy_market_inputs patched),
    # 7) recent_sessions, 8) all_recent_intents, 9) all_recent_deals
    db = _StateDB([snap, inputs["recent_quotes"][-1], [profile], sess, [], [], [], [], []])

    async def _fake_loader(_db):
        return inputs

    with (
        patch.object(eng, "_now_utc", return_value=now),
        patch.object(eng, "_load_strategy_market_inputs", side_effect=_fake_loader),
    ):
        ui_state = asyncio.run(eng.get_auto_trading_state(db))

    ui_eval = ui_state["active_session"]["live_evaluation"]
    assert ui_eval["action"] == exec_sig["action"]
    assert ui_eval["reason"] == exec_sig["reason"]


# K4-2. Missing H4 data MUST fail closed (action='UNAVAILABLE'), never produce a misleading signal
def test_k4_missing_h4_data_fails_closed() -> None:
    now = datetime(2026, 12, 11, 10, 30, tzinfo=timezone.utc)
    m5 = _stamped_trend_bars(3620.0, 0.35, 35, now - timedelta(minutes=2), 5, wiggle=0.2)
    last_px = float(m5[-1].close)
    inputs = {
        "recent_quotes": [
            SimpleNamespace(
                instrument="XAUUSD",
                bid=Decimal(f"{last_px - 0.10:.2f}"),
                ask=Decimal(f"{last_px + 0.10:.2f}"),
                timestamp=now - timedelta(seconds=2),
            )
        ],
        "m1": _stamped_trend_bars(last_px - 1.5, 0.08, 25, now - timedelta(minutes=1), 1, wiggle=0.1),
        "m5": m5,
        "m15": _stamped_trend_bars(3600.0, 0.8, 40, now - timedelta(minutes=5), 15, wiggle=0.4),
        "h1": _stamped_trend_bars(3500.0, 1.8, 60, now - timedelta(minutes=30), 60, wiggle=0.6),
        "h4": [],  # Missing H4!
    }
    res = eng.evaluate_session_signal(
        strategy_mode="trend_3tf", inputs=inputs, now_utc=now, tick_size=Decimal("0.01")
    )
    assert res["action"] == "UNAVAILABLE"
    assert "4h" in res["reason"].lower()


# K4-3. Stale candles MUST fail closed and prevent new entries
def test_k4_stale_candles_prevent_entries() -> None:
    now = datetime(2026, 12, 11, 10, 30, tzinfo=timezone.utc)
    m5_stale = _stamped_trend_bars(3620.0, 0.35, 35, now - timedelta(minutes=45), 5, wiggle=0.2)  # > 20m stale
    last_px = float(m5_stale[-1].close)
    inputs = {
        "recent_quotes": [
            SimpleNamespace(
                instrument="XAUUSD",
                bid=Decimal(f"{last_px - 0.10:.2f}"),
                ask=Decimal(f"{last_px + 0.10:.2f}"),
                timestamp=now - timedelta(seconds=2),
            )
        ],
        "m1": _stamped_trend_bars(last_px - 1.5, 0.08, 25, now - timedelta(minutes=1), 1, wiggle=0.1),
        "m5": m5_stale,
        "m15": _stamped_trend_bars(3600.0, 0.8, 40, now - timedelta(minutes=5), 15, wiggle=0.4),
        "h1": _stamped_trend_bars(3500.0, 1.8, 60, now - timedelta(minutes=30), 60, wiggle=0.6),
        "h4": _stamped_trend_bars(3300.0, 4.0, 60, now - timedelta(hours=2), 240, wiggle=1.2),
    }
    res = eng.evaluate_session_signal(
        strategy_mode="trend_3tf", inputs=inputs, now_utc=now, tick_size=Decimal("0.01")
    )
    assert res["action"] == "UNAVAILABLE"
    assert "stale" in res["reason"].lower()


# K4-4. M1 cannot override H4/H1 directional permission through canonical evaluate_session_signal
def test_k4_m1_cannot_override_h4_h1_in_canonical_evaluator() -> None:
    now = datetime(2026, 12, 11, 10, 30, tzinfo=timezone.utc)
    m5_up = _stamped_trend_bars(3620.0, 0.35, 35, now - timedelta(minutes=2), 5, wiggle=0.2)
    last_px = float(m5_up[-1].close)
    inputs = {
        "recent_quotes": [
            SimpleNamespace(
                instrument="XAUUSD",
                bid=Decimal(f"{last_px - 0.10:.2f}"),
                ask=Decimal(f"{last_px + 0.10:.2f}"),
                timestamp=now - timedelta(seconds=2),
            )
        ],
        "m1": _stamped_trend_bars(last_px - 1.0, 0.10, 25, now - timedelta(minutes=1), 1, wiggle=0.1),
        "m5": m5_up,
        "m15": _stamped_trend_bars(3600.0, 0.8, 40, now - timedelta(minutes=5), 15, wiggle=0.4),
        "h1": _stamped_trend_bars(3700.0, -1.8, 60, now - timedelta(minutes=30), 60, wiggle=0.6),
        "h4": _stamped_trend_bars(3800.0, -4.0, 60, now - timedelta(hours=2), 240, wiggle=1.2),
    }
    res = eng.evaluate_session_signal(
        strategy_mode="trend_3tf", inputs=inputs, now_utc=now, tick_size=Decimal("0.01")
    )
    assert res["action"] == "HOLD"
