from typing import Any


STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER = "moving_average_crossover"
MAX_MOVING_AVERAGE_PERIOD = 10_000

_ALLOWED_CONFIGURATION_KEYS = frozenset({
    "type",
    "fast_period",
    "slow_period",
})


class StrategyConfigurationError(ValueError):
    """Raised when a strategy configuration is invalid."""


def validate_strategy_configuration(
    configuration: dict[str, Any],
) -> dict[str, Any]:
    """Validate and return a defensive copy of a supported strategy config."""
    if not isinstance(configuration, dict):
        raise StrategyConfigurationError(
            "Configuration must be a JSON object"
        )

    if set(configuration) != _ALLOWED_CONFIGURATION_KEYS:
        raise StrategyConfigurationError(
            "Configuration must contain exactly type, fast_period, "
            "and slow_period"
        )

    strategy_type = configuration["type"]
    if (
        type(strategy_type) is not str
        or strategy_type != STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER
    ):
        raise StrategyConfigurationError("Unsupported strategy type")

    fast_period = configuration["fast_period"]
    slow_period = configuration["slow_period"]

    # Exact type checks intentionally reject bool and numeric coercion.
    if type(fast_period) is not int or type(slow_period) is not int:
        raise StrategyConfigurationError(
            "Moving average periods must be integers"
        )

    if not 1 <= fast_period <= MAX_MOVING_AVERAGE_PERIOD:
        raise StrategyConfigurationError(
            "fast_period must be between 1 and 10000"
        )

    if not 1 <= slow_period <= MAX_MOVING_AVERAGE_PERIOD:
        raise StrategyConfigurationError(
            "slow_period must be between 1 and 10000"
        )

    if fast_period >= slow_period:
        raise StrategyConfigurationError(
            "slow_period must be greater than fast_period"
        )

    return {
        "type": strategy_type,
        "fast_period": fast_period,
        "slow_period": slow_period,
    }
