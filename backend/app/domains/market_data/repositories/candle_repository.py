from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.models.candle_record import MarketCandleRecord


def _validate_optional_timestamp(
    name: str,
    value: datetime | None,
) -> None:
    if value is None:
        return

    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime")

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


async def add_candle(
    session: AsyncSession,
    candle: MarketCandle,
) -> MarketCandleRecord:
    """Insert one candle. The caller owns the transaction and commit."""

    if not isinstance(candle, MarketCandle):
        raise TypeError("Expected a MarketCandle instance")

    record = MarketCandleRecord(
        instrument=candle.instrument,
        timeframe=candle.timeframe,
        timestamp=candle.timestamp,
        open=candle.open,
        high=candle.high,
        low=candle.low,
        close=candle.close,
        volume=candle.volume,
        source=candle.source,
        is_complete=candle.is_complete,
    )

    session.add(record)
    await session.flush()
    return record


async def get_candle(
    session: AsyncSession,
    *,
    instrument: str,
    timeframe: str,
    source: str,
    timestamp: datetime,
) -> MarketCandleRecord | None:
    """Retrieve one candle by its natural stream key."""

    _validate_optional_timestamp("timestamp", timestamp)

    statement = select(MarketCandleRecord).where(
        MarketCandleRecord.instrument == instrument,
        MarketCandleRecord.timeframe == timeframe,
        MarketCandleRecord.source == source,
        MarketCandleRecord.timestamp == timestamp,
    )

    return await session.scalar(statement)


async def list_candle_sources(
    session: AsyncSession,
    *,
    instrument: str,
    timeframe: str,
    min_candles: int = 1,
) -> list[dict]:
    """List candle feeds with enough completed records for research evaluation."""

    if type(min_candles) is not int or not 1 <= min_candles <= 10001:
        raise ValueError("min_candles must be between 1 and 10001")

    statement = (
        select(
            MarketCandleRecord.source,
            func.count(MarketCandleRecord.id).label("candle_count"),
            func.max(MarketCandleRecord.timestamp).label("latest_candle_at"),
        )
        .where(
            MarketCandleRecord.instrument == instrument,
            MarketCandleRecord.timeframe == timeframe,
            MarketCandleRecord.is_complete.is_(True),
        )
        .group_by(MarketCandleRecord.source)
        .having(func.count(MarketCandleRecord.id) >= min_candles)
        .order_by(MarketCandleRecord.source.asc())
    )

    result = await session.execute(statement)

    return [
        {
            "source": source,
            "candle_count": int(candle_count),
            "latest_candle_at": latest_candle_at,
        }
        for source, candle_count, latest_candle_at in result.all()
    ]


async def list_candles(
    session: AsyncSession,
    *,
    instrument: str,
    timeframe: str,
    source: str,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 500,
) -> list[MarketCandleRecord]:
    """
    Retrieve candles chronologically.

    start is inclusive and end is exclusive. No implicit commit is performed.
    """

    _validate_optional_timestamp("start", start)
    _validate_optional_timestamp("end", end)

    if start is not None and end is not None and start >= end:
        raise ValueError("start must be earlier than end")

    if type(limit) is not int or not 1 <= limit <= 5000:
        raise ValueError("limit must be an integer between 1 and 5000")

    statement = select(MarketCandleRecord).where(
        MarketCandleRecord.instrument == instrument,
        MarketCandleRecord.timeframe == timeframe,
        MarketCandleRecord.source == source,
    )

    if start is not None:
        statement = statement.where(
            MarketCandleRecord.timestamp >= start
        )

    if end is not None:
        statement = statement.where(
            MarketCandleRecord.timestamp < end
        )

    statement = (
        statement
        .order_by(MarketCandleRecord.timestamp.asc())
        .limit(limit)
    )

    result = await session.scalars(statement)
    return list(result.all())


async def list_latest_candles(
    session: AsyncSession,
    *,
    instrument: str,
    timeframe: str,
    source: str,
    limit: int = 100,
) -> list[MarketCandleRecord]:
    """Return the newest candles in chronological order."""

    if type(limit) is not int or not 1 <= limit <= 10001:
        raise ValueError("limit must be an integer between 1 and 10001")

    statement = (
        select(MarketCandleRecord)
        .where(
            MarketCandleRecord.instrument == instrument,
            MarketCandleRecord.timeframe == timeframe,
            MarketCandleRecord.source == source,
        )
        .order_by(MarketCandleRecord.timestamp.desc())
        .limit(limit)
    )

    result = await session.scalars(statement)
    records = list(result.all())
    records.reverse()

    return records
