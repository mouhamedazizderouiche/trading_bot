from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_data.models.quote import MarketQuote
from app.domains.market_data.models.quote_record import MarketQuoteRecord


async def add_quote(
    session: AsyncSession,
    quote: MarketQuote,
) -> MarketQuoteRecord:
    if not isinstance(quote, MarketQuote):
        raise TypeError("quote must be a MarketQuote")

    record = MarketQuoteRecord(
        instrument=quote.instrument,
        bid=quote.bid,
        ask=quote.ask,
        timestamp=quote.timestamp,
        source=quote.source,
        sequence=quote.sequence,
    )

    session.add(record)
    await session.flush()

    return record


async def get_latest_quote(
    session: AsyncSession,
    *,
    instrument: str,
    source: str,
) -> MarketQuoteRecord | None:
    statement = (
        select(MarketQuoteRecord)
        .where(
            MarketQuoteRecord.instrument == instrument,
            MarketQuoteRecord.source == source,
        )
        .order_by(MarketQuoteRecord.timestamp.desc())
        .limit(1)
    )

    return await session.scalar(statement)
