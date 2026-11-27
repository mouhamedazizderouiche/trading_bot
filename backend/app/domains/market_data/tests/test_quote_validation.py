import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domains.market_data.models.quote import MarketQuote
from app.domains.market_data.services.quote_validator import (
    DuplicateQuoteError,
    FutureQuoteError,
    MarketDataStreamGuard,
    OutOfOrderQuoteError,
    StaleQuoteError,
    validate_quote_freshness,
)


class MarketQuoteTests(unittest.TestCase):

    def make_quote(self, **overrides):
        values = {
            "instrument": "XAUUSD",
            "bid": Decimal("2650.10"),
            "ask": Decimal("2650.20"),
            "timestamp": datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc),
            "source": "test-feed",
        }
        values.update(overrides)
        return MarketQuote(**values)

    def test_accepts_valid_quote(self):
        quote = self.make_quote()
        self.assertEqual(quote.instrument, "XAUUSD")
        self.assertEqual(quote.bid, Decimal("2650.10"))
        self.assertEqual(quote.ask, Decimal("2650.20"))

    def test_rejects_invalid_instrument(self):
        for instrument in ("xauusd", "XAU-USD", "X", "", "XAU USD"):
            with self.subTest(instrument=instrument):
                with self.assertRaises(ValueError):
                    self.make_quote(instrument=instrument)

    def test_rejects_non_string_instrument(self):
        with self.assertRaises(TypeError):
            self.make_quote(instrument=123)

    def test_rejects_float_prices(self):
        with self.assertRaises(TypeError):
            self.make_quote(bid=2650.10)

    def test_rejects_zero_negative_and_non_finite_prices(self):
        invalid_prices = (
            Decimal("0"),
            Decimal("-1"),
            Decimal("NaN"),
            Decimal("Infinity"),
            Decimal("-Infinity"),
        )

        for price in invalid_prices:
            with self.subTest(price=price):
                with self.assertRaises(ValueError):
                    self.make_quote(bid=price)

    def test_rejects_ask_below_bid(self):
        with self.assertRaises(ValueError):
            self.make_quote(
                bid=Decimal("2651"),
                ask=Decimal("2650"),
            )

    def test_accepts_eight_decimal_places(self):
        quote = self.make_quote(
            bid=Decimal("2650.12345678"),
            ask=Decimal("2650.12345679"),
        )
        self.assertEqual(quote.bid, Decimal("2650.12345678"))

    def test_rejects_more_than_eight_decimal_places(self):
        with self.assertRaises(ValueError):
            self.make_quote(bid=Decimal("2650.123456789"))

    def test_rejects_price_exceeding_numeric_20_8_integer_capacity(self):
        with self.assertRaises(ValueError):
            self.make_quote(
                bid=Decimal("1000000000000"),
                ask=Decimal("1000000000001"),
            )

    def test_normalizes_timestamp_to_utc(self):
        timestamp = datetime(
            2026, 11, 11, 14, 0,
            tzinfo=timezone(timedelta(hours=2)),
        )
        quote = self.make_quote(timestamp=timestamp)

        self.assertEqual(
            quote.timestamp,
            datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc),
        )

    def test_rejects_naive_timestamp(self):
        with self.assertRaises(ValueError):
            self.make_quote(timestamp=datetime(2026, 11, 11, 12, 0))

    def test_rejects_invalid_source(self):
        for source in ("", " test", "test ", "bad\nsource"):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    self.make_quote(source=source)

    def test_rejects_invalid_sequence(self):
        for sequence in (0, -1, True, 1.5, 2**63):
            with self.subTest(sequence=sequence):
                with self.assertRaises(ValueError):
                    self.make_quote(sequence=sequence)

    def test_accepts_maximum_bigint_sequence(self):
        quote = self.make_quote(sequence=2**63 - 1)
        self.assertEqual(quote.sequence, 2**63 - 1)


