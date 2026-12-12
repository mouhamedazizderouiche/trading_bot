"""Phase 2 execution hardening & chaos/crash-recovery tests (async, zero external DB required)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.domains.execution.services import auto_trading_engine as eng


class _FakeResult:
    def __init__(self, items):
        self._items = items

    def scalar_one_or_none(self):
        if isinstance(self._items, list):
            return self._items[0] if self._items else None
        return self._items

    def scalar_one(self):
        val = self.scalar_one_or_none()
        assert val is not None
        return val

    def scalars(self):
        items = self._items if isinstance(self._items, list) else ([self._items] if self._items is not None else [])
        return SimpleNamespace(all=lambda: list(items))


class _FakeAsyncSession:
    """Deterministic scripted AsyncSession for chaos/recovery state-machine testing."""

    def __init__(self, responses: list):
        self._responses = list(responses)
        self.added: list = []
        self.committed = 0
        self.rolled_back = 0

    async def execute(self, _stmt):
        if not self._responses:
            return _FakeResult([])
        return _FakeResult(self._responses.pop(0))

    def add(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = 900 + len(self.added)
        self.added.append(obj)

    async def flush(self):
        return None

    async def commit(self):
        self.committed += 1

    async def rollback(self):
        self.rolled_back += 1


def _make_session(**overrides):
    now = datetime.now(timezone.utc)
    defaults = dict(
        id=10,
        mt5_account_id=1,
        mode="mode2_platform_managed",
        instrument="XAUUSD",
        risk_profile_id=2,
        scheduled_start_at=now - timedelta(minutes=5),
        scheduled_end_at=now + timedelta(minutes=55),
        budget_amount=Decimal("100.00"),
        budget_currency="USD",
        state="RUNNING",
        end_policy="close_all",
        end_reason=None,
        config_snapshot={"strategy_mode": "trend_3tf"},
        magic_number=897001234,
        updated_at=now,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _make_profile(**overrides):
    defaults = dict(
        id=2,
        name="balanced",
        version=1,
        risk_per_trade_fraction=Decimal("0.05"),
        max_session_loss_fraction=Decimal("0.15"),
        max_trades_per_session=10,
        max_concurrent_positions=1,
        max_slippage_points=Decimal("0.80"),
        cooldown_seconds=60,
        is_active=True,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_fast_scalp_disabled_by_default_and_demo_only_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENABLE_EXPERIMENTAL_FAST_SCALP", raising=False)
    monkeypatch.delenv("ALLOW_REAL_MT5_TRADING", raising=False)
    assert eng.is_fast_scalp_enabled() is False
    assert eng.is_demo_only_enforced() is True

    db = _FakeAsyncSession([])
    with pytest.raises(eng.SessionEngineError, match="disabled"):
        asyncio.run(
            eng.start_mode2_session(
                db,
                budget_amount=Decimal("100"),
                duration_minutes=30,
                risk_profile_name="balanced",
                strategy_mode="fast_scalp",
                consent_acknowledged=True,
            )
        )


def test_demo_only_blocks_real_mt5_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ALLOW_REAL_MT5_TRADING", raising=False)
    now = datetime.now(timezone.utc)
    real_snap = SimpleNamespace(
        login=99999,
        server="LiveBroker-Real",
        trade_mode="REAL",
        margin_mode="hedging",
        currency="USD",
        balance=Decimal("5000"),
        open_positions=[],
        reported_at=now - timedelta(seconds=2),
    )
    db = _FakeAsyncSession([_make_profile(), real_snap])
    with pytest.raises(eng.SessionEngineError, match="Demo-only mode is enforced"):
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


def test_chaos_stop_with_stale_snapshot_never_marks_completed_and_expires_pending_opens() -> None:
    now = datetime.now(timezone.utc)
    sess = _make_session(state="RUNNING")
    kill_flag = SimpleNamespace(is_active=False, set_by=None, reason=None, set_at=None)
    pending_open = SimpleNamespace(id=55, kind="open", status="INTENT_RECORDED", updated_at=now)
    acct = SimpleNamespace(id=1, login=116353567, server="MetaQuotes-Demo")
    stale_snap = SimpleNamespace(
        login=116353567,
        server="MetaQuotes-Demo",
        open_positions=[],
        reported_at=now - timedelta(seconds=120),  # Bridge offline/crashed for 2 minutes
    )
    db = _FakeAsyncSession([sess, kill_flag, [pending_open], acct, stale_snap, []])

    async def _fake_state(_db):
        return {"state": sess.state}

    with patch.object(eng, "get_auto_trading_state", side_effect=_fake_state):
        asyncio.run(eng.stop_mode2_session(db, session_id=10, emergency=True, actor="chaos_test"))

    assert kill_flag.is_active is True
    assert pending_open.status == "EXPIRED"
    assert sess.state == "CLOSING"  # Refuses premature COMPLETED on stale snapshot!
    assert db.committed == 1


def test_chaos_unprotected_position_missing_broker_sl_triggers_emergency_close() -> None:
    now = datetime.now(timezone.utc)
    sess = _make_session(state="RUNNING")
    acct = SimpleNamespace(id=1, login=116353567, server="MetaQuotes-Demo")
    naked_pos = {
        "ticket": 777001,
        "symbol": "XAUUSD",
        "side": "BUY",
        "volume": "0.01",
        "price_open": "3650.00",
        "price_current": "3649.50",
        "sl": "0",  # Broker SL stripped/missing!
        "tp": "3660.00",
        "profit": "-0.50",
        "swap": "0",
        "magic": sess.magic_number,
    }
    snap = SimpleNamespace(
        login=116353567,
        server="MetaQuotes-Demo",
        open_positions=[naked_pos],
        reported_at=now - timedelta(seconds=2),
    )
    # Sequence of db.execute calls in tick_auto_trading_sessions:
    # 1) stale INTENT_RECORDED -> []
    # 2) _get_active_session -> sess
    # 3) MT5AccountRecord -> acct
    # 4) _get_latest_snapshot -> snap
    # 5) BrokerDealRecord -> []
    # 6) RiskProfileRecord -> profile
    # 7) in_flight intents -> []
    # 8) existing_close_intents inside _enqueue_close_intents_for_session -> []
    db = _FakeAsyncSession([[], sess, acct, snap, [], _make_profile(), [], []])
    asyncio.run(eng.tick_auto_trading_sessions(db))

    assert sess.state == "CLOSING"
    assert "missing broker-side SL" in (sess.end_reason or "")
    close_intents = [o for o in db.added if getattr(o, "kind", None) == "close"]
    assert len(close_intents) == 1
    assert close_intents[0].mt5_position_id == 777001


def test_chaos_max_session_loss_kill_switch_closes_positions() -> None:
    now = datetime.now(timezone.utc)
    sess = _make_session(state="RUNNING", budget_amount=Decimal("100.00"))
    acct = SimpleNamespace(id=1, login=116353567, server="MetaQuotes-Demo")
    losing_pos = {
        "ticket": 777002,
        "symbol": "XAUUSD",
        "side": "SELL",
        "volume": "0.05",
        "price_open": "3650.00",
        "price_current": "3653.50",
        "sl": "3655.00",
        "tp": "3640.00",
        "profit": "-17.50",  # Exceeds balanced 15% max loss (-$15.00)
        "swap": "0",
        "magic": sess.magic_number,
    }
    snap = SimpleNamespace(
        login=116353567,
        server="MetaQuotes-Demo",
        open_positions=[losing_pos],
        reported_at=now - timedelta(seconds=2),
    )
    db = _FakeAsyncSession([[], sess, acct, snap, [], _make_profile(), [], []])
    asyncio.run(eng.tick_auto_trading_sessions(db))

    assert sess.state == "CLOSING"
    assert "Max session loss reached" in (sess.end_reason or "")
    close_intents = [o for o in db.added if getattr(o, "kind", None) == "close"]
    assert len(close_intents) == 1


def test_chaos_stale_unknown_close_intent_reconciles_and_completes_session() -> None:
    now = datetime.now(timezone.utc)
    sess = _make_session(state="CLOSING", end_reason="Stop Bot requested")
    acct = SimpleNamespace(id=1, login=116353567, server="MetaQuotes-Demo")
    snap = SimpleNamespace(
        login=116353567,
        server="MetaQuotes-Demo",
        open_positions=[],  # Position already closed on MT5
        reported_at=now - timedelta(seconds=2),
    )
    stuck_close = SimpleNamespace(
        id=88,
        kind="close",
        status="UNKNOWN",
        mt5_position_id=777003,
        mt5_order_ticket=None,
        request_snapshot={"position_ticket": 777003},
        updated_at=now - timedelta(seconds=60),  # > 45s stale cutoff
        expires_at=now - timedelta(seconds=10),
    )
    # 7) in_flight -> [stuck_close], then after reconciliation commit -> 8) re-query in_flight -> []
    db = _FakeAsyncSession([[], sess, acct, snap, [], _make_profile(), [stuck_close], []])
    asyncio.run(eng.tick_auto_trading_sessions(db))

    assert stuck_close.status == "POSITION_RECONCILED"
    assert sess.state == "COMPLETED"


def test_chaos_repeated_close_failures_escalate_to_close_failed() -> None:
    now = datetime.now(timezone.utc)
    sess = _make_session(state="CLOSING", end_reason="Stop Bot requested")
    acct = SimpleNamespace(id=1, login=116353567, server="MetaQuotes-Demo")
    stuck_pos = {
        "ticket": 777004,
        "symbol": "XAUUSD",
        "side": "BUY",
        "volume": "0.01",
        "price_open": "3650.00",
        "price_current": "3649.00",
        "sl": "3645.00",
        "tp": "3660.00",
        "profit": "-1.00",
        "swap": "0",
        "magic": sess.magic_number,
    }
    snap = SimpleNamespace(
        login=116353567,
        server="MetaQuotes-Demo",
        open_positions=[stuck_pos],
        reported_at=now - timedelta(seconds=2),
    )
    prior_failures = [
        SimpleNamespace(
            id=100 + k,
            kind="close",
            status="REJECTED",
            mt5_position_id=777004,
            request_snapshot={"position_ticket": 777004},
        )
        for k in range(eng.MAX_CLOSE_ATTEMPTS_PER_TICKET)
    ]
    db = _FakeAsyncSession([[], sess, acct, snap, [], _make_profile(), [], prior_failures])
    asyncio.run(eng.tick_auto_trading_sessions(db))

    assert sess.state == "CLOSE_FAILED"
    assert "Manual MT5 intervention required" in (sess.end_reason or "")


def test_chaos_startup_reconciliation_separates_owned_and_foreign_gold_positions() -> None:
    now = datetime.now(timezone.utc)
    sess = _make_session(state="RUNNING", magic_number=897001234)
    acct = SimpleNamespace(id=1, login=116353567, server="MetaQuotes-Demo")
    snap = SimpleNamespace(
        login=116353567,
        server="MetaQuotes-Demo",
        open_positions=[
            {"ticket": 1, "symbol": "XAUUSD", "magic": 897001234},
            {"ticket": 2, "symbol": "GOLD.s", "magic": 0},  # Foreign manual Gold trade
            {"ticket": 3, "symbol": "EURUSD", "magic": 0},  # Unrelated symbol
        ],
        reported_at=now - timedelta(seconds=3),
    )
    db = _FakeAsyncSession([[sess], acct, snap])

    async def _noop_tick(_db):
        return None

    with patch.object(eng, "tick_auto_trading_sessions", side_effect=_noop_tick):
        summary = asyncio.run(eng.reconcile_active_sessions_on_startup(db))

    assert summary["active_sessions"] == 1
    rec = summary["reconciled"][0]
    assert rec["magic_number"] == 897001234
    assert rec["owned_positions"] == 1
    assert rec["foreign_gold_positions"] == 1
