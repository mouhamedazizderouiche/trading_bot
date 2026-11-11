import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.services.candle_validator import (
    CandleDuplicateError,
    CandleOutOfOrderError,
    MarketCandleStreamGuard,
)


class MarketCandleStreamGuardTests(unittest.TestCase):

    def setUp(self):
        self.guard = MarketCandleStreamGuard()
        self.base_time = datetime(
            2026, 11, 11, 12, 0, tzinfo=timezone.utc
        )

    def make_candle(
        self,
        *,
        minutes=0,
        instrument="XAUUSD",
        timeframe="1m",
        source="feed-a",
    ):
        return MarketCandle(
            instrument=instrument,
            timeframe=timeframe,
            timestamp=self.base_time + timedelta(minutes=minutes),
            open=Decimal("2650"),
            high=Decimal("2651"),
            low=Decimal("2649"),
            close=Decimal("2650.5"),
            volume=Decimal("100"),
            source=source,
            is_complete=True,
        )

    def test_accepts_first_candle(self):
        candle = self.make_candle()
        self.assertIs(self.guard.accept(candle), candle)

    def test_accepts_increasing_timestamps(self):
        first = self.make_candle(minutes=1)
        second = self.make_candle(minutes=2)

        self.guard.accept(first)
        self.assertIs(self.guard.accept(second), second)

    def test_rejects_duplicate_timestamp(self):
        self.guard.accept(self.make_candle(minutes=1))

        with self.assertRaises(CandleDuplicateError):
            self.guard.accept(self.make_candle(minutes=1))

    def test_rejects_older_timestamp(self):
        self.guard.accept(self.make_candle(minutes=2))

        with self.assertRaises(CandleOutOfOrderError):
            self.guard.accept(self.make_candle(minutes=1))

    def test_allows_gaps_between_candles(self):
        self.guard.accept(self.make_candle(minutes=1))

        later = self.make_candle(minutes=30)
        self.assertIs(self.guard.accept(later), later)

    def test_keeps_instruments_independent(self):
        self.guard.accept(self.make_candle(minutes=5))

        earlier_other_instrument = self.make_candle(
            minutes=1,
            instrument="EURUSD",
        )

        self.assertIs(
            self.guard.accept(earlier_other_instrument),
            earlier_other_instrument,
        )

    def test_keeps_timeframes_independent(self):
        self.guard.accept(self.make_candle(
            minutes=5,
            timeframe="1m",
        ))

        earlier_other_timeframe = self.make_candle(
            minutes=1,
            timeframe="5m",
        )

        self.assertIs(
            self.guard.accept(earlier_other_timeframe),
            earlier_other_timeframe,
        )

    def test_keeps_sources_independent(self):
        self.guard.accept(self.make_candle(
            minutes=5,
            source="feed-a",
        ))

        earlier_other_source = self.make_candle(
            minutes=1,
            source="feed-b",
        )

        self.assertIs(
            self.guard.accept(earlier_other_source),
            earlier_other_source,
        )

    def test_rejects_non_candle_input(self):
        with self.assertRaises(TypeError):
            self.guard.accept("not-a-candle")

    def test_rejected_candle_does_not_advance_stream(self):
        first = self.make_candle(minutes=5)
        self.guard.accept(first)

        with self.assertRaises(CandleOutOfOrderError):
            self.guard.accept(self.make_candle(minutes=3))

        valid_next = self.make_candle(minutes=6)
        self.assertIs(self.guard.accept(valid_next), valid_next)


if __name__ == "__main__":
    unittest.main()