class QuoteFreshnessTests(unittest.TestCase):

    def setUp(self):
        self.now = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)

    def make_quote(self, timestamp):
        return MarketQuote(
            instrument="XAUUSD",
            bid=Decimal("2650"),
            ask=Decimal("2650.2"),
            timestamp=timestamp,
            source="test-feed",
        )

    def test_accepts_fresh_quote(self):
        quote = self.make_quote(self.now - timedelta(seconds=5))

        validate_quote_freshness(
            quote,
            now=self.now,
            max_age=timedelta(seconds=10),
        )

    def test_rejects_stale_quote(self):
        quote = self.make_quote(self.now - timedelta(seconds=11))

        with self.assertRaises(StaleQuoteError):
            validate_quote_freshness(
                quote,
                now=self.now,
                max_age=timedelta(seconds=10),
            )

    def test_rejects_quote_too_far_in_future(self):
        quote = self.make_quote(self.now + timedelta(seconds=3))

        with self.assertRaises(FutureQuoteError):
            validate_quote_freshness(
                quote,
                now=self.now,
                max_age=timedelta(seconds=10),
            )

    def test_accepts_quote_within_future_clock_skew(self):
        quote = self.make_quote(self.now + timedelta(seconds=1))

        validate_quote_freshness(
            quote,
            now=self.now,
            max_age=timedelta(seconds=10),
        )

    def test_rejects_naive_current_time(self):
        quote = self.make_quote(self.now)

        with self.assertRaises(ValueError):
            validate_quote_freshness(
                quote,
                now=datetime(2026, 11, 11, 12, 0),
                max_age=timedelta(seconds=10),
            )

    def test_rejects_invalid_age_configuration(self):
        quote = self.make_quote(self.now)

        with self.assertRaises(ValueError):
            validate_quote_freshness(
                quote,
                now=self.now,
                max_age=timedelta(0),
            )


class MarketDataStreamGuardTests(unittest.TestCase):

    def setUp(self):
        self.guard = MarketDataStreamGuard()
        self.base_time = datetime(
            2026, 11, 11, 12, 0,
            tzinfo=timezone.utc,
        )

    def make_quote(self, *, seconds=0, source="feed-a", sequence=None):
        return MarketQuote(
            instrument="XAUUSD",
            bid=Decimal("2650"),
            ask=Decimal("2650.2"),
            timestamp=self.base_time + timedelta(seconds=seconds),
            source=source,
            sequence=sequence,
        )

    def test_accepts_first_quote(self):
        quote = self.make_quote()
        self.assertIs(self.guard.accept(quote), quote)

    def test_accepts_increasing_timestamps(self):
        first = self.make_quote(seconds=1)
        second = self.make_quote(seconds=2)

        self.guard.accept(first)
        self.assertIs(self.guard.accept(second), second)

    def test_rejects_duplicate_timestamp(self):
        self.guard.accept(self.make_quote())

        with self.assertRaises(DuplicateQuoteError):
            self.guard.accept(self.make_quote())

    def test_rejects_older_timestamp(self):
        self.guard.accept(self.make_quote(seconds=2))

        with self.assertRaises(OutOfOrderQuoteError):
            self.guard.accept(self.make_quote(seconds=1))

    def test_rejects_non_increasing_sequence(self):
        self.guard.accept(self.make_quote(seconds=1, sequence=10))

        with self.assertRaises(OutOfOrderQuoteError):
            self.guard.accept(self.make_quote(seconds=2, sequence=10))

    def test_accepts_independent_sources(self):
        first = self.make_quote(seconds=2, source="feed-a")
        second = self.make_quote(seconds=1, source="feed-b")

        self.guard.accept(first)
        self.assertIs(self.guard.accept(second), second)

    def test_rejects_missing_sequence_after_sequenced_quote(self):
        self.guard.accept(self.make_quote(seconds=1, sequence=10))

        with self.assertRaises(OutOfOrderQuoteError):
            self.guard.accept(self.make_quote(seconds=2))

    def test_rejects_sequence_added_to_unsequenced_stream(self):
        self.guard.accept(self.make_quote(seconds=1))

        with self.assertRaises(OutOfOrderQuoteError):
            self.guard.accept(self.make_quote(seconds=2, sequence=1))

    def test_rejects_boolean_sequence(self):
        with self.assertRaises(ValueError):
            self.make_quote(sequence=True)


if __name__ == "__main__":
    unittest.main()
