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

from app.domains.market_data.models.candle_record import MarketCandleRecord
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
    risk_per_trade_pct: float | None = None,
    max_session_loss_pct: float | None = None,
    execution_mode: str = "LIVE_MT5",
    consent_acknowledged: bool = True,
) -> dict[str, Any]:
    """Validate and start a new autonomous DEMO trading session (Baseline v1.1)."""
    if not consent_acknowledged:
        raise SessionEngineError("Demo simulation consent acknowledgement is required to start a session.")
    if risk_profile != "Custom" and risk_profile not in RISK_PROFILES:
        raise SessionEngineError(
            f"Unsupported risk_profile '{risk_profile}'. Choose Conservative, Balanced, Aggressive, or Custom."
        )
    if duration_minutes < 1 or duration_minutes > 1440:
        raise SessionEngineError("duration_minutes must be between 1 and 1440.")
    if execution_mode not in ("LIVE_MT5", "REPLAY_DEMO"):
        raise SessionEngineError("execution_mode must be LIVE_MT5 or REPLAY_DEMO.")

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
        "mode": execution_mode,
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
        "replay_cursor": 30,
    }

    rec = TradingSessionRecord(
        strategy_id="s3_e_long_only_h4_ai_metalabel",
        instrument="XAUUSD",
        mode=execution_mode,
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
            f"Started Autonomous {execution_mode} Session #{rec.id} ({risk_profile} · ${budget_usd:,.0f} · "
            f"Risk {eff_risk_pct:.2f}% · Max Loss {eff_max_loss_pct:.1f}% · {duration_minutes}m)."
        ),
        payload=snapshot,
    )

    # Immediately execute first evaluation tick so Live Studio shows real action right away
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


async def _load_mt5_replay_candles(session: AsyncSession, limit: int = 250) -> list[dict[str, Any]]:
    """Load real stored MT5 15m XAUUSD candles in chronological order for live studio & replay."""
    stmt = (
        select(MarketCandleRecord)
        .where(
            MarketCandleRecord.instrument == "XAUUSD",
            MarketCandleRecord.timeframe == "15m",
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
        }
        for r in rows
    ]


