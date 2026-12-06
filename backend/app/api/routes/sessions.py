from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_admin
from app.domains.strategy.services.session_engine import (
    SessionEngineError,
    get_live_inspector_state,
    reset_paper_ledger,
    start_trading_session,
    stop_trading_session,
    tick_active_session,
)
from app.infrastructure.database.session import get_db


router = APIRouter(
    dependencies=[Depends(get_current_admin)],
    prefix="/api/v1/sessions",
    tags=["Trading Sessions"],
)


class SessionStartRequest(BaseModel):
    risk_profile: str = Field(default="Balanced")
    budget_usd: float = Field(default=10000.0, ge=500.0, le=10_000_000.0)
    duration_minutes: int = Field(default=60, ge=1, le=1440)
    risk_per_trade_pct: float | None = Field(default=None, ge=0.1, le=5.0)
    max_session_loss_pct: float | None = Field(default=None, ge=0.5, le=20.0)
    consent_acknowledged: bool = Field(default=True)


@router.get("/live-state")
async def get_live_state_endpoint(session: AsyncSession = Depends(get_db)):
    return await get_live_inspector_state(session)


@router.post("/start", status_code=status.HTTP_201_CREATED)
async def start_session_endpoint(
    payload: SessionStartRequest,
    session: AsyncSession = Depends(get_db),
):
    try:
        async with session.begin():
            return await start_trading_session(
                session,
                risk_profile=payload.risk_profile,
                budget_usd=payload.budget_usd,
                duration_minutes=payload.duration_minutes,
                risk_per_trade_pct=payload.risk_per_trade_pct,
                max_session_loss_pct=payload.max_session_loss_pct,
                consent_acknowledged=payload.consent_acknowledged,
            )
    except SessionEngineError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.delete("/paper-ledger")
async def reset_paper_ledger_endpoint(session: AsyncSession = Depends(get_db)):
    try:
        async with session.begin():
            return await reset_paper_ledger(session)
    except SessionEngineError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/tick")
async def manual_tick_session_endpoint(session: AsyncSession = Depends(get_db)):
    async with session.begin():
        res = await tick_active_session(session)
        state = await get_live_inspector_state(session)
        return {"tick_result": res, "state": state}


@router.post("/{session_id}/stop")
async def stop_session_endpoint(
    session_id: int,
    session: AsyncSession = Depends(get_db),
):
    try:
        async with session.begin():
            return await stop_trading_session(session, session_id=session_id, emergency=False)
    except SessionEngineError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{session_id}/emergency-stop")
async def emergency_stop_session_endpoint(
    session_id: int,
    session: AsyncSession = Depends(get_db),
):
    try:
        async with session.begin():
            return await stop_trading_session(session, session_id=session_id, emergency=True)
    except SessionEngineError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
