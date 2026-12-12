import os
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import case, desc, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.execution.models.v1_models import (
    BrokerDealRecord,
    IntentTransitionRecord,
    KillFlagRecord,
    MT5AccountRecord,
    OrderIntentRecord,
    TradingSessionV1Record,
    WorkerHeartbeatRecord,
)
from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.models.mt5_account_snapshot import MT5AccountSnapshotRecord
from app.domains.market_data.models.quote import MarketQuote
from app.domains.market_data.schemas import (
    MarketCandleBridgeIngest,
    MarketCandleBridgeIngestResponse,
    MarketCandleRead,
    MarketQuoteBridgeIngest,
    MarketQuoteBridgeIngestResponse,
    MarketQuoteRead,
)
from app.domains.market_data.services.candle_ingestion import (
    CandleIngestionError,
    ingest_candle,
)
from app.domains.market_data.services.live_stream import (
    market_stream_broadcaster,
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

    if inserted:
        market_stream_broadcaster.publish(
            instrument=record.instrument,
            source=record.source,
            event_type="quote",
            payload=MarketQuoteRead.model_validate(record).model_dump(mode="json"),
        )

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

    if inserted:
        market_stream_broadcaster.publish(
            instrument=record.instrument,
            source=record.source,
            event_type="candle",
            payload=MarketCandleRead.model_validate(record).model_dump(mode="json"),
        )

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
    margin_mode: str = Field(default="hedging", pattern="^(hedging|netting|unknown|HEDGING|NETTING|UNKNOWN)$")
    currency: str = Field(min_length=1, max_length=16)
    leverage: int = Field(ge=1)
    balance: Decimal
    equity: Decimal
    margin: Decimal
    margin_free: Decimal
    profit: Decimal
    open_positions: list[MT5PositionPayload] = Field(default_factory=list)
    symbol_spec: dict[str, Any] | None = None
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
    margin_mode_raw = (payload.margin_mode or "unknown").strip().lower()
    margin_mode_acct = margin_mode_raw if margin_mode_raw in ("hedging", "netting") else "netting"
    trade_mode_norm = (payload.trade_mode or "demo").strip().lower()
    if trade_mode_norm not in ("demo", "contest", "real"):
        trade_mode_norm = "demo"
    currency_norm = payload.currency.upper()[:3]

    async with session.begin():
        rec = MT5AccountSnapshotRecord(
            login=payload.login,
            server=payload.server,
            trade_mode=payload.trade_mode,
            margin_mode=margin_mode_raw,
            currency=payload.currency,
            leverage=payload.leverage,
            balance=payload.balance,
            equity=payload.equity,
            margin=payload.margin,
            margin_free=payload.margin_free,
            profit=payload.profit,
            open_positions=pos_json,
            symbol_spec=payload.symbol_spec,
            reported_at=payload.reported_at,
            source=payload.source,
        )
        session.add(rec)

        acct = (
            await session.execute(
                select(MT5AccountRecord).where(
                    MT5AccountRecord.login == payload.login,
                    MT5AccountRecord.server == payload.server,
                )
            )
        ).scalar_one_or_none()
        if acct is None:
            acct = MT5AccountRecord(
                login=payload.login,
                server=payload.server,
                currency=currency_norm,
                margin_mode=margin_mode_acct,
                trade_mode=trade_mode_norm,
                last_verified_at=payload.reported_at,
            )
            session.add(acct)
            await session.flush()
        else:
            acct.currency = currency_norm
            acct.margin_mode = margin_mode_acct
            acct.trade_mode = trade_mode_norm
            acct.last_verified_at = payload.reported_at

        hb_stmt = pg_insert(WorkerHeartbeatRecord).values(
            mt5_account_id=acct.id,
            worker_id=payload.source,
            status="online",
            last_heartbeat_at=payload.reported_at,
            queue_depth=0,
        ).on_conflict_do_update(
            index_elements=[WorkerHeartbeatRecord.mt5_account_id],
            set_={
                "worker_id": payload.source,
                "status": "online",
                "last_heartbeat_at": payload.reported_at,
            },
        )
        await session.execute(hb_stmt)
        await session.flush()

    return {"id": rec.id, "server": rec.server, "trade_mode": rec.trade_mode}


@router.get("/mt5/intents/pending")
async def claim_pending_mt5_intents(
    login: int,
    server: str,
    session: AsyncSession = Depends(get_db),
    _: None = Depends(require_mt5_bridge_token),
):
    """Atomically claim non-expired INTENT_RECORDED intents (close/cancel prioritized) and mark SENDING."""
    now = datetime.now(timezone.utc)
    claimed: list[dict[str, Any]] = []
    async with session.begin():
        acct = (
            await session.execute(
                select(MT5AccountRecord).where(
                    MT5AccountRecord.login == login,
                    MT5AccountRecord.server == server,
                )
            )
        ).scalar_one_or_none()
        if acct is None:
            return {"intents": []}

        priority = case(
            (OrderIntentRecord.kind.in_(("close", "cancel")), 0),
            else_=1,
        )
        intents = (
            await session.execute(
                select(OrderIntentRecord)
                .where(
                    OrderIntentRecord.mt5_account_id == acct.id,
                    OrderIntentRecord.status == "INTENT_RECORDED",
                    OrderIntentRecord.expires_at > now,
                )
                .order_by(priority, OrderIntentRecord.id)
                .limit(5)
                .with_for_update(skip_locked=True)
            )
        ).scalars().all()

        for intent in intents:
            # Never claim an OPEN intent if session is no longer RUNNING or any kill flag is active
            if intent.kind == "open":
                sess = (
                    await session.execute(
                        select(TradingSessionV1Record).where(
                            TradingSessionV1Record.id == intent.session_id
                        )
                    )
                ).scalar_one_or_none()
                active_kills = (
                    await session.execute(
                        select(KillFlagRecord).where(
                            KillFlagRecord.is_active.is_(True),
                            (KillFlagRecord.scope == "platform")
                            | (
                                (KillFlagRecord.scope == "session")
                                & (KillFlagRecord.session_id == intent.session_id)
                            ),
                        )
                    )
                ).scalars().all()
                if sess is None or sess.state != "RUNNING" or active_kills:
                    intent.status = "EXPIRED"
                    intent.updated_at = now
                    session.add(
                        IntentTransitionRecord(
                            intent_id=intent.id,
                            from_status="INTENT_RECORDED",
                            to_status="EXPIRED",
                            actor="mt5_bridge",
                            reason="Open intent blocked at claim time: kill flag active or session not RUNNING.",
                        )
                    )
                    continue

            intent.status = "SENDING"
            intent.updated_at = now
            session.add(
                IntentTransitionRecord(
                    intent_id=intent.id,
                    from_status="INTENT_RECORDED",
                    to_status="SENDING",
                    actor="mt5_bridge",
                    reason="Claimed by MT5 bridge for execution.",
                )
            )
            claimed.append(
                {
                    "id": intent.id,
                    "session_id": intent.session_id,
                    "kind": intent.kind,
                    "expires_at": intent.expires_at.isoformat(),
                    "request_snapshot": intent.request_snapshot,
                }
            )
    return {"intents": claimed}


class MT5IntentResultPayload(BaseModel):
    status: str = Field(pattern="^(FILLED|PARTIAL|POSITION_RECONCILED|CLOSED|REJECTED|UNKNOWN)$")
    mt5_request_id: int | None = None
    mt5_order_ticket: int | None = None
    mt5_deal_ticket: int | None = None
    mt5_position_id: int | None = None
    mt5_retcode: int | None = None
    raw_response_redacted: dict[str, Any] | None = None
    reason: str | None = None


@router.post("/mt5/intents/{intent_id}/result")
async def report_mt5_intent_result(
    intent_id: int,
    payload: MT5IntentResultPayload,
    session: AsyncSession = Depends(get_db),
    _: None = Depends(require_mt5_bridge_token),
):
    """Record MT5 broker execution result for a SENDING intent."""
    now = datetime.now(timezone.utc)
    async with session.begin():
        intent = (
            await session.execute(
                select(OrderIntentRecord)
                .where(OrderIntentRecord.id == intent_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if intent is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Intent not found")
        prev_status = intent.status
        intent.status = payload.status
        intent.mt5_request_id = payload.mt5_request_id or intent.mt5_request_id
        intent.mt5_order_ticket = payload.mt5_order_ticket or intent.mt5_order_ticket
        intent.mt5_deal_ticket = payload.mt5_deal_ticket or intent.mt5_deal_ticket
        intent.mt5_position_id = payload.mt5_position_id or intent.mt5_position_id
        intent.mt5_retcode = payload.mt5_retcode
        intent.raw_response_redacted = payload.raw_response_redacted
        intent.updated_at = now
        session.add(
            IntentTransitionRecord(
                intent_id=intent.id,
                from_status=prev_status,
                to_status=payload.status,
                mt5_retcode=payload.mt5_retcode,
                raw_response_redacted=payload.raw_response_redacted,
                actor="mt5_bridge",
                reason=payload.reason or f"MT5 retcode={payload.mt5_retcode}",
            )
        )
    return {"id": intent_id, "status": payload.status}


class MT5DealPayload(BaseModel):
    deal_ticket: int
    order_ticket: int | None = None
    mt5_position_id: int | None = None
    magic_number: int | None = None
    instrument: str = Field(min_length=1, max_length=20)
    entry_type: str = Field(pattern="^(IN|OUT|INOUT|OUT_BY)$")
    side: str = Field(pattern="^(BUY|SELL)$")
    volume: Decimal
    price: Decimal
    commission: Decimal
    swap: Decimal
    profit: Decimal
    fee: Decimal = Decimal("0")
    broker_timestamp: datetime


class MT5DealsIngestRequest(BaseModel):
    login: int
    server: str
    deals: list[MT5DealPayload] = Field(default_factory=list)


@router.post("/mt5/deals/ingest")
async def ingest_mt5_broker_deals(
    payload: MT5DealsIngestRequest,
    session: AsyncSession = Depends(get_db),
    _: None = Depends(require_mt5_bridge_token),
):
    """Idempotently store raw MT5 broker deals (sole accounting source of truth)."""
    inserted = 0
    async with session.begin():
        acct = (
            await session.execute(
                select(MT5AccountRecord).where(
                    MT5AccountRecord.login == payload.login,
                    MT5AccountRecord.server == payload.server,
                )
            )
        ).scalar_one_or_none()
        if acct is None or not payload.deals:
            return {"inserted": 0}

        # Map magic numbers -> session_id for this account
        magics = {d.magic_number for d in payload.deals if d.magic_number}
        magic_to_session: dict[int, int] = {}
        if magics:
            sess_rows = (
                await session.execute(
                    select(TradingSessionV1Record.id, TradingSessionV1Record.magic_number).where(
                        TradingSessionV1Record.mt5_account_id == acct.id,
                        TradingSessionV1Record.magic_number.in_(magics),
                    )
                )
            ).all()
            magic_to_session = {int(m): int(sid) for sid, m in sess_rows}

        for deal in payload.deals:
            stmt = (
                pg_insert(BrokerDealRecord)
                .values(
                    mt5_account_id=acct.id,
                    session_id=magic_to_session.get(deal.magic_number) if deal.magic_number else None,
                    deal_ticket=deal.deal_ticket,
                    order_ticket=deal.order_ticket,
                    mt5_position_id=deal.mt5_position_id,
                    magic_number=deal.magic_number,
                    instrument=deal.instrument[:20],
                    entry_type=deal.entry_type,
                    side=deal.side,
                    volume=deal.volume,
                    price=deal.price,
                    commission=deal.commission,
                    swap=deal.swap,
                    profit=deal.profit,
                    fee=deal.fee,
                    broker_timestamp=deal.broker_timestamp,
                )
                .on_conflict_do_nothing(constraint="uq_broker_deals_account_ticket")
            )
            res = await session.execute(stmt)
            if res.rowcount:
                inserted += 1

    return {"inserted": inserted}
