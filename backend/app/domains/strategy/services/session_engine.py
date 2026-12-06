"""Autonomous Demo Trading Session Manager & Live Execution Trace Engine (Baseline v1.1).

Implements the 6-stage logical chain (Signal -> Session Check -> Risk Assessment ->
Intent Recorded -> Simulated Fill -> Position Reconciliation) with:
  - One active session at a time (Decision 15).
  - Three versioned risk profiles: Conservative, Balanced, Aggressive (change risk params only).
  - Automatic session closure when scheduled_end or max_session_loss_pct is breached.
  - Two kill controls: Stop Bot (graceful close-all) and Emergency Stop (immediate close-all + kill flag).
  - Append-only `bot_execution_traces` powering the Live AI Bot Execution Inspector UI.
  - Strictly DEMO / SIMULATION scope only — never submits real-money broker orders.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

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


class SessionEngineError(ValueError):
    """Raised when a session transition violates Baseline v1.1 rules."""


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
    consent_acknowledged: bool = True,
) -> dict[str, Any]:
    """Validate and start a new autonomous DEMO trading session (Baseline v1.1)."""
    if not consent_acknowledged:
        raise SessionEngineError("Demo simulation consent acknowledgement is required to start a session.")
    if risk_profile not in RISK_PROFILES:
        raise SessionEngineError(f"Unsupported risk_profile '{risk_profile}'. Choose Conservative, Balanced, or Aggressive.")
    if duration_minutes < 1 or duration_minutes > 1440:
        raise SessionEngineError("duration_minutes must be between 1 and 1440.")

    existing = await _get_active_session(session)
    if existing is not None:
        raise SessionEngineError(
            f"Session #{existing.id} is already {existing.state}. Stop it before starting a new session."
        )

    prof = RISK_PROFILES[risk_profile]
    now = datetime.now(timezone.utc)
    end_dt = now + timedelta(minutes=duration_minutes)

    snapshot = {
        "mode": "MODE_2_PLATFORM",
        "strategy_id": "s3_e_long_only_h4_ai_metalabel",
        "instrument": "XAUUSD",
        "risk_profile": risk_profile,
        "budget_usd": round(budget_usd, 2),
        "risk_per_trade_pct": prof["risk_per_trade_pct"],
        "max_session_loss_pct": prof["max_session_loss_pct"],
        "end_policy": "CLOSE_ALL",
        "duration_minutes": duration_minutes,
        "demo_scope_only": True,
        "consent_acknowledged": True,
    }

    rec = TradingSessionRecord(
        strategy_id="s3_e_long_only_h4_ai_metalabel",
        instrument="XAUUSD",
        mode="MODE_2_PLATFORM",
        risk_profile=risk_profile,
        budget_usd=Decimal(f"{budget_usd:.2f}"),
        risk_per_trade_pct=Decimal(f"{prof['risk_per_trade_pct']:.3f}"),
        max_session_loss_pct=Decimal(f"{prof['max_session_loss_pct']:.3f}"),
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
            f"Started Autonomous Demo Session #{rec.id} ({risk_profile} · ${budget_usd:,.0f} · "
            f"{duration_minutes}m · End Policy: CLOSE_ALL)."
        ),
        payload=snapshot,
    )

    # Immediately execute first evaluation tick so Inspector shows live pipeline right away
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


async def tick_active_session(session: AsyncSession) -> dict[str, Any] | None:
    """Run one autonomous 6-stage evaluation tick on the currently RUNNING session."""
    rec = await _get_active_session(session)
    if rec is None or rec.state != "RUNNING":
        return None

    now = datetime.now(timezone.utc)
    budget = float(rec.budget_usd)
    risk_pct = float(rec.risk_per_trade_pct)
    max_loss_usd = budget * (float(rec.max_session_loss_pct) / 100.0)

    # 1) Check schedule end time -> auto-close all positions and complete session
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

    # 2) Run S3-E Market Scan + AI Meta-Labeler + Portfolio check
    s3e = await evaluate_s3e_live(session, instrument=rec.instrument, source="mt5")
    portfolio = await get_paper_portfolio(session, starting_capital=budget, risk_pct=risk_pct)
    session_pnl = float(portfolio["realized_pnl_usd"]) + float(portfolio["unrealized_pnl_usd"])

    # 3) Check max session loss guardrail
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
                f"Max session loss limit (-${max_loss_usd:.2f}) breached (P&L ${session_pnl:.2f}). "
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

    # 5) Record rich structured trace for the Live AI Bot Execution Inspector
    metrics = s3e.get("metrics") or {}
    trace_payload = {
        "pipeline": {
            "1_market_scan": {
                "instrument": rec.instrument,
                "h4_close": metrics.get("h4_close"),
                "h4_donchian20_high": metrics.get("h4_donchian20_high"),
                "d1_close": metrics.get("d1_close"),
                "d1_ema20": metrics.get("d1_ema20"),
                "d1_trend_bullish": metrics.get("d1_trend_bullish"),
                "h4_rsi14": metrics.get("h4_rsi14"),
                "h4_atr14": metrics.get("h4_atr14"),
            },
            "2_ai_meta_labeler": {
                "p_win": s3e.get("ai_win_probability"),
                "cutoff": s3e.get("ai_threshold"),
                "approved": s3e.get("ai_approved"),
                "signal": s3e.get("signal"),
            },
            "3_session_gate": {
                "session_id": rec.id,
                "state": rec.state,
                "kill_flag": rec.kill_flag,
                "remaining_sec": max(0, int((rec.scheduled_end - now).total_seconds())),
            },
            "4_risk_engine": {
                "risk_profile": rec.risk_profile,
                "budget_usd": budget,
                "risk_per_trade_pct": risk_pct,
                "max_loss_usd": round(max_loss_usd, 2),
                "current_session_pnl_usd": round(session_pnl, 2),
                "suggested_stop_loss": metrics.get("suggested_stop_loss"),
                "initial_risk_pts": metrics.get("initial_risk_pts"),
            },
            "5_execution_gateway": {
                "mode": "DEMO_PAPER_SIMULATION",
                "action": step_res["action"],
                "detail": step_res["detail"],
            },
            "6_reconcile": {
                "open_positions": len(portfolio["open_positions"]),
                "equity_usd": portfolio["equity_usd"],
                "mark_bid": portfolio["mark_bid"],
            },
        }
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
    """Return full real-time state for the Shared-Screen / DevTools Bot Execution Inspector."""
    active = await _get_active_session(session)
    latest = active
    if latest is None:
        latest = (
            (await session.execute(select(TradingSessionRecord).order_by(desc(TradingSessionRecord.id)).limit(1)))
            .scalars()
            .first()
        )

    budget = float(latest.budget_usd) if latest else 10000.0
    risk_pct = float(latest.risk_per_trade_pct) if latest else 1.0

    s3e = await evaluate_s3e_live(session, instrument="XAUUSD", source="mt5")
    portfolio = await get_paper_portfolio(session, starting_capital=budget, risk_pct=risk_pct)

    traces_stmt = select(BotExecutionTraceRecord).order_by(desc(BotExecutionTraceRecord.id)).limit(40)
    traces = list((await session.execute(traces_stmt)).scalars().all())

    metrics = s3e.get("metrics") or {}
    pipeline_stages = [
        {
            "step": 1,
            "id": "MARKET_SCAN",
            "label": "Market Scan (MT5)",
            "status": "PASS" if metrics else "WAIT",
            "value": f"H4 ${metrics.get('h4_close', '—')} · D1 {'BULL' if metrics.get('d1_trend_bullish') else 'BEAR'}",
        },
        {
            "step": 2,
            "id": "AI_META",
            "label": "AI Meta-Labeler",
            "status": "PASS" if s3e.get("ai_approved") else "BLOCK",
            "value": (
                f"P(win) {s3e['ai_win_probability'] * 100:.1f}% >= {s3e['ai_threshold'] * 100:.1f}%"
                if s3e.get("ai_win_probability") is not None
                else "No score"
            ),
        },
        {
            "step": 3,
            "id": "SESSION_GATE",
            "label": "Session Manager",
            "status": "PASS" if (active and active.state == "RUNNING" and not active.kill_flag) else "WAIT",
            "value": f"{active.state} (#{active.id})" if active else "IDLE · NO ACTIVE SESSION",
        },
        {
            "step": 4,
            "id": "RISK_ENGINE",
            "label": "Risk Engine",
            "status": "PASS" if (metrics and (not active or not active.kill_flag)) else "WAIT",
            "value": f"{risk_pct:.1f}% risk · SL ${metrics.get('suggested_stop_loss', '—')}",
        },
        {
            "step": 5,
            "id": "EXECUTION",
            "label": "Execution Gateway",
            "status": "PASS" if s3e.get("signal") == "BUY_TRIGGER" else "HOLD",
            "value": s3e.get("signal", "HOLD"),
        },
        {
            "step": 6,
            "id": "RECONCILE",
            "label": "Reconciler (Demo)",
            "status": "PASS",
            "value": f"{len(portfolio['open_positions'])} open · ${portfolio['equity_usd']:,.2f}",
        },
    ]

    return {
        "active_session": _serialize_session(active) if active else None,
        "latest_session": _serialize_session(latest) if latest else None,
        "pipeline_stages": pipeline_stages,
        "s3e_live": s3e,
        "portfolio": portfolio,
        "traces": [_serialize_trace(t) for t in traces],
        "risk_profiles": RISK_PROFILES,
    }
