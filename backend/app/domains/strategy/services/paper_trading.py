"""Live read-only Paper-Trading Engine for Stage S3-E (Long-Only H4/D1 + AI Meta-Labeler).

Persists simulated paper positions and closed trade history in PostgreSQL (`paper_trades`),
tracks live unrealized P&L against real MT5 XAUUSD quotes, updates monotonic Chandelier trailing
stops, and enforces 5-day max hold caps. Strictly read-only — never submits broker orders.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_data.models.quote_record import MarketQuoteRecord
from app.domains.strategy.models.paper_trade import PaperTradeRecord
from app.domains.strategy.services.s3e_live_evaluator import evaluate_s3e_live

MAX_HOLD_SECONDS = 5 * 86400  # 30 H4 bars = 5 trading days
OZ_PER_LOT = 100.0


async def _get_latest_mt5_quote(session: AsyncSession, instrument: str = "XAUUSD") -> tuple[float | None, float | None, datetime | None]:
    stmt = (
        select(MarketQuoteRecord)
        .where(MarketQuoteRecord.instrument == instrument)
        .order_by(desc(MarketQuoteRecord.timestamp))
        .limit(1)
    )
    row = (await session.execute(stmt)).scalars().first()
    if row is None:
        return None, None, None
    return float(row.bid), float(row.ask), row.timestamp


def _resolve_mark_prices(
    bid: float | None,
    ask: float | None,
    quote_dt: datetime | None,
    s3e: dict[str, Any],
) -> tuple[float | None, float | None, str | None, str]:
    """Return real mark prices without inventing synthetic spreads.

    Uses live MT5 quote if at least as fresh as the latest H4 candle; otherwise falls back to
    the real H4 completed Bid close (setting mark_ask = mark_bid with explicit source attribution).
    """
    metrics = s3e.get("metrics")
    h4_close = float(metrics["h4_close"]) if metrics else None
    h4_ts_str = s3e.get("latest_h4_timestamp")
    h4_dt = datetime.fromisoformat(h4_ts_str) if isinstance(h4_ts_str, str) else None

    quote_is_fresher = (
        bid is not None
        and quote_dt is not None
        and (h4_dt is None or quote_dt >= h4_dt)
    )
    if quote_is_fresher:
        return bid, ask, quote_dt.isoformat() if quote_dt else None, "market_quotes (live mt5 tick)"

    if h4_close is not None:
        return h4_close, None, h4_ts_str, "market_candles (4h bid close · quote stale/absent)"
    return bid, ask, quote_dt.isoformat() if quote_dt else None, "unavailable"


def _serialize_trade(t: PaperTradeRecord, current_bid: float | None = None) -> dict[str, Any]:
    entry = float(t.entry_price)
    risk_pts = max(float(t.initial_risk_pts), 0.01)
    lots = float(t.lots)
    unrealized_pnl_usd: float | None = None
    unrealized_r: float | None = None
    if t.status == "OPEN" and current_bid is not None:
        diff = current_bid - entry
        unrealized_r = round(diff / risk_pts, 4)
        unrealized_pnl_usd = round(diff * lots * OZ_PER_LOT, 2)

    return {
        "id": t.id,
        "strategy_id": t.strategy_id,
        "instrument": t.instrument,
        "side": t.side,
        "status": t.status,
        "entry_price": round(entry, 2),
        "stop_loss": round(float(t.stop_loss), 2),
        "trailing_stop": round(float(t.trailing_stop), 2),
        "initial_risk_pts": round(risk_pts, 2),
        "lots": round(lots, 2),
        "risk_usd": round(float(t.risk_usd), 2),
        "ai_win_prob": round(float(t.ai_win_prob), 4) if t.ai_win_prob is not None else None,
        "entry_time": t.entry_time.isoformat() if t.entry_time else None,
        "exit_price": round(float(t.exit_price), 2) if t.exit_price is not None else None,
        "exit_time": t.exit_time.isoformat() if t.exit_time else None,
        "exit_reason": t.exit_reason,
        "realized_pnl_usd": round(float(t.realized_pnl_usd), 2) if t.realized_pnl_usd is not None else None,
        "realized_r": round(float(t.realized_r), 4) if t.realized_r is not None else None,
        "unrealized_pnl_usd": unrealized_pnl_usd,
        "unrealized_r": unrealized_r,
        "notes": t.notes,
    }


async def get_paper_portfolio(
    session: AsyncSession,
    *,
    starting_capital: float = 10000.0,
    risk_pct: float = 1.0,
) -> dict[str, Any]:
    bid, ask, quote_dt = await _get_latest_mt5_quote(session)
    s3e = await evaluate_s3e_live(session, instrument="XAUUSD", source="mt5")

    mark_bid, mark_ask, quote_ts, mark_source = _resolve_mark_prices(bid, ask, quote_dt, s3e)

    rows = list(
        (await session.execute(select(PaperTradeRecord).order_by(desc(PaperTradeRecord.entry_time)))).scalars().all()
    )
    open_rows = [r for r in rows if r.status == "OPEN"]
    closed_rows = [r for r in rows if r.status == "CLOSED"]

    realized_pnl = sum(float(r.realized_pnl_usd or 0) for r in closed_rows)
    realized_r_total = sum(float(r.realized_r or 0) for r in closed_rows)
    wins = [r for r in closed_rows if float(r.realized_pnl_usd or 0) > 0]
    gross_win = sum(float(r.realized_pnl_usd or 0) for r in wins)
    gross_loss = sum(-float(r.realized_pnl_usd or 0) for r in closed_rows if float(r.realized_pnl_usd or 0) < 0)
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 else (None if gross_win == 0 else 99.99)

    open_serialized = [_serialize_trade(r, current_bid=mark_bid) for r in open_rows]
    unrealized_pnl = sum(float(item["unrealized_pnl_usd"] or 0.0) for item in open_serialized)
    equity = round(starting_capital + realized_pnl + unrealized_pnl, 2)

    return {
        "execution_mode": "PAPER_SIMULATION_ONLY",
        "starting_capital_usd": round(starting_capital, 2),
        "risk_pct": round(risk_pct, 2),
        "equity_usd": equity,
        "realized_pnl_usd": round(realized_pnl, 2),
        "unrealized_pnl_usd": round(unrealized_pnl, 2),
        "realized_r_total": round(realized_r_total, 4),
        "closed_trades_count": len(closed_rows),
        "win_rate_pct": round((len(wins) / len(closed_rows)) * 100.0, 1) if closed_rows else 0.0,
        "profit_factor": profit_factor,
        "mark_bid": mark_bid,
        "mark_ask": mark_ask,
        "mark_source": mark_source,
        "quote_timestamp": quote_ts,
        "s3e_signal": s3e["signal"],
        "s3e_reason": s3e["reason"],
        "s3e_ai_prob": s3e["ai_win_probability"],
        "open_positions": open_serialized,
        "closed_trades": [_serialize_trade(r) for r in closed_rows[:50]],
    }


async def step_paper_engine(
    session: AsyncSession,
    *,
    starting_capital: float = 10000.0,
    risk_pct: float = 1.0,
    allow_manual_entry: bool = False,
) -> dict[str, Any]:
    """Run one deterministic live paper-trading evaluation step on MT5 data."""
    bid, ask, quote_dt = await _get_latest_mt5_quote(session)
    s3e = await evaluate_s3e_live(session, instrument="XAUUSD", source="mt5")
    metrics = s3e.get("metrics")
    if metrics is None:
        return {"action": "NO_DATA", "detail": s3e["reason"], "portfolio": await get_paper_portfolio(session, starting_capital=starting_capital, risk_pct=risk_pct)}

    mark_bid_opt, mark_ask_opt, _, _ = _resolve_mark_prices(bid, ask, quote_dt, s3e)
    mark_bid = mark_bid_opt if mark_bid_opt is not None else float(metrics["h4_close"])
    mark_ask = mark_ask_opt if mark_ask_opt is not None else mark_bid
    now = datetime.now(timezone.utc)

    open_pos = (
        (await session.execute(select(PaperTradeRecord).where(PaperTradeRecord.status == "OPEN").limit(1)))
        .scalars()
        .first()
    )

    action = "HOLD"
    detail = "No state change."

    if open_pos is not None:
        # 1) Check stop-loss / trail hit or 5-day max hold cap
        trail = float(open_pos.trailing_stop)
        held_sec = (now - open_pos.entry_time).total_seconds() if open_pos.entry_time else 0.0
        exit_reason: str | None = None
        if mark_bid <= trail:
            exit_reason = "trailing_stop_hit"
        elif held_sec >= MAX_HOLD_SECONDS:
            exit_reason = "max_hold_5d_cap"

        if exit_reason is not None:
            entry = float(open_pos.entry_price)
            risk_pts = max(float(open_pos.initial_risk_pts), 0.01)
            lots = float(open_pos.lots)
            diff = mark_bid - entry
            realized_r = diff / risk_pts
            realized_pnl = diff * lots * OZ_PER_LOT
            open_pos.status = "CLOSED"
            open_pos.exit_price = Decimal(f"{mark_bid:.5f}")
            open_pos.exit_time = now
            open_pos.exit_reason = exit_reason
            open_pos.realized_pnl_usd = Decimal(f"{realized_pnl:.2f}")
            open_pos.realized_r = Decimal(f"{realized_r:.4f}")
            action = "CLOSED"
            detail = f"Closed paper BUY at ${mark_bid:.2f} ({exit_reason}, {realized_r:+.2f}R / ${realized_pnl:+.2f})."
        else:
            # Update monotonic Chandelier trail upward only
            cand_trail = round(mark_bid - float(metrics["initial_risk_pts"]), 2)
            if cand_trail > trail:
                open_pos.trailing_stop = Decimal(f"{cand_trail:.5f}")
                action = "TRAIL_UPDATED"
                detail = f"Raised Chandelier trailing stop to ${cand_trail:.2f}."
    else:
        should_open = (s3e["signal"] == "BUY_TRIGGER") or allow_manual_entry
        if should_open:
            risk_pts = max(float(metrics["initial_risk_pts"]), 1.50)
            risk_usd = max(10.0, starting_capital * (risk_pct / 100.0))
            lots = max(0.01, round(risk_usd / (risk_pts * OZ_PER_LOT), 2))
            sl = round(mark_ask - risk_pts, 2)
            new_trade = PaperTradeRecord(
                strategy_id="s3_e_long_only_h4_ai_metalabel",
                instrument="XAUUSD",
                side="BUY",
                status="OPEN",
                entry_price=Decimal(f"{mark_ask:.5f}"),
                stop_loss=Decimal(f"{sl:.5f}"),
                trailing_stop=Decimal(f"{sl:.5f}"),
                initial_risk_pts=Decimal(f"{risk_pts:.5f}"),
                lots=Decimal(f"{lots:.4f}"),
                risk_usd=Decimal(f"{risk_usd:.2f}"),
                ai_win_prob=Decimal(f"{s3e['ai_win_probability']:.4f}") if s3e["ai_win_probability"] is not None else None,
                entry_time=now,
                notes="Auto S3-E BUY trigger" if s3e["signal"] == "BUY_TRIGGER" else "Manual paper simulation entry (S3-E risk rules)",
            )
            session.add(new_trade)
            action = "OPENED"
            detail = f"Opened paper BUY {lots:.2f} lots at ${mark_ask:.2f} · SL ${sl:.2f} (1R = ${risk_usd:.2f})."
        else:
            detail = f"Standing aside ({s3e['signal']}): {s3e['reason']}"

    await session.flush()
    portfolio = await get_paper_portfolio(session, starting_capital=starting_capital, risk_pct=risk_pct)
    return {"action": action, "detail": detail, "portfolio": portfolio}


async def close_open_paper_trade(
    session: AsyncSession,
    *,
    starting_capital: float = 10000.0,
    risk_pct: float = 1.0,
    reason: str = "manual_close",
) -> dict[str, Any]:
    bid, ask, quote_dt = await _get_latest_mt5_quote(session)
    s3e = await evaluate_s3e_live(session, instrument="XAUUSD", source="mt5")
    mark_bid, _, _, _ = _resolve_mark_prices(bid, ask, quote_dt, s3e)

    open_pos = (
        (await session.execute(select(PaperTradeRecord).where(PaperTradeRecord.status == "OPEN").limit(1)))
        .scalars()
        .first()
    )
    if open_pos is None or mark_bid is None:
        return {"action": "NONE", "detail": "No open paper position to close.", "portfolio": await get_paper_portfolio(session, starting_capital=starting_capital, risk_pct=risk_pct)}

    entry = float(open_pos.entry_price)
    risk_pts = max(float(open_pos.initial_risk_pts), 0.01)
    lots = float(open_pos.lots)
    diff = mark_bid - entry
    realized_r = diff / risk_pts
    realized_pnl = diff * lots * OZ_PER_LOT

    open_pos.status = "CLOSED"
    open_pos.exit_price = Decimal(f"{mark_bid:.5f}")
    open_pos.exit_time = datetime.now(timezone.utc)
    open_pos.exit_reason = reason
    open_pos.realized_pnl_usd = Decimal(f"{realized_pnl:.2f}")
    open_pos.realized_r = Decimal(f"{realized_r:.4f}")
    await session.flush()

    portfolio = await get_paper_portfolio(session, starting_capital=starting_capital, risk_pct=risk_pct)
    return {
        "action": "CLOSED",
        "detail": f"Closed paper BUY at ${mark_bid:.2f} ({realized_r:+.2f}R / ${realized_pnl:+.2f}).",
        "portfolio": portfolio,
    }
