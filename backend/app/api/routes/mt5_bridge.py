import os
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.models.mt5_account_snapshot import MT5AccountSnapshotRecord
from app.domains.market_data.models.quote import MarketQuote
from app.domains.market_data.schemas import (
    MarketCandleBridgeIngest,
    MarketCandleBridgeIngestResponse,
    MarketQuoteBridgeIngest,
    MarketQuoteBridgeIngestResponse,
)
from app.domains.market_data.services.candle_ingestion import (
    CandleIngestionError,
    ingest_candle,
)
from app.domains.market_data.services.quote_ingestion import (
    QuoteIngestionError,
    ingest_quote,
)
from app.domains.market_data.services.quote_validator import (
    validate_quote_freshness,
)
from app.infrastructure.database.session import get_db


router = APIRouter(
    prefix="/api/v1/market-data",
    tags=["MT5 Bridge"],
)

MAX_QUOTE_AGE = timedelta(seconds=5)


async def require_mt5_bridge_token(
    token: Annotated[
        str | None,
        Header(alias="X-MT5-Bridge-Token"),
    ] = None,
) -> None:
    expected = os.getenv("MT5_BRIDGE_TOKEN")

    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MT5 bridge authentication is not configured",
        )

    if (
        token is None
        or len(token) > 256
        or not secrets.compare_digest(token, expected)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid bridge credentials",
        )


@router.post(
    "/quotes/ingest",
    response_model=MarketQuoteBridgeIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_mt5_quote(
    payload: MarketQuoteBridgeIngest,
    response: Response,
    session: AsyncSession = Depends(get_db),
    _: None = Depends(require_mt5_bridge_token),
):
    try:
        quote = MarketQuote(
            instrument=payload.instrument,
            bid=payload.bid,
            ask=payload.ask,
            timestamp=payload.timestamp,
            source=payload.source,
            sequence=payload.sequence,
        )

        validate_quote_freshness(
            quote,
            now=datetime.now(timezone.utc),
            max_age=MAX_QUOTE_AGE,
        )

    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    try:
        async with session.begin():
            record, inserted = await ingest_quote(session, quote)
            if inserted and (payload.broker_epoch_raw is not None or payload.broker_server_tz is not None):
                record.broker_epoch_raw = payload.broker_epoch_raw
                record.broker_server_tz = payload.broker_server_tz
                await session.flush()

    except QuoteIngestionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    response.status_code = (
        status.HTTP_201_CREATED
        if inserted
        else status.HTTP_200_OK
    )

    return MarketQuoteBridgeIngestResponse(
        inserted=inserted,
        quote=record,
    )


@router.post(
    "/candles/ingest",
    response_model=MarketCandleBridgeIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_mt5_candle(
    payload: MarketCandleBridgeIngest,
    response: Response,
    session: AsyncSession = Depends(get_db),
    _: None = Depends(require_mt5_bridge_token),
):
    try:
        candle = MarketCandle(
            instrument=payload.instrument,
            timeframe=payload.timeframe,
            timestamp=payload.timestamp,
            open=payload.open,
            high=payload.high,
            low=payload.low,
            close=payload.close,
            volume=payload.volume,
            source=payload.source,
            is_complete=payload.is_complete,
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    try:
        async with session.begin():
            record, inserted = await ingest_candle(session, candle)
            if inserted and (payload.broker_epoch_raw is not None or payload.broker_server_tz is not None):
                record.broker_epoch_raw = payload.broker_epoch_raw
                record.broker_server_tz = payload.broker_server_tz
                await session.flush()
    except CandleIngestionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    response.status_code = (
        status.HTTP_201_CREATED
        if inserted
        else status.HTTP_200_OK
    )

    return MarketCandleBridgeIngestResponse(
        inserted=inserted,
        candle=record,
    )


class MT5PositionPayload(BaseModel):
    ticket: int
    symbol: str = Field(min_length=1, max_length=32)
    side: str = Field(pattern="^(BUY|SELL)$")
    volume: Decimal
    price_open: Decimal
    price_current: Decimal
    sl: Decimal
    tp: Decimal
    profit: Decimal
    swap: Decimal
    magic: int = 0
    time_utc: datetime


class MT5AccountSnapshotIngest(BaseModel):
    login: int
    server: str = Field(min_length=1, max_length=128)
    trade_mode: str = Field(pattern="^(DEMO|CONTEST|REAL|UNKNOWN)$")
    currency: str = Field(min_length=1, max_length=16)
    leverage: int = Field(ge=1)
    balance: Decimal
    equity: Decimal
    margin: Decimal
    margin_free: Decimal
    profit: Decimal
    open_positions: list[MT5PositionPayload] = Field(default_factory=list)
    reported_at: datetime
    source: str = Field(default="mt5_bridge", min_length=1, max_length=32)


@router.post(
    "/mt5/account-snapshot",
    status_code=status.HTTP_201_CREATED,
)
async def ingest_mt5_account_snapshot(
    payload: MT5AccountSnapshotIngest,
    session: AsyncSession = Depends(get_db),
    _: None = Depends(require_mt5_bridge_token),
):
    pos_json: list[dict[str, Any]] = [
        {
            "ticket": p.ticket,
            "symbol": p.symbol,
            "side": p.side,
            "volume": str(p.volume),
            "price_open": str(p.price_open),
            "price_current": str(p.price_current),
            "sl": str(p.sl),
            "tp": str(p.tp),
            "profit": str(p.profit),
            "swap": str(p.swap),
            "magic": p.magic,
            "time_utc": p.time_utc.isoformat(),
        }
        for p in payload.open_positions
    ]
    async with session.begin():
        rec = MT5AccountSnapshotRecord(
            login=payload.login,
            server=payload.server,
            trade_mode=payload.trade_mode,
            currency=payload.currency,
            leverage=payload.leverage,
            balance=payload.balance,
            equity=payload.equity,
            margin=payload.margin,
            margin_free=payload.margin_free,
            profit=payload.profit,
            open_positions=pos_json,
            reported_at=payload.reported_at,
            source=payload.source,
        )
        session.add(rec)
        await session.flush()
    return {"id": rec.id, "server": rec.server, "trade_mode": rec.trade_mode}
