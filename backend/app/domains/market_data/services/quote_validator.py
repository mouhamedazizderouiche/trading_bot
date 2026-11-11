from datetime import datetime, timedelta, timezone

from app.domains.market_data.models.quote import MarketQuote


class StaleQuoteError(ValueError):
    pass


class FutureQuoteError(ValueError):
    pass


class OutOfOrderQuoteError(ValueError):
    pass


class DuplicateQuoteError(ValueError):
    pass


def validate_quote_freshness(
    quote: MarketQuote,
    *,
    now: datetime,
    max_age: timedelta,
    max_future_skew: timedelta = timedelta(seconds=2),
) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Current time must be timezone-aware")

    if max_age <= timedelta(0):
        raise ValueError("Maximum quote age must be positive")

    if max_future_skew < timedelta(0):
        raise ValueError("Future clock skew cannot be negative")

    current_time = now.astimezone(timezone.utc)
    age = current_time - quote.timestamp

    if age < -max_future_skew:
        raise FutureQuoteError("Quote timestamp is too far in the future")

    if age > max_age:
        raise StaleQuoteError("Quote has exceeded the maximum permitted age")


class MarketDataStreamGuard:
    """
    In-memory ordering guard for one application process.

    This is not a distributed ordering guarantee. Persistent ingestion
    must enforce ordering transactionally when database storage is added.
    """

    def __init__(self) -> None:
        self._latest: dict[tuple[str, str], MarketQuote] = {}

    def accept(self, quote: MarketQuote) -> MarketQuote:
        key = (quote.instrument, quote.source)
        previous = self._latest.get(key)

        if previous is not None:
            if quote.timestamp == previous.timestamp:
                raise DuplicateQuoteError("Duplicate quote timestamp")

            if quote.timestamp < previous.timestamp:
                raise OutOfOrderQuoteError("Quote timestamp moved backwards")

            if (previous.sequence is None) != (quote.sequence is None):
                raise OutOfOrderQuoteError(
                    "Quote sequence presence changed within the stream"
                )

            if (
                previous.sequence is not None
                and quote.sequence is not None
                and quote.sequence <= previous.sequence
            ):
                raise OutOfOrderQuoteError("Quote sequence did not increase")

        self._latest[key] = quote
        return quote
