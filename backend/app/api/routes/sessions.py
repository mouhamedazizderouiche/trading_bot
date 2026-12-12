"""Mode 2 Autonomous Trading Session & Kill-Switch API routes (Baseline v1.1)."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_admin
from app.domains.execution.services.auto_trading_engine import (
    SessionEngineError,
    get_auto_trading_state,
    start_mode2_session,
    stop_mode2_session,
    tick_auto_trading_sessions,
)
from app.infrastructure.database.session import get_db


router = APIRouter(
    prefix="/api/v1/sessions",
    tags=["Trading Sessions"],
    dependencies=[Depends(get_current_admin)],
)


class StartSessionRequest(BaseModel):
    risk_profile: str = Field(default="balanced", pattern="^(conservative|balanced|aggressive|Conservative|Balanced|Aggressive)$")
    strategy_mode: str = Field(default="adaptive_ai", pattern="^(adaptive_ai|fast_scalp|trend_3tf)$")
    budget_amount: Decimal = Field(default=Decimal("100"), ge=Decimal("100"), le=Decimal("10000000"))
    duration_minutes: int = Field(default=60, ge=5, le=1440)
    consent_acknowledged: bool = Field(default=False)


@router.get("/live-state")
async def live_session_state(db: AsyncSession = Depends(get_db)):
    """Return real MT5 account telemetry, live quote, active Mode 2 session, intents & deals."""
    return await get_auto_trading_state(db)


@router.post("/start", status_code=status.HTTP_201_CREATED)
async def start_session(
    payload: StartSessionRequest,
    db: AsyncSession = Depends(get_db),
):
    """Start an autonomous Mode 2 trading session (budget >= 100, explicit consent required)."""
    try:
        return await start_mode2_session(
            db,
            budget_amount=payload.budget_amount,
            duration_minutes=payload.duration_minutes,
            risk_profile_name=payload.risk_profile,
            strategy_mode=payload.strategy_mode,
            consent_acknowledged=payload.consent_acknowledged,
            actor="client",
        )
    except SessionEngineError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/{session_id}/stop")
async def stop_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Stop Bot: set row-locked stop_bot kill flag and close open MT5 positions."""
    try:
        return await stop_mode2_session(db, session_id=session_id, emergency=False, actor="client")
    except SessionEngineError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{session_id}/emergency-stop")
async def emergency_stop_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Emergency Stop: set row-locked emergency_stop kill flag and force-close all MT5 positions."""
    try:
        return await stop_mode2_session(db, session_id=session_id, emergency=True, actor="client")
    except SessionEngineError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/tick")
async def manual_tick(db: AsyncSession = Depends(get_db)):
    """Trigger one autonomous evaluation tick and return updated live state."""
    await tick_auto_trading_sessions(db)
    return await get_auto_trading_state(db)
