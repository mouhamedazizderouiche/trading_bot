"""Live MT5 Trading Session Manager & Rule-by-Rule Evaluation Service.

Strict data honesty rules:
  - Strictly LIVE_MT5 data from PostgreSQL (`market_candles`, `market_quotes`, `mt5_account_snapshots`).
  - ZERO synthetic replay mode, ZERO fabricated spreads, ZERO static fallback balances.
  - When MT5 broker account telemetry or candles are unavailable/stale, fields are explicitly null
    and status is reported as UNAVAILABLE/STALE with exact UTC timestamps and provenance.
  - Strictly DEMO / READ-ONLY PAPER simulation scope — never submits real-money broker orders.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_data.models.candle_record import MarketCandleRecord
from app.domains.market_data.models.mt5_account_snapshot import MT5AccountSnapshotRecord
from app.domains.strategy.models.paper_trade import PaperTradeRecord
from app.domains.strategy.models.trading_session import (
    BotExecutionTraceRecord,
    TradingSessionRecord,
)
from app.domains.strategy.services.paper_trading import (
    close_open_paper_trade,
    get_paper_portfolio,
    step_paper_engine,
)
from app.domains.strategy.services.s3e_live_evaluator import evaluate_s3e_live


RISK_PROFILES: dict[str, dict[str, float]] = {
    "Conservative": {"risk_per_trade_pct": 0.5, "max_session_loss_pct": 2.0},
    "Balanced": {"risk_per_trade_pct": 1.0, "max_session_loss_pct": 3.0},
    "Aggressive": {"risk_per_trade_pct": 1.5, "max_session_loss_pct": 5.0},
}

ACTIVE_SESSION_STATES = ("SCHEDULED", "RUNNING", "CLOSING", "RECONCILING")
MT5_ACCOUNT_FRESH_MAX_SEC = 60


class SessionEngineError(ValueError):
    """Raised when a session operation violates validation or lifecycle rules."""


def _serialize_session(s: TradingSessionRecord) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    remaining_sec = 0
    if s.state == "RUNNING" and s.scheduled_end:
        remaining_sec = max(0, int((s.scheduled_end - now).total_seconds()))
    return {
        "id": s.id,
        "strategy_id": s.strategy_id,
        "instrument": s.instrument,
        "mode": s.mode,
        "risk_profile": s.risk_profile,
        "budget_usd": float(s.budget_usd),
        "risk_per_trade_pct": float(s.risk_per_trade_pct),
        "max_session_loss_pct": float(s.max_session_loss_pct),
        "end_policy": s.end_policy,
        "state": s.state,
        "kill_flag": s.kill_flag,
        "scheduled_start": s.scheduled_start.isoformat() if s.scheduled_start else None,
        "scheduled_end": s.scheduled_end.isoformat() if s.scheduled_end else None,
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "ended_at": s.ended_at.isoformat() if s.ended_at else None,
        "end_reason": s.end_reason,
        "remaining_seconds": remaining_sec,
        "config_snapshot": s.config_snapshot,
    }


def _serialize_trace(t: BotExecutionTraceRecord) -> dict[str, Any]:
    return {
        "id": t.id,
        "session_id": t.session_id,
        "timestamp": t.timestamp.isoformat() if t.timestamp else None,
        "stage": t.stage,
        "decision": t.decision,
        "summary": t.summary,
        "payload": t.payload,
    }


def _serialize_mt5_account(rec: MT5AccountSnapshotRecord | None) -> dict[str, Any] | None:
    if rec is None:
        return None
    now = datetime.now(timezone.utc)
    age_sec = max(0, int((now - rec.reported_at).total_seconds())) if rec.reported_at else None
    return {
        "login": rec.login,
        "server": rec.server,
        "trade_mode": rec.trade_mode,
        "currency": rec.currency,
        "leverage": rec.leverage,
        "balance": float(rec.balance),
        "equity": float(rec.equity),
        "margin": float(rec.margin),
        "margin_free": float(rec.margin_free),
        "profit": float(rec.profit),
        "open_positions": rec.open_positions or [],
        "reported_at": rec.reported_at.isoformat() if rec.reported_at else None,
        "age_seconds": age_sec,
        "is_fresh": age_sec is not None and age_sec <= MT5_ACCOUNT_FRESH_MAX_SEC,
        "source": rec.source,
    }


async def _get_latest_mt5_account(session: AsyncSession) -> MT5AccountSnapshotRecord | None:
    stmt = select(MT5AccountSnapshotRecord).order_by(desc(MT5AccountSnapshotRecord.reported_at)).limit(1)
    return (await session.execute(stmt)).scalars().first()


async def _load_live_mt5_h4_candles(session: AsyncSession, limit: int = 50) -> list[dict[str, Any]]:
    """Load latest real completed MT5 H4 XAUUSD candles in chronological order."""
    stmt = (
        select(MarketCandleRecord)
        .where(
            MarketCandleRecord.instrument == "XAUUSD",
            MarketCandleRecord.timeframe == "4h",
            MarketCandleRecord.source == "mt5",
            MarketCandleRecord.is_complete.is_(True),
        )
        .order_by(desc(MarketCandleRecord.timestamp))
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    rows.reverse()
    return [
        {
            "id": r.id,
            "timestamp": r.timestamp.isoformat(),
            "open": float(r.open),
            "high": float(r.high),
            "low": float(r.low),
            "close": float(r.close),
            "volume": float(r.volume),
            "source": r.source,
        }
        for r in rows
    ]


async def _append_trace(
    session: AsyncSession,
    *,
    session_id: int | None,
    stage: str,
    decision: str,
    summary: str,
    payload: dict[str, Any],
) -> BotExecutionTraceRecord:
    rec = BotExecutionTraceRecord(
        session_id=session_id,
        timestamp=datetime.now(timezone.utc),
        stage=stage,
        decision=decision,
        summary=summary,
        payload=payload,
    )
    session.add(rec)
    await session.flush()
    return rec


async def _get_active_session(session: AsyncSession) -> TradingSessionRecord | None:
    stmt = (
        select(TradingSessionRecord)
        .where(TradingSessionRecord.state.in_(ACTIVE_SESSION_STATES))
        .order_by(desc(TradingSessionRecord.id))
        .limit(1)
    )
    return (await session.execute(stmt)).scalars().first()


async def start_trading_session(
    session: AsyncSession,
    *,
    risk_profile: str = "Balanced",
    budget_usd: float = 10000.0,
    duration_minutes: int = 60,
    risk_per_trade_pct: float | None = None,
    max_session_loss_pct: float | None = None,
    consent_acknowledged: bool = True,
) -> dict[str, Any]:
    """Validate and start a new LIVE_MT5 demo paper session."""
    if not consent_acknowledged:
        raise SessionEngineError("Demo simulation consent acknowledgement is required to start a session.")
    if risk_profile != "Custom" and risk_profile not in RISK_PROFILES:
        raise SessionEngineError(
            f"Unsupported risk_profile '{risk_profile}'. Choose Conservative, Balanced, Aggressive, or Custom."
        )
    if duration_minutes < 1 or duration_minutes > 1440:
        raise SessionEngineError("duration_minutes must be between 1 and 1440.")

    existing = await _get_active_session(session)
    if existing is not None:
        raise SessionEngineError(
            f"Session #{existing.id} is already {existing.state}. Stop it before starting a new session."
        )

    prof = RISK_PROFILES.get(risk_profile, RISK_PROFILES["Balanced"])
    eff_risk_pct = float(risk_per_trade_pct) if risk_per_trade_pct is not None else prof["risk_per_trade_pct"]
    eff_max_loss_pct = (
        float(max_session_loss_pct) if max_session_loss_pct is not None else prof["max_session_loss_pct"]
    )
    eff_risk_pct = max(0.1, min(5.0, eff_risk_pct))
    eff_max_loss_pct = max(0.5, min(20.0, eff_max_loss_pct))

    now = datetime.now(timezone.utc)
    end_dt = now + timedelta(minutes=duration_minutes)

    snapshot = {
        "mode": "LIVE_MT5",
        "strategy_id": "s3_e_long_only_h4_ai_metalabel",
        "instrument": "XAUUSD",
        "risk_profile": risk_profile,
        "budget_usd": round(budget_usd, 2),
        "risk_per_trade_pct": round(eff_risk_pct, 3),
        "max_session_loss_pct": round(eff_max_loss_pct, 3),
        "end_policy": "CLOSE_ALL",
        "duration_minutes": duration_minutes,
        "demo_scope_only": True,
        "consent_acknowledged": True,
    }

    rec = TradingSessionRecord(
        strategy_id="s3_e_long_only_h4_ai_metalabel",
        instrument="XAUUSD",
        mode="LIVE_MT5",
        risk_profile=risk_profile,
        budget_usd=Decimal(f"{budget_usd:.2f}"),
        risk_per_trade_pct=Decimal(f"{eff_risk_pct:.3f}"),
        max_session_loss_pct=Decimal(f"{eff_max_loss_pct:.3f}"),
        end_policy="CLOSE_ALL",
        state="RUNNING",
        kill_flag=False,
        scheduled_start=now,
        scheduled_end=end_dt,
        started_at=now,
        config_snapshot=snapshot,
    )
    session.add(rec)
    await session.flush()

    await _append_trace(
        session,
        session_id=rec.id,
        stage="SESSION_LIFECYCLE",
        decision="STARTED",
        summary=(
            f"Started LIVE_MT5 Session #{rec.id} ({risk_profile} · Budget ${budget_usd:,.0f} · "
            f"Risk {eff_risk_pct:.2f}% · Max Loss {eff_max_loss_pct:.1f}% · {duration_minutes}m)."
        ),
        payload=snapshot,
    )

    await tick_active_session(session)
    return await get_live_inspector_state(session)


async def stop_trading_session(
    session: AsyncSession,
    *,
    session_id: int,
    emergency: bool = False,
) -> dict[str, Any]:
    """Execute Stop Bot (graceful close-all) or Emergency Stop (kill flag + immediate close-all)."""
    rec = (
        (await session.execute(select(TradingSessionRecord).where(TradingSessionRecord.id == session_id)))
        .scalars()
        .first()
    )
    if rec is None:
        raise SessionEngineError(f"Trading session #{session_id} not found.")
    if rec.state not in ACTIVE_SESSION_STATES:
        return await get_live_inspector_state(session)

    reason = "EMERGENCY_STOP" if emergency else "STOP_BOT"
    rec.kill_flag = True
    rec.state = "CLOSING"
    await session.flush()

    close_res = await close_open_paper_trade(
        session,
        starting_capital=float(rec.budget_usd),
        risk_pct=float(rec.risk_per_trade_pct),
        reason=reason.lower(),
    )

    rec.state = "COMPLETED"
    rec.ended_at = datetime.now(timezone.utc)
    rec.end_reason = reason
    await session.flush()

    await _append_trace(
        session,
        session_id=rec.id,
        stage="SESSION_LIFECYCLE",
        decision=reason,
        summary=f"Session #{rec.id} terminated via {reason}. {close_res['detail']}",
        payload={
            "session_id": rec.id,
            "kill_flag": True,
            "end_reason": reason,
            "close_action": close_res["action"],
            "close_detail": close_res["detail"],
        },
    )
    return await get_live_inspector_state(session)


async def reset_paper_ledger(session: AsyncSession) -> dict[str, Any]:
    """Clear simulated paper_trades and historical trace logs when no session is RUNNING."""
    active = await _get_active_session(session)
    if active is not None:
        raise SessionEngineError("Stop the active session before resetting the paper ledger.")
    await session.execute(delete(PaperTradeRecord))
    await session.execute(delete(BotExecutionTraceRecord))
    await session.execute(delete(TradingSessionRecord))
    await session.flush()
    return await get_live_inspector_state(session)


async def tick_active_session(session: AsyncSession) -> dict[str, Any] | None:
    """Run one deterministic LIVE_MT5 evaluation tick on the currently RUNNING session."""
    rec = await _get_active_session(session)
    if rec is None or rec.state != "RUNNING":
        return None

    now = datetime.now(timezone.utc)
    budget = float(rec.budget_usd)
    risk_pct = float(rec.risk_per_trade_pct)
    max_loss_usd = budget * (float(rec.max_session_loss_pct) / 100.0)

    # 1) Schedule end check -> auto-close all paper positions and complete session
    if rec.scheduled_end and now >= rec.scheduled_end:
        rec.state = "CLOSING"
        close_res = await close_open_paper_trade(
            session, starting_capital=budget, risk_pct=risk_pct, reason="session_end_auto_close"
        )
        rec.state = "COMPLETED"
        rec.ended_at = now
        rec.end_reason = "SCHEDULE_END"
        await session.flush()
        await _append_trace(
            session,
            session_id=rec.id,
            stage="SESSION_LIFECYCLE",
            decision="COMPLETED",
            summary=f"Session #{rec.id} reached scheduled end time. Auto-closed positions & marked COMPLETED.",
            payload={"end_reason": "SCHEDULE_END", "close_result": close_res["detail"]},
        )
        return {"session_id": rec.id, "action": "AUTO_COMPLETED"}

    # 2) Live S3-E evaluation on real MT5 H4/D1 candles
    s3e = await evaluate_s3e_live(session, instrument=rec.instrument, source="mt5")
    portfolio = await get_paper_portfolio(session, starting_capital=budget, risk_pct=risk_pct)
    session_pnl = float(portfolio["realized_pnl_usd"]) + float(portfolio["unrealized_pnl_usd"])

    # 3) Max session loss guardrail
    if session_pnl <= -max_loss_usd:
        rec.kill_flag = True
        rec.state = "CLOSING"
        close_res = await close_open_paper_trade(
            session, starting_capital=budget, risk_pct=risk_pct, reason="max_session_loss"
        )
        rec.state = "COMPLETED"
        rec.ended_at = now
        rec.end_reason = "MAX_SESSION_LOSS"
        await session.flush()
        await _append_trace(
            session,
            session_id=rec.id,
            stage="RISK_ENGINE",
            decision="EMERGENCY_STOP",
            summary=(
                f"Max session loss (-${max_loss_usd:.2f}) breached (P&L ${session_pnl:.2f}). "
                f"Auto-closed all positions & halted Session #{rec.id}."
            ),
            payload={"session_pnl_usd": session_pnl, "max_loss_usd": max_loss_usd, "close_result": close_res["detail"]},
        )
        return {"session_id": rec.id, "action": "MAX_LOSS_STOP"}

    # 4) Execute paper-engine step (respecting kill_flag)
    if rec.kill_flag:
        step_res = {"action": "BLOCKED_BY_KILL_FLAG", "detail": "Kill flag active; new openings blocked."}
    else:
        step_res = await step_paper_engine(
            session,
            starting_capital=budget,
            risk_pct=risk_pct,
            allow_manual_entry=False,
        )

    metrics = s3e.get("metrics") or {}
    trace_payload = {
        "source": "mt5",
        "latest_h4_timestamp": s3e.get("latest_h4_timestamp"),
        "latest_d1_timestamp": s3e.get("latest_d1_timestamp"),
        "s3e_signal": s3e.get("signal"),
        "ai_win_probability": s3e.get("ai_win_probability"),
        "ai_threshold": s3e.get("ai_threshold"),
        "h4_close": metrics.get("h4_close"),
        "h4_donchian20_high": metrics.get("h4_donchian20_high"),
        "d1_close": metrics.get("d1_close"),
        "d1_ema20": metrics.get("d1_ema20"),
        "suggested_stop_loss": metrics.get("suggested_stop_loss"),
        "action": step_res["action"],
        "detail": step_res["detail"],
    }

    stage = "EXECUTION" if step_res["action"] in ("OPENED", "CLOSED", "TRAIL_UPDATED") else "MARKET_SCAN"
    await _append_trace(
        session,
        session_id=rec.id,
        stage=stage,
        decision=step_res["action"],
        summary=f"[{s3e['signal']}] {step_res['detail']}",
        payload=trace_payload,
    )
    return {"session_id": rec.id, "action": step_res["action"]}


async def get_live_inspector_state(session: AsyncSession) -> dict[str, Any]:
    """Return 100% real, source-attributed live MT5 account, S3-E rule checks, candles, and traces."""
    active = await _get_active_session(session)
    latest = active
    if latest is None:
        latest = (
            (await session.execute(select(TradingSessionRecord).order_by(desc(TradingSessionRecord.id)).limit(1)))
            .scalars()
            .first()
        )

    mt5_rec = await _get_latest_mt5_account(session)
    mt5_account = _serialize_mt5_account(mt5_rec)

    # Budget strictly from active/latest session if one exists; otherwise null (never invent a fake balance)
    session_budget = float(active.budget_usd) if active else (float(latest.budget_usd) if latest else None)
    session_risk_pct = float(active.risk_per_trade_pct) if active else (float(latest.risk_per_trade_pct) if latest else None)

    s3e = await evaluate_s3e_live(session, instrument="XAUUSD", source="mt5")
    portfolio = await get_paper_portfolio(
        session,
        starting_capital=session_budget if session_budget is not None else 0.0,
        risk_pct=session_risk_pct if session_risk_pct is not None else 1.0,
    )
    h4_candles = await _load_live_mt5_h4_candles(session, limit=48)

    traces_stmt = select(BotExecutionTraceRecord).order_by(desc(BotExecutionTraceRecord.id)).limit(40)
    traces = list((await session.execute(traces_stmt)).scalars().all())

    metrics = s3e.get("metrics")
    h4_ts = s3e.get("latest_h4_timestamp")
    d1_ts = s3e.get("latest_d1_timestamp")

    # Real, source-attributed rule-by-rule evaluation matrix (no fake states)
    rule_checks: list[dict[str, Any]] = [
        {
            "id": "mt5_account",
            "rule": "MT5 Terminal Connection",
            "status": "PASS" if (mt5_account and mt5_account["is_fresh"]) else ("STALE" if mt5_account else "UNAVAILABLE"),
            "observed": (
                f"{mt5_account['server']} · {mt5_account['trade_mode']} · {mt5_account['currency']} {mt5_account['balance']:,.2f}"
                if mt5_account
                else "No MT5 account snapshot received"
            ),
            "requirement": "MT5 bridge connected (snapshot <= 60s old)",
            "source": mt5_account["source"] if mt5_account else "mt5_bridge (offline)",
            "timestamp_utc": mt5_account["reported_at"] if mt5_account else None,
        },
        {
            "id": "d1_trend",
            "rule": "D1 Macro Trend Filter (Long-Only Guard)",
            "status": "UNAVAILABLE" if not metrics else ("PASS" if metrics["d1_trend_bullish"] else "BLOCK"),
            "observed": (
                f"D1 Close ${metrics['d1_close']:.2f} vs EMA(20) ${metrics['d1_ema20']:.2f} "
                f"({metrics['d1_close'] - metrics['d1_ema20']:+.2f})"
                if metrics
                else "Insufficient completed D1 candles"
            ),
            "requirement": "Completed D1 Close > D1 EMA(20)",
            "source": f"market_candles (1d · {s3e['source']})",
            "timestamp_utc": d1_ts,
        },
        {
            "id": "h4_breakout",
            "rule": "H4 Donchian(20) Breakout Trigger",
            "status": (
                "UNAVAILABLE"
                if not metrics
                else ("PASS" if metrics["h4_close"] > metrics["h4_donchian20_high"] else "WAIT")
            ),
            "observed": (
                f"H4 Close ${metrics['h4_close']:.2f} vs 20-Bar High ${metrics['h4_donchian20_high']:.2f} "
                f"({metrics['h4_close'] - metrics['h4_donchian20_high']:+.2f})"
                if metrics
                else "Insufficient completed H4 candles"
            ),
            "requirement": "Completed H4 Close > Prior 20-Bar High",
            "source": f"market_candles (4h · {s3e['source']})",
            "timestamp_utc": h4_ts,
        },
        {
            "id": "ai_metalabel",
            "rule": "AI Meta-Labeler Filter (S3-E Logistic)",
            "status": (
                "UNAVAILABLE"
                if s3e.get("ai_win_probability") is None
                else ("PASS" if s3e["ai_approved"] else "BLOCK")
            ),
            "observed": (
                f"P(win) = {s3e['ai_win_probability'] * 100:.1f}%"
                if s3e.get("ai_win_probability") is not None
                else "No probability computed"
            ),
            "requirement": f"P(win) >= {s3e['ai_threshold'] * 100:.1f}% (causal base rate)",
            "source": "s3e_live_evaluator (H4/D1 features)",
            "timestamp_utc": h4_ts,
        },
        {
            "id": "session_guard",
            "rule": "Session Lifecycle & Kill Flags",
            "status": "PASS" if (active and active.state == "RUNNING" and not active.kill_flag) else "WAIT",
            "observed": (
                f"Session #{active.id} {active.state} · Kill Flag {'ON' if active.kill_flag else 'OFF'}"
                if active
                else "No active session (IDLE)"
            ),
            "requirement": "Active session RUNNING & Kill Flag OFF",
            "source": "trading_sessions (PostgreSQL)",
            "timestamp_utc": active.started_at.isoformat() if (active and active.started_at) else None,
        },
        {
            "id": "risk_sizing",
            "rule": "ATR Stop-Loss & Exposure Sizing",
            "status": "PASS" if metrics else "UNAVAILABLE",
            "observed": (
                f"2.0× ATR(14) = ${metrics['initial_risk_pts']:.2f}/oz · Proposed SL ${metrics['suggested_stop_loss']:.2f}"
                if metrics
                else "No ATR(14) available"
            ),
            "requirement": "ATR stop clamped [$1.50, $120.00] · Max hold 30 H4 bars",
            "source": f"market_candles (4h · {s3e['source']})",
            "timestamp_utc": h4_ts,
        },
    ]

    return {
        "mt5_account": mt5_account,
        "active_session": _serialize_session(active) if active else None,
        "latest_session": _serialize_session(latest) if latest else None,
        "rule_checks": rule_checks,
        "s3e_live": s3e,
        "portfolio": portfolio,
        "h4_candles": h4_candles,
        "traces": [_serialize_trace(t) for t in traces],
        "risk_profiles": RISK_PROFILES,
    }
