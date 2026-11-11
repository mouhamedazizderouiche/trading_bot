import unittest
from datetime import datetime, timezone
from decimal import Decimal

from app.domains.strategy.services.signal_evaluator import (
    SignalAction,
    StrategyEvaluationError,
    evaluate_moving_average_crossover,
)


class MovingAverageCrossoverTests(unittest.TestCase):

    def setUp(self):
        self.evaluated_at = datetime(
            2026, 11, 11, 12, 0, tzinfo=timezone.utc
        )

    def evaluate(self, prices, fast=2, slow=3):
        return evaluate_moving_average_crossover(
            strategy_id=1,
            strategy_version=1,
            instrument="XAUUSD",
            configuration={
                "type": "moving_average_crossover",
                "fast_period": fast,
                "slow_period": slow,
            },
            prices=prices,
            evaluated_at=self.evaluated_at,
        )

    def test_returns_buy_on_bullish_crossover(self):
        result = self.evaluate([
            Decimal("10"),
            Decimal("9"),
            Decimal("8"),
            Decimal("9"),
            Decimal("12"),
        ])

        self.assertEqual(result.action, SignalAction.BUY)
        self.assertGreater(result.fast_sma, result.slow_sma)
        self.assertLessEqual(
            result.previous_fast_sma,
            result.previous_slow_sma,
        )

    def test_returns_sell_on_bearish_crossover(self):
        result = self.evaluate([
            Decimal("8"),
            Decimal("9"),
            Decimal("10"),
            Decimal("9"),
            Decimal("6"),
        ])

        self.assertEqual(result.action, SignalAction.SELL)
        self.assertLess(result.fast_sma, result.slow_sma)
        self.assertGreaterEqual(
            result.previous_fast_sma,
            result.previous_slow_sma,
        )

    def test_returns_hold_without_crossover(self):
        result = self.evaluate([
            Decimal("10"),
            Decimal("11"),
            Decimal("12"),
            Decimal("13"),
        ])

        self.assertEqual(result.action, SignalAction.HOLD)

    def test_returns_hold_when_averages_remain_equal(self):
        result = self.evaluate([
            Decimal("10"),
            Decimal("10"),
            Decimal("10"),
            Decimal("10"),
        ])

        self.assertEqual(result.action, SignalAction.HOLD)

    def test_preserves_strategy_identity_and_timestamp(self):
        result = self.evaluate([
            Decimal("10"),
            Decimal("11"),
            Decimal("12"),
            Decimal("13"),
        ])

        self.assertEqual(result.strategy_id, 1)
        self.assertEqual(result.strategy_version, 1)
        self.assertEqual(result.instrument, "XAUUSD")
        self.assertEqual(result.evaluated_at, self.evaluated_at)

    def test_rejects_insufficient_price_history(self):
        with self.assertRaises(StrategyEvaluationError):
            self.evaluate([
                Decimal("10"),
                Decimal("11"),
                Decimal("12"),
            ])

    def test_rejects_float_prices(self):
        with self.assertRaises(StrategyEvaluationError):
            self.evaluate([
                Decimal("10"),
                11.0,
                Decimal("12"),
                Decimal("13"),
            ])

    def test_rejects_non_positive_prices(self):
        with self.assertRaises(StrategyEvaluationError):
            self.evaluate([
                Decimal("10"),
                Decimal("0"),
                Decimal("12"),
                Decimal("13"),
            ])

    def test_rejects_non_finite_prices(self):
        with self.assertRaises(StrategyEvaluationError):
            self.evaluate([
                Decimal("10"),
                Decimal("NaN"),
                Decimal("12"),
                Decimal("13"),
            ])

    def test_rejects_prices_with_more_than_eight_decimal_places(self):
        with self.assertRaises(StrategyEvaluationError):
            self.evaluate([
                Decimal("10.123456789"),
                Decimal("11"),
                Decimal("12"),
                Decimal("13"),
            ])

    def test_rejects_prices_exceeding_twelve_integer_digits(self):
        with self.assertRaises(StrategyEvaluationError):
            self.evaluate([
                Decimal("1000000000000"),
                Decimal("11"),
                Decimal("12"),
                Decimal("13"),
            ])

    def test_accepts_maximum_numeric_20_8_price(self):
        maximum_price = Decimal("999999999999.99999999")

        result = self.evaluate([
            maximum_price,
            maximum_price,
            maximum_price,
            maximum_price,
        ])

        self.assertEqual(result.fast_sma, maximum_price)
        self.assertEqual(result.slow_sma, maximum_price)
    def test_rejects_invalid_period_relationship(self):
        with self.assertRaises(StrategyEvaluationError):
            self.evaluate(
                [Decimal("10")] * 5,
                fast=3,
                slow=2,
            )

    def test_rejects_boolean_period(self):
        with self.assertRaises(StrategyEvaluationError):
            self.evaluate(
                [Decimal("10")] * 5,
                fast=True,
                slow=3,
            )

    def test_rejects_unknown_configuration_fields(self):
        with self.assertRaises(StrategyEvaluationError):
            evaluate_moving_average_crossover(
                strategy_id=1,
                strategy_version=1,
                instrument="XAUUSD",
                configuration={
                    "type": "moving_average_crossover",
                    "fast_period": 2,
                    "slow_period": 3,
                    "unexpected": True,
                },
                prices=[Decimal("10")] * 4,
                evaluated_at=self.evaluated_at,
            )

    def test_rejects_naive_evaluation_timestamp(self):
        with self.assertRaises(StrategyEvaluationError):
            evaluate_moving_average_crossover(
                strategy_id=1,
                strategy_version=1,
                instrument="XAUUSD",
                configuration={
                    "type": "moving_average_crossover",
                    "fast_period": 2,
                    "slow_period": 3,
                },
                prices=[Decimal("10")] * 4,
                evaluated_at=datetime(2026, 11, 11, 12, 0),
            )

    def test_rejects_unsupported_strategy_type(self):
        with self.assertRaises(StrategyEvaluationError):
            evaluate_moving_average_crossover(
                strategy_id=1,
                strategy_version=1,
                instrument="XAUUSD",
                configuration={
                    "type": "unsupported",
                    "fast_period": 2,
                    "slow_period": 3,
                },
                prices=[Decimal("10")] * 4,
                evaluated_at=self.evaluated_at,
            )


if __name__ == "__main__":
    unittest.main()
