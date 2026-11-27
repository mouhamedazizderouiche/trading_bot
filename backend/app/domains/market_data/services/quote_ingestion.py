from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_data.models.quote import MarketQuote
from app.domains.market_data.models.quote_record import MarketQuoteRecord
from app.domains.market_data.repositories.quote_repository import (
    add_quote,
    get_latest_quote,
)


class QuoteIngestionError(ValueError):
    pass


class QuoteConflictError(QuoteIngestionError):
    pass


class QuoteOutOfOrderError(QuoteIngestionError):
    pass


async def ingest_quote(
    session: AsyncSession,
    quote: MarketQuote,
) -> tuple[MarketQuoteRecord, bool]:
    """
    Persist one quote with transactional per-stream ordering.

    The caller must:
    - provide a PostgreSQL AsyncSession;
    - begin a fresh transaction;
    - call this function before any other database operation;
    - commit or roll back the transaction.

    Returns (record, inserted). Identical retries return the existing
    record with inserted=False.
    """

    if not isinstance(quote, MarketQuote):
        raise TypeError("quote must be a MarketQuote")

    if not session.in_transaction():
        raise RuntimeError(
            "Quote ingestion requires an active transaction"
        )

    bind = session.get_bind()

    if bind.dialect.name != "postgresql":
        raise RuntimeError(
            "Quote ingestion requires PostgreSQL"
        )

    # Must be the first database statement in this transaction.
    await session.execute(
        text("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    )

    stream_key = f"{quote.instrument}\x1f{quote.source}"

    await session.execute(
        text(
            "SELECT pg_advisory_xact_lock("
            "hashtextextended(:stream_key, 0))"
        ),
        {"stream_key": stream_key},
    )

    latest = await get_latest_quote(
        session,
        instrument=quote.instrument,
        source=quote.source,
    )

    if latest is not None:
        if quote.timestamp == latest.timestamp:
            identical = (
                quote.bid == latest.bid
                and quote.ask == latest.ask
                and quote.sequence == latest.sequence
            )

            if identical:
                return latest, False

            raise QuoteConflictError(
                "A different quote already exists at this timestamp"
            )

        if quote.timestamp < latest.timestamp:
            raise QuoteOutOfOrderError(
                "Quote timestamp moved backwards"
            )

        if (latest.sequence is None) != (quote.sequence is None):
            raise QuoteOutOfOrderError(
                "Quote sequence presence changed within the stream"
            )

        if (
            latest.sequence is not None
            and quote.sequence is not None
            and quote.sequence <= latest.sequence
        ):
            raise QuoteOutOfOrderError(
                "Quote sequence did not increase"
            )

    record = await add_quote(session, quote)
    return record, True