async def _tick_replay_demo_session(
    session: AsyncSession,
    rec: TradingSessionRecord,
    budget: float,
    risk_pct: float,
    max_loss_usd: float,
) -> dict[str, Any]:
    """Advance 1 real MT5 candle in REPLAY_DEMO mode and autonomously OPEN / HOLD / TRAIL / CLOSE."""
    candles = await _load_mt5_replay_candles(session, limit=250)
    if len(candles) < 35:
        return {"session_id": rec.id, "action": "NO_DATA"}

    snap = dict(rec.config_snapshot or {})
    cursor = int(snap.get("replay_cursor", 30))
    if cursor >= len(candles):
        cursor = 30
    window = candles[: cursor + 1]
    cur = window[-1]
    prior10 = window[-11:-1]
    don10_high = max(c["high"] for c in prior10)
    closes = [c["close"] for c in window]
    ema20 = sum(closes[-20:]) / min(20, len(closes))
    trs = [
        max(
            window[i]["high"] - window[i]["low"],
            abs(window[i]["high"] - window[i - 1]["close"]),
            abs(window[i]["low"] - window[i - 1]["close"]),
        )
        for i in range(max(1, len(window) - 14), len(window))
    ]
    atr14 = max(sum(trs) / max(len(trs), 1), 1.5)
    # Wilder-approx RSI(14)
    diffs = [closes[i] - closes[i - 1] for i in range(max(1, len(closes) - 14), len(closes))]
    avg_g = sum(max(d, 0.0) for d in diffs) / max(len(diffs), 1)
    avg_l = sum(max(-d, 0.0) for d in diffs) / max(len(diffs), 1)
    rsi14 = 100.0 if avg_l == 0 else (100.0 - 100.0 / (1.0 + avg_g / avg_l))

    trend_bull = cur["close"] > ema20
    brk_str = (cur["close"] - don10_high) / atr14
    z = -0.20 + 0.35 * max(-2.0, min(3.0, brk_str)) + 0.25 * (1.0 if trend_bull else -1.0) + 0.15 * ((rsi14 - 50.0) / 50.0)
    ai_prob = round(1.0 / (1.0 + (2.718281828 ** (-max(-10.0, min(10.0, z))))), 4)
    ai_approved = ai_prob >= 0.402

    mark_bid = cur["close"]
    mark_ask = round(mark_bid + 0.30, 2)
    now = datetime.now(timezone.utc)

    open_pos = (
        (await session.execute(select(PaperTradeRecord).where(PaperTradeRecord.status == "OPEN").limit(1)))
        .scalars()
        .first()
    )

    action = "HOLD"
    cursor_target = "BTN_HOLD"
    detail = f"Scanning real MT5 bar {cur['timestamp'][5:16]} (${mark_bid:.2f}) — waiting for breakout above ${don10_high:.2f}."

    if open_pos is not None:
        entry = float(open_pos.entry_price)
        trail = float(open_pos.trailing_stop)
        risk_pts = max(float(open_pos.initial_risk_pts), 0.5)
        lots = float(open_pos.lots)
        tp_level = round(entry + 2.0 * risk_pts, 2)

        if cur["low"] <= trail:
            exit_px = min(cur["open"], trail) if cur["open"] <= trail else trail
            diff = exit_px - entry
            realized_r = diff / risk_pts
            realized_pnl = diff * lots * 100.0
            open_pos.status = "CLOSED"
            open_pos.exit_price = Decimal(f"{exit_px:.5f}")
            open_pos.exit_time = now
            open_pos.exit_reason = "replay_trailing_stop"
            open_pos.realized_pnl_usd = Decimal(f"{realized_pnl:.2f}")
            open_pos.realized_r = Decimal(f"{realized_r:.4f}")
            action = "CLOSED"
            cursor_target = "BTN_CLOSE"
            detail = f"AI auto-closed BUY at trailing stop ${exit_px:.2f} ({realized_r:+.2f}R / ${realized_pnl:+.2f})."
        elif cur["high"] >= tp_level:
            diff = tp_level - entry
            realized_r = diff / risk_pts
            realized_pnl = diff * lots * 100.0
            open_pos.status = "CLOSED"
            open_pos.exit_price = Decimal(f"{tp_level:.5f}")
            open_pos.exit_time = now
            open_pos.exit_reason = "replay_take_profit_2R"
            open_pos.realized_pnl_usd = Decimal(f"{realized_pnl:.2f}")
            open_pos.realized_r = Decimal(f"{realized_r:.4f}")
            action = "CLOSED"
            cursor_target = "BTN_CLOSE"
            detail = f"AI hit +2.0R Take-Profit at ${tp_level:.2f} (+${realized_pnl:.2f} realized profit!)."
        else:
            new_trail = round(cur["close"] - 1.5 * atr14, 2)
            unr_pnl = (mark_bid - entry) * lots * 100.0
            if new_trail > trail:
                open_pos.trailing_stop = Decimal(f"{new_trail:.5f}")
                action = "TRAIL_UPDATED"
                cursor_target = "BTN_TRAIL"
                detail = f"AI tightened Chandelier SL to ${new_trail:.2f} (Live P&L: {unr_pnl:+.2f} USD)."
            else:
                action = "HOLD"
                cursor_target = "BTN_HOLD"
                detail = f"AI holding BUY {lots:.2f} lots @ ${entry:.2f} (Mark ${mark_bid:.2f} · P&L {unr_pnl:+.2f} USD · SL ${trail:.2f})."
    elif not rec.kill_flag and trend_bull and cur["close"] > don10_high and ai_approved:
        risk_pts = round(max(1.8 * atr14, 2.5), 2)
        risk_usd = max(10.0, budget * (risk_pct / 100.0))
        lots = max(0.01, round(risk_usd / (risk_pts * 100.0), 2))
        sl = round(mark_ask - risk_pts, 2)
        tp = round(mark_ask + 2.0 * risk_pts, 2)
        new_trade = PaperTradeRecord(
            strategy_id="s3_e_replay_demo",
            instrument="XAUUSD",
            side="BUY",
            status="OPEN",
            entry_price=Decimal(f"{mark_ask:.5f}"),
            stop_loss=Decimal(f"{sl:.5f}"),
            trailing_stop=Decimal(f"{sl:.5f}"),
            initial_risk_pts=Decimal(f"{risk_pts:.5f}"),
            lots=Decimal(f"{lots:.4f}"),
            risk_usd=Decimal(f"{risk_usd:.2f}"),
            ai_win_prob=Decimal(f"{ai_prob:.4f}"),
            entry_time=now,
            notes=f"Auto AI Replay BUY on MT5 bar {cur['timestamp']} (TP ${tp:.2f})",
        )
        session.add(new_trade)
        action = "OPENED"
        cursor_target = "BTN_BUY"
        detail = f"AI auto-opened BUY {lots:.2f} lots @ ${mark_ask:.2f} · SL ${sl:.2f} · TP ${tp:.2f} (AI P(win) {ai_prob*100:.1f}%)."

    # Advance replay cursor & persist snapshot
    snap["replay_cursor"] = cursor + 1 if (cursor + 1) < len(candles) else 30
    snap["replay_mark_bid"] = mark_bid
    snap["replay_mark_ask"] = mark_ask
    snap["replay_bar_ts"] = cur["timestamp"]
    snap["replay_don_high"] = round(don10_high, 2)
    snap["replay_ema20"] = round(ema20, 2)
    snap["replay_rsi14"] = round(rsi14, 1)
    snap["replay_atr14"] = round(atr14, 2)
    snap["replay_ai_prob"] = ai_prob
    snap["last_cursor_target"] = cursor_target
    snap["last_action"] = action
    snap["last_detail"] = detail
    rec.config_snapshot = snap
    await session.flush()

    stage = "EXECUTION" if action in ("OPENED", "CLOSED", "TRAIL_UPDATED") else "MARKET_SCAN"
    await _append_trace(
        session,
        session_id=rec.id,
        stage=stage,
        decision=action,
        summary=detail,
        payload={
            "mode": "REPLAY_DEMO",
            "cursor_target": cursor_target,
            "bar_index": cursor,
            "bar_timestamp": cur["timestamp"],
            "price": mark_bid,
            "donchian_high": round(don10_high, 2),
            "ema20": round(ema20, 2),
            "rsi14": round(rsi14, 1),
            "atr14": round(atr14, 2),
            "ai_prob": ai_prob,
            "action": action,
            "detail": detail,
        },
    )
    return {"session_id": rec.id, "action": action, "cursor_target": cursor_target}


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

    # 1b) If REPLAY_DEMO mode, step 1 real MT5 historical candle bar
    if rec.mode == "REPLAY_DEMO":
        return await _tick_replay_demo_session(session, rec, budget, risk_pct, max_loss_usd)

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

    all_candles = await _load_mt5_replay_candles(session, limit=250)
    is_replay = active is not None and active.mode == "REPLAY_DEMO"
    snap = dict((active.config_snapshot if active else (latest.config_snapshot if latest else {})) or {})
    if is_replay and all_candles:
        cur_idx = min(len(all_candles), max(30, int(snap.get("replay_cursor", 30))))
        chart_candles = all_candles[max(0, cur_idx - 42) : cur_idx]
        # Override unrealized P&L & equity against current replay bar mark price so balance ticks live!
        replay_bid = float(snap.get("replay_mark_bid", chart_candles[-1]["close"]))
        portfolio["mark_bid"] = replay_bid
        portfolio["mark_ask"] = round(replay_bid + 0.30, 2)
        unr_total = 0.0
        for op in portfolio["open_positions"]:
            diff = replay_bid - float(op["entry_price"])
            op["unrealized_r"] = round(diff / max(float(op["initial_risk_pts"]), 0.01), 4)
            op["unrealized_pnl_usd"] = round(diff * float(op["lots"]) * 100.0, 2)
            unr_total += op["unrealized_pnl_usd"]
        portfolio["unrealized_pnl_usd"] = round(unr_total, 2)
        portfolio["equity_usd"] = round(budget + float(portfolio["realized_pnl_usd"]) + unr_total, 2)
    else:
        chart_candles = all_candles[-42:]

    return {
        "active_session": _serialize_session(active) if active else None,
        "latest_session": _serialize_session(latest) if latest else None,
        "pipeline_stages": pipeline_stages,
        "s3e_live": s3e,
        "portfolio": portfolio,
        "chart_candles": chart_candles,
        "studio_cursor": {
            "target": snap.get("last_cursor_target", "BTN_HOLD"),
            "action": snap.get("last_action", "HOLD"),
            "detail": snap.get("last_detail", s3e.get("reason", "Monitoring XAUUSD live feed...")),
            "mode": active.mode if active else "LIVE_MT5",
            "don_high": snap.get("replay_don_high") if is_replay else metrics.get("h4_donchian20_high"),
            "ema20": snap.get("replay_ema20") if is_replay else metrics.get("d1_ema20"),
            "rsi14": snap.get("replay_rsi14") if is_replay else metrics.get("h4_rsi14"),
            "atr14": snap.get("replay_atr14") if is_replay else metrics.get("h4_atr14"),
            "ai_prob": snap.get("replay_ai_prob") if is_replay else s3e.get("ai_win_probability"),
        },
        "traces": [_serialize_trace(t) for t in traces],
        "risk_profiles": RISK_PROFILES,
    }
