import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domains.market_data.models.candle import MarketCandle


class MarketCandleTests(unittest.TestCase):

    def make_candle(self, **overrides):
        values = {
            "instrument": "XAUUSD",
            "timeframe": "1m",
            "timestamp": datetime(
                2026, 11, 11, 12, 0, tzinfo=timezone.utc
            ),
            "open": Decimal("2650.10"),
            "high": Decimal("2651.20"),
            "low": Decimal("2649.90"),
            "close": Decimal("2650.80"),
            "volume": Decimal("125.50"),
            "source": "test-feed",
            "is_complete": True,
        }
        values.update(overrides)
        return MarketCandle(**values)

    def test_accepts_valid_completed_candle(self):
        candle = self.make_candle()

        self.assertEqual(candle.instrument, "XAUUSD")
        self.assertEqual(candle.timeframe, "1m")
        self.assertEqual(candle.open, Decimal("2650.10"))
        self.assertEqual(candle.high, Decimal("2651.20"))
        self.assertEqual(candle.low, Decimal("2649.90"))
        self.assertEqual(candle.close, Decimal("2650.80"))
        self.assertTrue(candle.is_complete)

    def test_rejects_invalid_instrument(self):
        for instrument in ("xauusd", "XAU-USD", "X", "", "XAU USD"):
            with self.subTest(instrument=instrument):
                with self.assertRaises(ValueError):
                    self.make_candle(instrument=instrument)

    def test_rejects_non_string_instrument(self):
        with self.assertRaises(TypeError):
            self.make_candle(instrument=123)

    def test_rejects_unsupported_timeframe(self):
        for timeframe in ("", "2m", "1w", "1M", "60", " 1m"):
            with self.subTest(timeframe=timeframe):
                with self.assertRaises(ValueError):
                    self.make_candle(timeframe=timeframe)

    def test_rejects_non_string_timeframe(self):
        with self.assertRaises(TypeError):
            self.make_candle(timeframe=60)

    def test_rejects_float_prices(self):
        with self.assertRaises(TypeError):
            self.make_candle(open=2650.10)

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
                    self.make_candle(open=price)

    def test_rejects_more_than_eight_decimal_places(self):
        with self.assertRaises(ValueError):
            self.make_candle(close=Decimal("2650.123456789"))

    def test_rejects_price_exceeding_numeric_20_8_capacity(self):
        with self.assertRaises(ValueError):
            self.make_candle(
                open=Decimal("1000000000000"),
                high=Decimal("1000000000001"),
                close=Decimal("1000000000000"),
                low=Decimal("999999999999"),
            )

    def test_accepts_maximum_numeric_20_8_price(self):
        candle = self.make_candle(
            open=Decimal("999999999999.99999999"),
            high=Decimal("999999999999.99999999"),
            close=Decimal("999999999999.99999999"),
            low=Decimal("999999999999.99999999"),
        )
        self.assertEqual(
            candle.close,
            Decimal("999999999999.99999999"),
        )

    def test_rejects_inconsistent_ohlc_relationships(self):
        invalid_cases = (
            {
                "open": Decimal("2652"),
            },
            {
                "close": Decimal("2649"),
            },
            {
                "low": Decimal("2650.50"),
            },
            {
                "high": Decimal("2650.50"),
            },
        )

        for overrides in invalid_cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    self.make_candle(**overrides)

    def test_rejects_negative_or_non_finite_volume(self):
        invalid_volumes = (
            Decimal("-1"),
            Decimal("NaN"),
            Decimal("Infinity"),
            Decimal("-Infinity"),
        )

        for volume in invalid_volumes:
            with self.subTest(volume=volume):
                with self.assertRaises(ValueError):
                    self.make_candle(volume=volume)

    def test_accepts_zero_volume(self):
        candle = self.make_candle(volume=Decimal("0"))
        self.assertEqual(candle.volume, Decimal("0"))

    def test_rejects_volume_with_excess_precision(self):
        with self.assertRaises(ValueError):
            self.make_candle(volume=Decimal("1.123456789"))

    def test_rejects_volume_exceeding_numeric_capacity(self):
        with self.assertRaises(ValueError):
            self.make_candle(volume=Decimal("1000000000000"))

    def test_normalizes_timestamp_to_utc(self):
        timestamp = datetime(
            2026, 11, 11, 14, 0,
            tzinfo=timezone(timedelta(hours=2)),
        )

        candle = self.make_candle(timestamp=timestamp)

        self.assertEqual(
            candle.timestamp,
            datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc),
        )

    def test_rejects_naive_timestamp(self):
        with self.assertRaises(ValueError):
            self.make_candle(
                timestamp=datetime(2026, 11, 11, 12, 0)
            )

    def test_rejects_incomplete_candle(self):
        with self.assertRaises(ValueError):
            self.make_candle(is_complete=False)

    def test_rejects_non_boolean_completion_flag(self):
        with self.assertRaises(ValueError):
            self.make_candle(is_complete=1)

    def test_rejects_invalid_source(self):
        for source in ("", " test", "test ", "bad\nsource"):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    self.make_candle(source=source)

    def test_rejects_non_string_source(self):
        with self.assertRaises(TypeError):
            self.make_candle(source=123)

    def test_candle_is_immutable(self):
        candle = self.make_candle()

        with self.assertRaises(AttributeError):
            candle.close = Decimal("2651")


if __name__ == "__main__":
    unittest.main()
