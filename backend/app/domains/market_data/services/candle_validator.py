from app.domains.market_data.models.candle import MarketCandle


class CandleOutOfOrderError(ValueError):
    """Raised when a candle timestamp moves backwards."""


class CandleDuplicateError(ValueError):
    """Raised when a candle timestamp is duplicated."""


class MarketCandleStreamGuard:
    """
    In-memory candle ordering guard for one application process.

    Streams are isolated by instrument, timeframe, and source.

    This guard allows gaps between candles because market closures and
    provider interruptions can legitimately produce gaps.

    It is not a distributed ordering guarantee. Persistent ingestion
    must enforce uniqueness and ordering transactionally.
    """

    def __init__(self) -> None:
        self._latest: dict[tuple[str, str, str], MarketCandle] = {}

    def accept(self, candle: MarketCandle) -> MarketCandle:
        if not isinstance(candle, MarketCandle):
            raise TypeError("Expected a MarketCandle instance")

        key = (
            candle.instrument,
            candle.timeframe,
            candle.source,
        )

        previous = self._latest.get(key)

        if previous is not None:
            if candle.timestamp == previous.timestamp:
                raise CandleDuplicateError(
                    "Duplicate candle opening timestamp"
                )

            if candle.timestamp < previous.timestamp:
                raise CandleOutOfOrderError(
                    "Candle timestamp moved backwards"
                )

        self._latest[key] = candle
        return candle
