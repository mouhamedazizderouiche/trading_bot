"""P0 Persistent Cross-Session Daily Account Loss Cap — 10 Required Regression Tests."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.domains.execution.services import auto_trading_engine as eng
from app.domains.execution.services.daily_risk_guard import (
    DailyRiskError,
    compute_daily_accounting_window,
    evaluate_and_persist_daily_risk,
    validate_account_identity,
)


class _ScriptedDB:
    def __init__(self, responses: list, *, raise_on_idx: int | None = None):
        self._responses = list(responses)
        self._raise_on_idx = raise_on_idx
        self._calls = 0
        self.added: list = []
        self.flushed = 0
        self.committed = 0
        self.rolled_back = 0

    async def execute(self, _stmt):
        idx = self._calls
        self._calls += 1
        if self._raise_on_idx is not None and idx == self._raise_on_idx:
            raise RuntimeError("Simulated PostgreSQL broker_deals read error")
        val = self._responses.pop(0) if self._responses else []
        items = val if isinstance(val, list) else ([val] if val is not None else [])
        return SimpleNamespace(
            scalar_one_or_none=lambda: items[0] if items else None,
            scalar_one=lambda: items[0],
            scalars=lambda: SimpleNamespace(all=lambda: items),
        )

    def add(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = 500 + len(self.added)
        self.added.append(obj)

    async def flush(self):
        self.flushed += 1

    async def commit(self):
        self.committed += 1

    async def rollback(self):
        self.rolled_back += 1


def _acct(acct_id: int = 1, login: int = 116353567, server: str = "MetaQuotes-Demo", currency: str = "USD"):
    return SimpleNamespace(id=acct_id, login=login, server=server, currency=currency)


def _snap(
    now: datetime,
    *,
    login: int = 116353567,
    server: str = "MetaQuotes-Demo",
    open_positions: list | None = None,
    age_sec: int = 2,
):
    return SimpleNamespace(
        login=login,
        server=server,
        trade_mode="DEMO",
        margin_mode="hedging",
        currency="USD",
        balance=Decimal("10000"),
        open_positions=open_positions or [],
        reported_at=now - timedelta(seconds=age_sec),
    )


def _deal(profit: str, commission: str = "0", swap: str = "0", fee: str = "0"):
    return SimpleNamespace(
        profit=Decimal(profit),
        commission=Decimal(commission),
        swap=Decimal(swap),
        fee=Decimal(fee),
    )


# 1. Loss limit reached across multiple sessions (includes commissions, swaps, fees)
def test_p0_1_loss_limit_reached_across_multiple_sessions() -> None:
    now = datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc)
    acct = _acct()
    snap = _snap(now)
    # Session 1 lost -$55.00 + -$2.50 comm; Session 2 lost -$40.00 + -$1.50 swap + -$1.50 fee => -$100.50 <= -$100
    cross_session_deals = [
        _deal("-55.00", commission="-2.50"),
        _deal("-40.00", swap="-1.50", fee="-1.50"),
    ]
    # 1) existing state_row -> None, 2) prior_locked -> None, 3) broker_deals -> cross_session_deals
    db = _ScriptedDB([None, None, cross_session_deals])
    res = asyncio.run(
        evaluate_and_persist_daily_risk(
            db, acct=acct, snap=snap, now_utc=now, daily_loss_limit=Decimal("100.00"), tz_name="UTC"
        )
    )
    assert res.realized_net_pnl == Decimal("-100.50")
    assert res.total_net_pnl == Decimal("-100.50")
    assert res.is_locked is True
    assert res.remaining_allowance == Decimal("0")
    assert res.lock_reason is not None and "across all sessions" in res.lock_reason
    # Persisted row must have is_locked=True
    assert db.added[0].is_locked is True


# 2. Restart after daily lock — lock survives restart and blocks new sessions
def test_p0_2_restart_after_daily_lock_blocks_new_session() -> None:
    now = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)
    acct = _acct()
    snap = _snap(now, open_positions=[])
    persisted_locked_row = SimpleNamespace(
        id=1,
        mt5_account_id=1,
        trading_day=date(2026, 12, 11),
        reset_timezone="UTC",
        window_start_utc=datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc),
        next_reset_utc=datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc),
        daily_loss_limit_amount=Decimal("100.00"),
        currency="USD",
        realized_net_pnl=Decimal("-105.00"),
        floating_pnl=Decimal("0"),
        total_net_pnl=Decimal("-105.00"),
        is_locked=True,
        lock_reason="Daily account loss limit reached earlier.",
        locked_at=now - timedelta(hours=1),
        last_reconciled_at=now - timedelta(hours=1),
        updated_at=now - timedelta(hours=1),
    )
    # Even if broker deals returned 0 (or floating recovered), monotonic latch MUST remain locked!
    db = _ScriptedDB([persisted_locked_row, []])
    res = asyncio.run(
        evaluate_and_persist_daily_risk(
            db, acct=acct, snap=snap, now_utc=now, daily_loss_limit=Decimal("100.00"), tz_name="UTC"
        )
    )
    assert res.is_locked is True
    assert persisted_locked_row.is_locked is True


# 3. Concurrent session attempts cannot bypass daily lock in start_mode2_session
def test_p0_3_concurrent_session_attempt_blocked_when_daily_locked() -> None:
    now = datetime(2026, 12, 11, 15, 30, tzinfo=timezone.utc)
    profile = SimpleNamespace(id=2, name="balanced", version=1)
    snap = _snap(now)
    quote = SimpleNamespace(timestamp=now - timedelta(seconds=2), bid=Decimal("3650"), ask=Decimal("3650.2"))
    acct = _acct()
    # start_mode2_session queries: 1) profile, 2) snap, 3) plat_kills, 4) latest_quote, 5) _upsert acct
    db = _ScriptedDB([profile, snap, [], quote, acct])

    locked_eval = SimpleNamespace(
        is_locked=True,
        lock_reason="Daily account loss limit reached (-102.00 <= -100.00 USD).",
        reconciliation_ok=True,
        reconciliation_error=None,
        next_reset_utc=datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc),
    )
    with (
        patch.object(eng, "_now_utc", return_value=now),
        patch.object(eng, "evaluate_and_persist_daily_risk", return_value=locked_eval),
    ):
        with pytest.raises(eng.SessionEngineError, match="Daily account loss limit reached"):
            asyncio.run(
                eng.start_mode2_session(
                    db,
                    budget_amount=Decimal("100"),
                    duration_minutes=30,
                    risk_profile_name="balanced",
                    strategy_mode="trend_3tf",
                    consent_acknowledged=True,
                )
            )
    assert db.committed == 1  # Lock persisted before rejecting


# 4. Open-position floating loss (plus realized loss) triggers daily lock
def test_p0_4_open_position_floating_loss_triggers_daily_lock() -> None:
    now = datetime(2026, 12, 11, 14, 15, tzinfo=timezone.utc)
    acct = _acct()
    snap = _snap(
        now,
        open_positions=[{"ticket": 1001, "profit": "-62.00", "swap": "-3.50"}],
    )
    # Realized -$40 + Floating -$65.50 = -$105.50 <= -$100.00
    db = _ScriptedDB([None, None, [_deal("-40.00")]])
    res = asyncio.run(
        evaluate_and_persist_daily_risk(
            db, acct=acct, snap=snap, now_utc=now, daily_loss_limit=Decimal("100.00"), tz_name="UTC"
        )
    )
    assert res.realized_net_pnl == Decimal("-40.00")
    assert res.floating_pnl == Decimal("-65.50")
    assert res.total_net_pnl == Decimal("-105.50")
    assert res.is_locked is True


# 5. Broker reconciliation failure fails closed without clearing existing lock
def test_p0_5_broker_reconciliation_failure_fails_closed() -> None:
    now = datetime(2026, 12, 11, 14, 20, tzinfo=timezone.utc)
    acct = _acct()
    # Stale snapshot (120s > 60s)
    stale_snap = _snap(now, age_sec=120)
    db_stale = _ScriptedDB([None, None, []])
    res_stale = asyncio.run(
        evaluate_and_persist_daily_risk(
            db_stale, acct=acct, snap=stale_snap, now_utc=now, daily_loss_limit=Decimal("100.00")
        )
    )
    assert res_stale.reconciliation_ok is False
    assert "stale" in (res_stale.reconciliation_error or "").lower()

    # DB query exception during broker_deals read (index 2)
    db_err = _ScriptedDB([None, None], raise_on_idx=2)
    res_err = asyncio.run(
        evaluate_and_persist_daily_risk(
            db_err, acct=acct, snap=_snap(now), now_utc=now, daily_loss_limit=Decimal("100.00")
        )
    )
    assert res_err.reconciliation_ok is False
    assert res_err.remaining_allowance == Decimal("0")


# 6. Missing account identity fails closed immediately
def test_p0_6_missing_account_identity_fails_closed() -> None:
    with pytest.raises(DailyRiskError):
        validate_account_identity(None)
    with pytest.raises(DailyRiskError):
        validate_account_identity(SimpleNamespace(id=1, login=0, server="MetaQuotes-Demo"))
    with pytest.raises(DailyRiskError):
        validate_account_identity(SimpleNamespace(id=1, login=12345, server=""))


# 7. Daylight-saving transitions (23h spring-forward and 25h fall-back in America/New_York)
def test_p0_7_dst_transition_boundaries() -> None:
    # 2026-03-08: US spring forward (EST UTC-5 -> EDT UTC-4) => 23-hour day
    spring_utc = datetime(2026, 3, 8, 12, 0, tzinfo=timezone.utc)
    w_spring = compute_daily_accounting_window(spring_utc, tz_name="America/New_York")
    assert w_spring.trading_day == date(2026, 3, 8)
    assert (w_spring.next_reset_utc - w_spring.window_start_utc) == timedelta(hours=23)

    # 2026-11-01: US fall back (EDT UTC-4 -> EST UTC-5) => 25-hour day
    fall_utc = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)
    w_fall = compute_daily_accounting_window(fall_utc, tz_name="America/New_York")
    assert w_fall.trading_day == date(2026, 11, 1)
    assert (w_fall.next_reset_utc - w_fall.window_start_utc) == timedelta(hours=25)


# 8. Daily reset creates a fresh trading day row while preserving yesterday's locked row intact
def test_p0_8_daily_reset_preserves_prior_locked_day_and_opens_new_day() -> None:
    day2 = datetime(2026, 12, 12, 0, 5, tzinfo=timezone.utc)
    acct = _acct()
    snap = _snap(day2)
    yesterday_locked = SimpleNamespace(
        id=99, mt5_account_id=1, trading_day=date(2026, 12, 11), is_locked=True
    )
    # 1) today's row -> None, 2) prior_locked -> yesterday_locked, 3) today's deals -> []
    db = _ScriptedDB([None, yesterday_locked, []])
    res = asyncio.run(
        evaluate_and_persist_daily_risk(
            db, acct=acct, snap=snap, now_utc=day2, daily_loss_limit=Decimal("100.00"), tz_name="UTC"
        )
    )
    assert res.trading_day == date(2026, 12, 12)
    assert res.is_locked is False
    assert res.remaining_allowance == Decimal("100.00")
    assert yesterday_locked.is_locked is True  # Prior locked row was NEVER mutated!


# 9. Different customer/broker accounts are strictly isolated by (login, server)
def test_p0_9_different_customer_accounts_isolated() -> None:
    now = datetime(2026, 12, 11, 14, 30, tzinfo=timezone.utc)
    acct_a = _acct(acct_id=1, login=111111, server="BrokerA-Demo")
    acct_b = _acct(acct_id=2, login=222222, server="BrokerB-Demo")

    # Account A hits loss limit
    db_a = _ScriptedDB([None, None, [_deal("-110.00")]])
    res_a = asyncio.run(
        evaluate_and_persist_daily_risk(
            db_a, acct=acct_a, snap=_snap(now, login=111111, server="BrokerA-Demo"), now_utc=now, daily_loss_limit=Decimal("100.00")
        )
    )
    assert res_a.is_locked is True

    # Account B has 0 losses -> unlocked, and rejects Account A's snapshot if mismatched
    db_b = _ScriptedDB([None, None, []])
    res_b = asyncio.run(
        evaluate_and_persist_daily_risk(
            db_b, acct=acct_b, snap=_snap(now, login=222222, server="BrokerB-Demo"), now_utc=now, daily_loss_limit=Decimal("100.00")
        )
    )
    assert res_b.is_locked is False
    assert res_b.remaining_allowance == Decimal("100.00")

    # Passing Account A's snapshot to Account B MUST fail closed (identity mismatch)
    db_mismatch = _ScriptedDB([None, None, []])
    res_mis = asyncio.run(
        evaluate_and_persist_daily_risk(
            db_mismatch, acct=acct_b, snap=_snap(now, login=111111, server="BrokerA-Demo"), now_utc=now, daily_loss_limit=Decimal("100.00")
        )
    )
    assert res_mis.reconciliation_ok is False
    assert "mismatch" in (res_mis.reconciliation_error or "").lower()


# 10. Emergency exit MUST still work while daily lock is active
def test_p0_10_emergency_exit_permitted_while_daily_locked() -> None:
    now = datetime(2026, 12, 11, 14, 45, tzinfo=timezone.utc)
    sess = SimpleNamespace(
        id=10,
        mt5_account_id=1,
        state="RUNNING",
        magic_number=897001234,
        end_reason=None,
        updated_at=now,
    )
    kill_flag = SimpleNamespace(is_active=False, set_by=None, reason=None, set_at=None)
    acct = _acct()
    open_pos = {
        "ticket": 888001,
        "symbol": "XAUUSD",
        "side": "BUY",
        "volume": "0.05",
        "magic": 897001234,
    }
    snap = _snap(now, open_positions=[open_pos])
    # stop_mode2_session queries: 1) sess, 2) kill_flag, 3) pending_opens, 4) acct, 5) snap, 6) remaining_in_flight, 7) existing_close_intents
    db = _ScriptedDB([sess, kill_flag, [], acct, snap, [], []])

    async def _fake_state(_db):
        return {"state": sess.state}

    with (
        patch.object(eng, "_now_utc", return_value=now),
        patch.object(eng, "get_auto_trading_state", side_effect=_fake_state),
    ):
        asyncio.run(eng.stop_mode2_session(db, session_id=10, emergency=True, actor="client"))

    assert kill_flag.is_active is True
    assert sess.state == "CLOSING"
    close_intents = [o for o in db.added if getattr(o, "kind", None) == "close"]
    assert len(close_intents) == 1
    assert close_intents[0].mt5_position_id == 888001
