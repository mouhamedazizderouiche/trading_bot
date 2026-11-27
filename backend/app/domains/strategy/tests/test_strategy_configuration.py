import unittest

from app.domains.strategy.services.configuration import (
    StrategyConfigurationError,
    validate_strategy_configuration,
)


class StrategyConfigurationTests(unittest.TestCase):

    def valid_configuration(self):
        return {
            "type": "moving_average_crossover",
            "fast_period": 5,
            "slow_period": 20,
        }

    def test_accepts_valid_configuration(self):
        config = self.valid_configuration()

        self.assertEqual(
            validate_strategy_configuration(config),
            config,
        )

    def test_returns_a_defensive_copy(self):
        config = self.valid_configuration()
        validated = validate_strategy_configuration(config)

        self.assertIsNot(validated, config)
        validated["fast_period"] = 3
        self.assertEqual(config["fast_period"], 5)

    def test_rejects_non_object_configuration(self):
        for value in (None, [], "config", 1):
            with self.subTest(value=value):
                with self.assertRaises(StrategyConfigurationError):
                    validate_strategy_configuration(value)

    def test_rejects_missing_fields(self):
        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration({"type": "moving_average_crossover"})

    def test_rejects_unknown_fields(self):
        config = self.valid_configuration()
        config["unexpected"] = True

        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration(config)

    def test_rejects_unsupported_type(self):
        config = self.valid_configuration()
        config["type"] = "unsupported"

        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration(config)

    def test_rejects_boolean_period(self):
        config = self.valid_configuration()
        config["fast_period"] = True

        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration(config)

    def test_rejects_float_period(self):
        config = self.valid_configuration()
        config["fast_period"] = 5.0

        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration(config)

    def test_rejects_zero_period(self):
        config = self.valid_configuration()
        config["fast_period"] = 0

        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration(config)

    def test_rejects_period_above_limit(self):
        config = self.valid_configuration()
        config["slow_period"] = 10001

        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration(config)

    def test_rejects_fast_period_equal_to_slow_period(self):
        config = self.valid_configuration()
        config["fast_period"] = 20
        config["slow_period"] = 20

        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration(config)

    def test_rejects_fast_period_greater_than_slow_period(self):
        config = self.valid_configuration()
        config["fast_period"] = 21
        config["slow_period"] = 20

        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration(config)


if __name__ == "__main__":
    unittest.main()
