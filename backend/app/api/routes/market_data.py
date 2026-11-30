from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_admin
from app.domains.market_data.repositories.candle_repository import (
    list_candles,
    list_candle_sources,
    list_latest_candles,
)
from app.domains.market_data.repositories.quote_repository import (
    get_latest_quote,
)
from app.domains.market_data.schemas import (
    MarketCandleRead,
    MarketQuoteRead,
)
from app.infrastructure.database.session import get_db


router = APIRouter(
    prefix="/api/v1/market-data",
    tags=["Market Data"],
    dependencies=[Depends(get_current_admin)],
)

Timeframe = Literal["1m", "5m", "15m", "30m", "1h", "4h", "1d"]


def validate_time_range(
    start: datetime | None,
    end: datetime | None,
) -> None:
    for name, value in (("start", start), ("end", end)):
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"{name} must include a timezone.",
                )

    if start is not None and end is not None and start >= end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start must be earlier than end.",
        )


@router.get("/sources")
async def get_candle_sources(
    instrument: Annotated[
        str,
        Query(min_length=3, max_length=20, pattern=r"^[A-Z0-9_]+$"),
    ],
    timeframe: Timeframe,
    min_candles: int = Query(default=1, ge=1, le=10001),
    session: AsyncSession = Depends(get_db),
):
    """Return available completed-candle feeds for a research configuration."""

    return await list_candle_sources(
        session,
        instrument=instrument,
        timeframe=timeframe,
        min_candles=min_candles,
    )


@router.get("/candles", response_model=list[MarketCandleRead])
async def get_candles(
    instrument: Annotated[
        str,
        Query(min_length=3, max_length=20, pattern=r"^[A-Z0-9_]+$"),
    ],
    timeframe: Timeframe,
    source: Annotated[
        str,
        Query(min_length=1, max_length=64, pattern=r"^\S+$"),
    ],
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = Query(default=500, ge=1, le=5000),
    session: AsyncSession = Depends(get_db),
):
    validate_time_range(start, end)

    try:
        return await list_candles(
            session,
            instrument=instrument,
            timeframe=timeframe,
            source=source,
            start=start,
            end=end,
            limit=limit,
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get("/candles/latest", response_model=list[MarketCandleRead])
async def get_latest_candles(
    instrument: Annotated[
        str,
        Query(min_length=3, max_length=20, pattern=r"^[A-Z0-9_]+$"),
    ],
    timeframe: Timeframe,
    source: Annotated[
        str,
        Query(min_length=1, max_length=64, pattern=r"^\S+$"),
    ],
    limit: int = Query(default=100, ge=1, le=5000),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await list_latest_candles(
            session,
            instrument=instrument,
            timeframe=timeframe,
            source=source,
            limit=limit,
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get("/quotes/latest", response_model=MarketQuoteRead | None)
async def get_latest_market_quote(
    instrument: Annotated[
        str,
        Query(min_length=3, max_length=20, pattern=r"^[A-Z0-9_]+$"),
    ],
    source: Annotated[
        str,
        Query(min_length=1, max_length=64, pattern=r"^\S+$"),
    ],
    session: AsyncSession = Depends(get_db),
):
    return await get_latest_quote(
        session,
        instrument=instrument,
        source=source,
    )
