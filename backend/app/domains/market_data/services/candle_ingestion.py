from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.models.candle_record import MarketCandleRecord
from app.domains.market_data.repositories.candle_repository import add_candle


class CandleIngestionError(ValueError):
    """Base error for rejected candle ingestion."""


class CandleOutOfOrderError(CandleIngestionError):
    """Raised when a candle is older than the latest persisted candle."""


class CandleConflictError(CandleIngestionError):
    """Raised when an existing timestamp contains different candle data."""


def _candle_values(candle: MarketCandle) -> tuple:
    return (
        candle.open,
        candle.high,
        candle.low,
        candle.close,
        candle.volume,
        candle.is_complete,
    )


def _record_values(record: MarketCandleRecord) -> tuple:
    return (
        record.open,
        record.high,
        record.low,
        record.close,
        record.volume,
        record.is_complete,
    )


async def ingest_candle(
    session: AsyncSession,
    candle: MarketCandle,
) -> tuple[MarketCandleRecord, bool]:
    """
    Persist a completed candle with per-stream transactional ordering.

    Returns (record, inserted). An identical retry returns the existing
    record with inserted=False.

    The caller MUST start and finish a fresh transaction, for example:

        async with session.begin():
            record, inserted = await ingest_candle(session, candle)

    This must be the first database operation in that transaction.
    Each transaction may ingest exactly one candle. READ COMMITTED is
    explicitly enforced before acquiring the advisory lock.

    The PostgreSQL transaction-scoped advisory lock remains held until
    that transaction commits or rolls back.
    """

    if not isinstance(candle, MarketCandle):
        raise TypeError("Expected a MarketCandle instance")

    if session.get_bind().dialect.name != "postgresql":
        raise RuntimeError("Candle ingestion requires PostgreSQL")

    if not session.in_transaction():
        raise RuntimeError(
            "Candle ingestion requires an active transaction"
        )

    stream_key = (
        f"{candle.instrument}\x1f"
        f"{candle.timeframe}\x1f"
        f"{candle.source}"
    )

    await session.execute(
        text("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    )

    await session.execute(
        text(
            "SELECT pg_advisory_xact_lock("
            "hashtextextended(:stream_key, 0))"
        ),
        {"stream_key": stream_key},
    )

    latest_statement = (
        select(MarketCandleRecord)
        .where(
            MarketCandleRecord.instrument == candle.instrument,
            MarketCandleRecord.timeframe == candle.timeframe,
            MarketCandleRecord.source == candle.source,
        )
        .order_by(MarketCandleRecord.timestamp.desc())
        .limit(1)
    )

    latest = await session.scalar(latest_statement)

    if latest is not None:
        if candle.timestamp == latest.timestamp:
            if _candle_values(candle) == _record_values(latest):
                return latest, False

            raise CandleConflictError(
                "The candle timestamp already exists with different data"
            )

        if candle.timestamp < latest.timestamp:
            raise CandleOutOfOrderError(
                "Candle timestamp is older than the latest persisted candle"
            )

    record = await add_candle(session, candle)
    return record, True
